"""
Verify Module — Assignment API
================================
Handles assigning assessments to users and listing candidates.
Prefix: /api/verify/assignments
"""

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.core.dependencies import get_current_user, require_permission
from backend.core.permissions import P
from backend.modules.verify.services.assignment_service import AssignmentService
from backend.modules.verify.api.live_monitoring import notify_live_monitor, send_candidate_command

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class AssignRequest(BaseModel):
    user_ids: List[int]
    deadline: Optional[str] = None          # ISO date string
    generate_variants: bool = False
    question_ids: Optional[List[int]] = None # Optional subset of questions to assign
    shuffle_questions: bool = False         # Whether to shuffle per user
    proctoring_strictness: Optional[str] = None # 'lenient', 'balanced', 'strict'
    proctoring_config: Optional[Dict[str, Any]] = None # Custom proctoring config dict
    allow_retake: bool = False              # Explicit admin override to re-assign/reset existing assignment

class RecordStrikeRequest(BaseModel):
    violation_name: str = "proctoring_violation"
    flag_type: str = "proctoring_violation"
    is_terminal: bool = False   # True when MAX_STRIKES is reached on the client


class ProctorActionRequest(BaseModel):
    user_id: int
    action: str  # warn | extend_time | terminate
    message: Optional[str] = None
    add_minutes: Optional[int] = 5

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/verify/assignments", tags=["Verify - Assignments"])

def get_assignment_service(current_user: dict = Depends(get_current_user)) -> AssignmentService:
    return AssignmentService(tenant_id=current_user.get("tenant_id", "public"))

# ---------------------------------------------------------------------------
# 1. GET /my-tests — list assessments assigned to current user
# ---------------------------------------------------------------------------

@router.get("/my-tests")
def list_my_tests(
    current_user: dict = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
):
    """List all assessments assigned to the logged-in user."""
    rows = service.get_user_assignments(current_user["id"])
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 1.5 GET /assignable-users — list users that can be assigned tests
# ---------------------------------------------------------------------------

@router.get("/assignable-users")
def list_assignable_users(
    assessment_id: Optional[int] = None,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_ASSIGN)),
    service: AssignmentService = Depends(get_assignment_service),
):
    """List all active non-candidate users in the tenant, optionally annotated with assignment status for assessment_id."""
    rows = service.get_assignable_users(assessment_id=assessment_id)
    return {"success": True, "data": rows}

@router.get("/recent")
def list_recent_assignments(
    limit: int = 10,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_ASSIGN)),
    service: AssignmentService = Depends(get_assignment_service),
):
    """List recent assignments across the org."""
    rows = service.get_recent_assignments(limit)
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 2. POST /{asm_id}/assign — bulk assign users to an assessment
# ---------------------------------------------------------------------------

