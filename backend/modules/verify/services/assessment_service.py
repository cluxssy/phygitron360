import copy
import json
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from backend.modules.verify.repositories.assessment_repo import AssessmentRepository
from backend.common.services.ai.agents import AIAgents

logger = logging.getLogger(__name__)


def extract_sample_test_cases(raw_tcs: Any, max_default: int = 2) -> tuple[List[Dict[str, Any]], int]:
    """Return (visible_sample_test_cases, hidden_test_count) for candidate-safe exposure."""
    if isinstance(raw_tcs, str):
        try:
            raw_tcs = json.loads(raw_tcs)
        except Exception:
            raw_tcs = []
    if not isinstance(raw_tcs, list) or not raw_tcs:
        return [], 0

    explicit_visible = [tc for tc in raw_tcs if isinstance(tc, dict) and tc.get("is_hidden") is False]
    if explicit_visible:
        sample_tcs = explicit_visible
    elif any(isinstance(tc, dict) and tc.get("is_hidden") is True for tc in raw_tcs):
        sample_tcs = [tc for tc in raw_tcs if isinstance(tc, dict) and not tc.get("is_hidden")]
    else:
        sample_tcs = [tc for tc in raw_tcs[:max_default] if isinstance(tc, dict)]
    return sample_tcs, max(0, len(raw_tcs) - len(sample_tcs))


def sanitize_question_for_candidate(question: Dict[str, Any]) -> Dict[str, Any]:
    """Strip answer keys, grading rubrics, and hidden test cases from candidate question payloads."""
    sanitized = copy.deepcopy(question)
    sanitized.pop("correct_answer", None)
    sanitized.pop("model_answer", None)

    sample_tcs, hidden_count = extract_sample_test_cases(sanitized.get("test_cases"))
    sanitized["test_cases"] = sample_tcs
    sanitized["hidden_test_count"] = hidden_count
    return sanitized


class AssessmentService:
    def __init__(self, tenant_id: str = 'public'):
        self.tenant_id = tenant_id
        self.repo = AssessmentRepository(tenant_id=tenant_id)
        self.ai_agents = AIAgents()

    def create_assessment(self, data: Dict[str, Any]) -> int:
        return self.repo.create_assessment(data)

    def get_all_assessments(self) -> List[Dict[str, Any]]:
        return self.repo.get_all_assessments()

    def get_assessment(self, asm_id: int) -> Optional[Dict[str, Any]]:
        return self.repo.get_assessment_by_id(asm_id)

    def get_assessment_for_user(
        self, asm_id: int, user_id: int, is_manager: bool
    ) -> Optional[Dict[str, Any]]:
        """
        Return assessment details enriched with candidate assignment state.
        Non-managers must have an active, non-terminated, non-submitted assignment
        and receive sanitized questions without answer keys or hidden test cases.
        """
        asm = self.repo.get_assessment_by_id(asm_id)
        if not asm:
            return None
        asm = copy.deepcopy(asm)

        row = self.repo.get_candidate_assignment_state(asm_id, user_id)

        if not is_manager:
            if not row:
                raise PermissionError("This assessment has not been assigned to you.")
            if (asm.get("status") or "").lower() != "active":
                raise PermissionError("This assessment is not currently active.")
            if row.get("terminated_by_proctor") or (row.get("status") or "").lower() in (
                "submitted",
                "graded",
                "terminated",
                "expired",
            ):
                raise PermissionError("This assessment session is no longer active.")

        if row:
            started_at = row.get("started_at")
            session_already_started = started_at is not None

            time_remaining = None
            limit_mins = int(asm["time_limit_minutes"]) if asm.get("time_limit_minutes") else None
            extra_secs = int(row.get("extra_time_seconds") or 0)
            if session_already_started and limit_mins and started_at:
                now = datetime.now(timezone.utc)
                if started_at.tzinfo is None:
                    started_at = started_at.replace(tzinfo=timezone.utc)
                elapsed = (now - started_at).total_seconds()
                time_remaining = max(0, int(limit_mins * 60 + extra_secs - elapsed))

            custom_qs = row.get("custom_questions")
            if custom_qs:
                if isinstance(custom_qs, str):
                    try:
                        custom_qs = json.loads(custom_qs)
                    except Exception:
                        custom_qs = None
                if isinstance(custom_qs, list) and len(custom_qs) > 0:
                    asm["questions"] = custom_qs

            asm.update({
                "assignment_id": row["assignment_id"],
                "strike_count": row["strike_count"] or 0,
                "terminated_by_proctor": row["terminated_by_proctor"] or False,
                "proctoring_config": row["proctoring_config"],
                "session_already_started": session_already_started,
                "time_remaining_seconds": time_remaining,
            })

        if not is_manager:
            sanitized_pool = [sanitize_question_for_candidate(q) for q in (asm.get("questions") or [])]
            if asm.get("is_adaptive") and len(sanitized_pool) > 1:
                asm["adaptive_total_questions"] = len(sanitized_pool)
                first_q = next(
                    (q for q in sanitized_pool if (q.get("difficulty") or "medium").lower() == "medium"),
                    sanitized_pool[0],
                )
                asm["questions"] = [first_q]
            else:
                asm["questions"] = sanitized_pool

        return asm

    def update_assessment(self, asm_id: int, updates: Dict[str, Any], questions: Optional[List[Dict[str, Any]]] = None) -> bool:
        return self.repo.update_assessment(asm_id, updates, questions=questions)

    def get_proctoring_defaults(self) -> Dict[str, Any]:
        return self.repo.get_proctoring_defaults()

    def save_proctoring_defaults(self, proctoring_defaults: Dict[str, Any]) -> None:
        self.repo.save_proctoring_defaults(proctoring_defaults)

    def delete_assessment(self, asm_id: int) -> bool:
        return self.repo.delete_assessment(asm_id)

    def update_status(self, asm_id: int, status: str) -> bool:
        return self.repo.update_assessment_status(asm_id, status)

    def publish_assessment(self, asm_id: int) -> bool:
        return self.repo.update_assessment_status(asm_id, "active")

    async def generate_coding_meta(self, topic: str, difficulty: str = "medium") -> Dict[str, Any]:
        """Use AI to generate a complete coding question with starter code and test cases."""
        system_prompt = "You are a coding question metadata generator."
        prompt = f"""Analyze this coding question and generate metadata for a LeetCode-style environment.
Question: Generate a {difficulty} coding question about {topic}.

Respond ONLY with a JSON object containing:
- "question_text": Detailed problem description.
- "starter_code": A basic Python function signature with an indented placeholder body like `# Write your code here` followed by `pass`.
- "model_answer": A working python solution.
- "test_cases": Exactly 3 objects, each with "input" and "expected_output".
  CRITICAL: In "input", each argument for the function MUST be on its own line.
  - If an argument is a list/array, format it as a JSON array (e.g. [1, 2, 3]) on one line.
  - If an argument is a number or string, put it on its own line.
  - Every "expected_output" must be the exact return value or stdout text.
- "programming_language": Set to "python".
"""
        return await self.ai_agents.ai.generate_json(prompt, system_prompt)
