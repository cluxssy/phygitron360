import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from backend.modules.verify.repositories.submission_repo import SubmissionRepository
from backend.modules.verify.repositories.assessment_repo import AssessmentRepository
from backend.common.services.ai.agents import AIAgents

logger = logging.getLogger(__name__)

_GRADING_WORKERS = max(1, int(os.getenv("VERIFY_GRADING_WORKERS", "4")))
_GRADING_EXECUTOR: Optional[ThreadPoolExecutor] = None


def _get_grading_executor() -> ThreadPoolExecutor:
    global _GRADING_EXECUTOR
    if _GRADING_EXECUTOR is None:
        _GRADING_EXECUTOR = ThreadPoolExecutor(max_workers=_GRADING_WORKERS, thread_name_prefix="verify-grade")
    return _GRADING_EXECUTOR


def _schedule_grading(
    result_id: int,
    assessment_id: int,
    user_id: int,
    answers: Dict[str, Any],
    tenant_id: str,
    background_tasks: Any = None,
) -> None:
    """
    Dispatch background grading via Celery when a non-local broker is reachable,
    falling back seamlessly to FastAPI BackgroundTasks / asyncio task locally.
    """
    from backend.modules.verify.services.assessment_tasks import (
        _async_background_grade,
        grade_assessment_task,
    )

    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    use_local_fallback = "localhost" in redis_url or "127.0.0.1" in redis_url

    if not use_local_fallback:
        try:
            grade_assessment_task.delay(result_id, assessment_id, user_id, answers, tenant_id)
            return
        except Exception as exc:
            logger.warning("Celery dispatch failed, falling back to in-process async grading: %s", exc)

    def _run_in_thread() -> None:
        try:
            asyncio.run(_async_background_grade(result_id, assessment_id, user_id, answers, tenant_id))
        except Exception as exc:
            logger.exception("Background grading thread failed for result %s: %s", result_id, exc)

    _get_grading_executor().submit(_run_in_thread)