@router.post("/{asm_id}/assign")
async def assign_assessment(
    asm_id: int,
    body: AssignRequest,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_ASSIGN)),
    service: AssignmentService = Depends(get_assignment_service),
):
    """Bulk-assign users to an assessment. Optionally generates AI variants and customizes proctoring."""
    try:
        assigned_count = await service.assign_assessment(
            asm_id=asm_id,
            user_ids=body.user_ids,
            assigned_by=current_user["id"],
            deadline=body.deadline,
            generate_variants=body.generate_variants,
            question_ids=body.question_ids,
            shuffle_questions=body.shuffle_questions,
            proctoring_strictness=body.proctoring_strictness,
            proctoring_config=body.proctoring_config,
            allow_retake=body.allow_retake,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        msg = str(e)
        status_code = 404 if "not found" in msg.lower() else 400
        raise HTTPException(status_code=status_code, detail=msg)
    except Exception as e:
        logger.exception("Failed to assign assessment %s: %s", asm_id, e)
        raise HTTPException(status_code=500, detail="Something went wrong while assigning the assessment. Please try again.")

    return {
        "success": True,
        "data": {"assigned": assigned_count, "total_requested": len(body.user_ids)},
        "message": f"Assessment assigned to {len(body.user_ids)} user(s)",
    }

# ---------------------------------------------------------------------------
# 3. GET /{asm_id}/candidates — list assigned candidates with status
# ---------------------------------------------------------------------------

@router.get("/{asm_id}/candidates")
def list_candidates(
    asm_id: int,
    current_user: dict = Depends(require_permission([
        P.VERIFY_ASSESS_ASSIGN,
        P.VERIFY_MONITORING_VIEW,
        P.VERIFY_RESULTS_VIEW,
    ])),
    service: AssignmentService = Depends(get_assignment_service),
):
    """List all users assigned to an assessment along with their status."""
    rows = service.get_assignment_candidates(asm_id)
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 4. POST /{asm_id}/start-session — mark assessment as started (or resumed)
# ---------------------------------------------------------------------------

@router.post("/{asm_id}/start-session")
async def start_assessment_session(
    asm_id: int,
    current_user: dict = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
):
    """
    Mark the assessment as started. If already started (resume scenario),
    increments resume_count and returns session state without resetting the timer.
    """
    try:
        result = service.start_session(asm_id, current_user["id"])
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if result is None:
        raise HTTPException(status_code=403, detail="Cannot start session. This assessment is not assigned to you.")

    # Broadcast to HR live monitor
    asyncio.create_task(notify_live_monitor(asm_id, "session_started", current_user["id"]))

    return {"success": True, "data": result, "message": "Session started"}

# ---------------------------------------------------------------------------
# 5. POST /{asm_id}/record-strike — increment strike count + log violation reason
# ---------------------------------------------------------------------------

@router.post("/{asm_id}/record-strike")
async def record_proctoring_strike(
    asm_id: int,
    body: RecordStrikeRequest,
    current_user: dict = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
):
    """
    Increment strike count and persist the violation reason to proctoring_strikes.
    Server enforces max_strikes from assignment proctoring_config.
    """
    try:
        result = service.record_strike(
            asm_id=asm_id,
            user_id=current_user["id"],
            violation_name=body.violation_name,
            flag_type=body.flag_type,
            is_terminal=body.is_terminal,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    # Broadcast to HR live monitor with exact violation reason & category
    asyncio.create_task(
        notify_live_monitor(
            asm_id,
            "strike_recorded",
            current_user["id"],
            {
                **result,
                "violation_name": body.violation_name,
                "flag_type": body.flag_type,
            },
        )
    )

    return {"success": True, "data": result, "message": "Strike recorded"}


@router.post("/{asm_id}/proctor-action")
async def execute_proctor_action(
    asm_id: int,
    body: ProctorActionRequest,
    current_user: dict = Depends(require_permission([P.VERIFY_MONITORING_VIEW, P.VERIFY_ASSESS_MANAGE])),
    service: AssignmentService = Depends(get_assignment_service),
):
    """Execute a live proctor control action against an active candidate (warn | extend_time | terminate)."""
    act = (body.action or "").strip().lower()
    if act not in ("warn", "extend_time", "terminate"):
        raise HTTPException(status_code=422, detail="Action must be 'warn', 'extend_time', or 'terminate'.")

    if act == "warn":
        msg = (body.message or "Please follow exam proctoring guidelines and keep your focus on the screen.").strip()
        await send_candidate_command(asm_id, body.user_id, "warn", {"message": msg})
        await notify_live_monitor(asm_id, "proctor_warning", body.user_id, {"message": msg})
        return {"success": True, "message": "Warning sent", "data": {"user_id": body.user_id, "action": act}}

    if act == "extend_time":
        mins = int(5 if body.add_minutes is None else body.add_minutes)
        if mins < 1 or mins > 120:
            raise HTTPException(status_code=422, detail="Time extension must be between 1 and 120 minutes.")
        updated = service.extend_candidate_time(asm_id, body.user_id, mins * 60)
        if not updated:
            raise HTTPException(status_code=404, detail="Assignment not found for candidate")
        await send_candidate_command(asm_id, body.user_id, "extend_time", updated)
        await notify_live_monitor(asm_id, "time_extended", body.user_id, updated)
        return {"success": True, "message": f"Extended time by {mins} minute(s)", "data": updated}

    # terminate
    reason = (body.message or "Session terminated by live proctor").strip()
    term_res = service.force_terminate_session(asm_id, body.user_id, reason=reason)
    if not term_res:
        raise HTTPException(status_code=404, detail="Assignment not found for candidate")
    await send_candidate_command(asm_id, body.user_id, "terminate", {"reason": reason})
    await notify_live_monitor(asm_id, "proctor_terminated", body.user_id, {"reason": reason, **term_res})
    return {"success": True, "message": "Candidate session terminated", "data": term_res}


class AdaptiveNextRequest(BaseModel):
    answered_ids: List[int] = []
    last_question_id: Optional[int] = None
    last_answer: Any = None
    current_difficulty: str = "medium"


@router.post("/{asm_id}/next-adaptive-question")
async def get_next_adaptive_question(
    asm_id: int,
    body: AdaptiveNextRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Server-side CAT (Computerized Adaptive Testing) selector.
    Evaluates the candidate's last objective answer (if provided), steps difficulty
    (easy <-> medium <-> hard), and returns the next sanitized question.
    """
    from backend.modules.verify.repositories.assessment_repo import AssessmentRepository
    from backend.modules.verify.services.assessment_service import sanitize_question_for_candidate
    from backend.modules.verify.services.assessment_tasks import _check_mcq_match, _parse_multi_correct

    tenant_id = current_user.get("tenant_id", "public")
    repo = AssessmentRepository(tenant_id=tenant_id)
    asm = repo.get_assessment_by_id(asm_id)
    if not asm or (asm.get("status") or "").lower() != "active":
        raise HTTPException(status_code=403, detail="Assessment is not active.")

    assign_row = repo.get_candidate_assignment_state(asm_id, current_user["id"])
    if not assign_row or assign_row.get("terminated_by_proctor") or (assign_row.get("status") or "").lower() in (
        "submitted", "graded", "terminated", "expired"
    ):
        raise HTTPException(status_code=403, detail="No active assignment session found.")

    q_pool = asm.get("questions") or []
    tiers = ["easy", "medium", "hard"]
    curr_diff = body.current_difficulty.lower() if body.current_difficulty else "medium"
    if curr_diff not in tiers:
        curr_diff = "medium"
    tier_idx = tiers.index(curr_diff)

    if body.last_question_id is not None:
        last_q = next((q for q in q_pool if q.get("id") == body.last_question_id), None)
        if last_q:
            qt = (last_q.get("question_type") or "").lower()
            was_correct: Optional[bool] = None
            if qt == "mcq":
                was_correct = _check_mcq_match(body.last_answer, last_q.get("correct_answer"), last_q.get("options"))
            elif qt == "mcq_multi":
                corr = _parse_multi_correct(last_q.get("correct_answer"))
                cand = body.last_answer if isinstance(body.last_answer, list) else [body.last_answer]
                cand = [str(x).strip() for x in cand if str(x).strip()]
                was_correct = len(cand) == len(corr) and len(corr) > 0 and all(
                    any(_check_mcq_match(ci, cor, last_q.get("options")) for cor in corr) for ci in cand
                )
            elif qt == "fill_in":
                corr = _parse_multi_correct(last_q.get("correct_answer"))
                was_correct = bool(str(body.last_answer or "").strip()) and any(
                    str(body.last_answer).strip().lower() == c.lower() for c in corr
                )

            if was_correct is True and tier_idx < 2:
                tier_idx += 1
            elif was_correct is False and tier_idx > 0:
                tier_idx -= 1

    next_diff = tiers[tier_idx]
    answered_set = set(body.answered_ids or [])
    if body.last_question_id is not None:
        answered_set.add(body.last_question_id)

    remaining = [q for q in q_pool if q.get("id") not in answered_set]
    if not remaining:
        return {"success": True, "data": {"done": True, "next_difficulty": next_diff, "question": None}}

    # Prefer matching difficulty, then nearest tier
    matching = [q for q in remaining if (q.get("difficulty") or "medium").lower() == next_diff]
    chosen = matching[0] if matching else remaining[0]
    return {
        "success": True,
        "data": {
            "done": False,
            "next_difficulty": next_diff,
            "question": sanitize_question_for_candidate(chosen),
        },
    }