class SubmissionService:
    def __init__(self, tenant_id: str = 'public'):
        self.tenant_id = tenant_id
        self.repo = SubmissionRepository(tenant_id=tenant_id)
        self.assessment_repo = AssessmentRepository(tenant_id=tenant_id)
        self.ai = AIAgents()

    def submit_assessment(self, data: Dict[str, Any], background_tasks: Any = None) -> Dict[str, Any]:
        """Validate assignment/session state, persist submission, and trigger background grading."""
        asm_id = data["assessment_id"]
        user_id = data["user_id"]

        ctx = self.repo.get_submission_context(asm_id, user_id)
        if not ctx:
            raise PermissionError("This assessment has not been assigned to you.")

        if (ctx.get("assessment_status") or "").lower() != "active":
            raise PermissionError("This assessment is not currently active.")

        assign_status = (ctx.get("assignment_status") or "").lower()
        if assign_status in ("submitted", "graded"):
            raise ValueError("You have already submitted this assessment.")
        if assign_status == "expired":
            raise PermissionError("The deadline for this assessment has expired.")

        # Server-authoritative malpractice detection
        cfg = ctx.get("proctoring_config")
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except Exception:
                cfg = {}
        cfg = cfg if isinstance(cfg, dict) else {}
        proctoring_disabled = cfg.get("disabled") is True or cfg.get("strictness") in ("none", "disabled")
        max_strikes = int(cfg.get("max_strikes") or 5) if cfg.get("max_strikes") else 5
        strike_count = int(ctx.get("strike_count") or 0)

        server_malpractice = (
            bool(ctx.get("terminated_by_proctor"))
            or assign_status == "terminated"
            or (not proctoring_disabled and strike_count >= max_strikes)
        )

        # Server-authoritative time_taken_seconds
        started_at = ctx.get("started_at")
        if started_at is not None:
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)
            server_elapsed = max(0, int((datetime.now(timezone.utc) - started_at).total_seconds()))
        else:
            raw_time = data.get("time_taken_seconds")
            server_elapsed = max(0, int(raw_time)) if raw_time is not None else 0

        submit_data = {
            "assessment_id": asm_id,
            "assignment_id": ctx.get("assignment_id"),
            "user_id": user_id,
            "answers": data["answers"],
            "time_taken_seconds": server_elapsed,
            "is_malpractice": server_malpractice,
            "proctoring_events": data.get("proctoring_events", []),
            "assignment_status": "terminated" if server_malpractice else "submitted",
        }

        if server_malpractice:
            submit_data["initial_score"] = 0.0
            submit_data["initial_feedback"] = json.dumps({
                "summary": "Terminated due to proctoring policy violations.",
                "passed": False,
            })
            submit_data["pass_status"] = False
        else:
            submit_data["initial_score"] = None
            submit_data["initial_feedback"] = json.dumps({"summary": "Grading in progress..."})
            submit_data["pass_status"] = None

        result_id = self.repo.create_result(submit_data)

        if not server_malpractice:
            _schedule_grading(
                result_id,
                asm_id,
                user_id,
                data["answers"],
                self.tenant_id,
                background_tasks=background_tasks,
            )

        return {"result_id": result_id, "is_malpractice": server_malpractice}

    def regrade_result(self, result_id: int, background_tasks: Any = None) -> bool:
        result = self.get_result_by_id(result_id)
        if not result:
            return False
        answers = result.get("answers") or {}
        if isinstance(answers, str):
            try:
                answers = json.loads(answers)
            except Exception:
                answers = {}
        _schedule_grading(
            result_id,
            result["assessment_id"],
            result["user_id"],
            answers,
            self.tenant_id,
            background_tasks=background_tasks,
        )
        return True

    def manual_grade_result(
        self,
        result_id: int,
        question_scores: Dict[str, float],
        question_feedback: Optional[Dict[str, str]] = None,
        summary_note: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Allow HR/Reviewers to manually score written/file_upload items or override scores."""
        result = self.get_result_by_id(result_id)
        if not result:
            return None

        questions = (result.get("assessment") or {}).get("questions") or []
        pass_score = float((result.get("assessment") or {}).get("pass_score") or 70.0)

        scores_raw = result.get("scores_per_question") or {}
        if isinstance(scores_raw, str):
            try:
                scores_per_q = json.loads(scores_raw)
            except Exception:
                scores_per_q = {}
        else:
            scores_per_q = dict(scores_raw)

        total_marks = 0.0
        earned_marks = 0.0
        for idx, q in enumerate(questions):
            qid = str(q.get("id") if q.get("id") is not None else idx)
            max_marks = float(q.get("marks") or 1.0)
            total_marks += max_marks

            entry = dict(scores_per_q.get(qid) or scores_per_q.get(str(idx)) or {})
            entry["max"] = max_marks

            if qid in question_scores:
                val = max(0.0, min(float(question_scores[qid]), max_marks))
                entry["score"] = round(val, 2)
                entry["status"] = "reviewed"
            elif entry.get("score") is None:
                entry["score"] = 0.0

            if question_feedback and qid in question_feedback:
                entry["feedback"] = question_feedback[qid]

            earned_marks += float(entry.get("score") or 0.0)
            scores_per_q[qid] = entry

        pct_score = round((earned_marks / total_marks * 100) if total_marks > 0 else 0.0, 2)
        passed = pct_score >= pass_score

        feedback_raw = result.get("feedback") or "{}"
        try:
            fb = json.loads(feedback_raw) if isinstance(feedback_raw, str) else dict(feedback_raw)
        except Exception:
            fb = {}
        if summary_note is not None:
            fb["summary"] = summary_note
        fb["passed"] = passed
        fb["_manually_reviewed"] = True

        self.repo.update_result_grading(
            result_id,
            result["assessment_id"],
            result["user_id"],
            scores_per_q,
            pct_score,
            passed,
            json.dumps(fb),
        )
        return {
            "result_id": result_id,
            "score": pct_score,
            "pass_status": passed,
            "scores_per_question": scores_per_q,
        }

    def can_access_leaderboard(self, asm_id: int, user_id: int) -> bool:
        return self.repo.has_assignment_or_result(asm_id, user_id)

    def get_results_by_assessment(self, asm_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_results_by_assessment(asm_id)

    def get_result_by_id(self, result_id: int) -> Optional[Dict[str, Any]]:
        return self.repo.get_result_by_id(result_id)

    def get_leaderboard(self, asm_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_leaderboard(asm_id)

    def get_recent_submissions(self, limit: int = 10) -> List[Dict[str, Any]]:
        return self.repo.get_recent_submissions(limit)

    def get_my_results(self, user_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_my_results(user_id)

    def get_assessment_analytics(self, asm_id: int) -> Dict[str, Any]:
        return self.repo.get_assessment_analytics(asm_id)

    def release_result(self, result_id: int) -> bool:
        result = self.get_result_by_id(result_id)
        if not result:
            return False

        feedback_raw = result.get("feedback") or "{}"
        try:
            feedback = json.loads(feedback_raw) if isinstance(feedback_raw, str) else feedback_raw
        except Exception:
            feedback = {"raw": feedback_raw}

        feedback["_is_released"] = True
        return self.repo.update_result_feedback(result_id, json.dumps(feedback))
