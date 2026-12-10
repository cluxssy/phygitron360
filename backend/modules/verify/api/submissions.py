"""
Verify Module — Submissions API
=================================
Handles assessment submissions, background grading, results, analytics, leaderboard.
Prefix: /api/verify/submissions
"""

import asyncio
import json
import logging
import os
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from backend.core.database import DATA_DIR
from backend.core.dependencies import get_current_user, require_permission, require_module
from backend.core.permissions import P, _get_user_roles, _is_platform_admin
from backend.modules.verify.services.submission_service import SubmissionService
from backend.modules.verify.services.assessment_service import sanitize_question_for_candidate
from backend.modules.verify.api.live_monitoring import notify_live_monitor

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/verify/submissions", tags=["Verify - Submissions"])

def get_submission_service(current_user: dict = Depends(get_current_user)) -> SubmissionService:
    return SubmissionService(tenant_id=current_user.get("tenant_id", "public"))

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class SubmitRequest(BaseModel):
    assessment_id: int
    answers: Dict[str, Any]                         # {question_id: answer}
    time_taken_seconds: Optional[int] = None
    proctoring_events: List[Dict[str, Any]] = []
    is_malpractice: bool = False

class ManualGradeRequest(BaseModel):
    question_scores: Dict[str, float]
    question_feedback: Optional[Dict[str, str]] = None
    summary_note: Optional[str] = None


ALLOWED_SUBMISSION_EXTS = {
    ".pdf", ".doc", ".docx", ".txt", ".png", ".jpg", ".jpeg", ".webp", ".zip", ".csv"
}
MAX_SUBMISSION_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

# ---------------------------------------------------------------------------
# 1. POST /submit — submit assessment
# ---------------------------------------------------------------------------

@router.post("/submit")
async def submit_assessment(
    body: SubmitRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    service: SubmissionService = Depends(get_submission_service),
):
    """Submit a completed assessment. Returns result_id immediately; grading runs in background."""
    data = body.dict()
    data["user_id"] = current_user["id"]
    try:
        outcome = service.submit_assessment(data, background_tasks=background_tasks)
        result_id = outcome["result_id"]
        asyncio.create_task(
            notify_live_monitor(
                body.assessment_id,
                "submission_completed",
                current_user["id"],
                {"result_id": result_id, "is_malpractice": outcome["is_malpractice"]},
            )
        )
        return {"success": True, "data": {"result_id": result_id}, "message": "Submission received"}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.exception("Failed to submit assessment: %s", e)
        raise HTTPException(status_code=500, detail="Something went wrong while submitting your assessment. Please try again.")


@router.post("/upload-file")
async def upload_submission_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Upload a candidate answer file for file_upload assessment questions."""
    filename = file.filename or "submission"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_SUBMISSION_EXTS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_SUBMISSION_EXTS))}",
        )

    raw = await file.read()
    if len(raw) > MAX_SUBMISSION_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File size exceeds 10MB limit.")

    tenant_id = current_user.get("tenant_id", "public")
    safe_name = f"{uuid.uuid4().hex}{ext}"

    try:
        from backend.common.utils.s3_utils import upload_to_s3
        file_url = upload_to_s3(
            raw,
            f"uploads/submissions/{tenant_id}/{safe_name}",
            content_type=file.content_type,
        )
        return {"success": True, "data": {"file_url": file_url, "filename": filename}}
    except Exception:
        pass

    save_dir = os.path.join(DATA_DIR, "uploads", "submissions", tenant_id)
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, safe_name)
    with open(save_path, "wb") as f:
        f.write(raw)

    return {
        "success": True,
        "data": {
            "file_url": f"/uploads/submissions/{tenant_id}/{safe_name}",
            "filename": filename,
        },
    }


@router.post("/proctoring-evidence")
async def upload_proctoring_evidence(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Upload lightweight proctoring screenshot/audio capture asynchronously so final POST /submit stays small."""
    filename = file.filename or "capture.jpg"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".webm", ".ogg"}:
        raise HTTPException(status_code=422, detail="Unsupported proctoring evidence format")

    raw = await file.read()
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Proctoring capture exceeds 2MB limit")

    tenant_id = current_user.get("tenant_id", "public")
    safe_name = f"{uuid.uuid4().hex}{ext}"
    try:
        from backend.common.utils.s3_utils import upload_to_s3
        file_url = upload_to_s3(
            raw,
            f"uploads/proctoring/{tenant_id}/{safe_name}",
            content_type=file.content_type,
        )
        return {"success": True, "data": {"file_url": file_url}}
    except Exception:
        pass

    save_dir = os.path.join(DATA_DIR, "uploads", "proctoring", tenant_id)
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, safe_name)
    with open(save_path, "wb") as f:
        f.write(raw)

    return {"success": True, "data": {"file_url": f"/uploads/proctoring/{tenant_id}/{safe_name}"}}

@router.get("/recent")
def list_recent_submissions(
    limit: int = 10,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_VIEW)),
    service: SubmissionService = Depends(get_submission_service),
):
    """List recent submissions across the org."""
    rows = service.get_recent_submissions(limit)
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 2. GET /my-results — list all results for current user
# ---------------------------------------------------------------------------

@router.get("/my-results")
def list_my_results(
    current_user: dict = Depends(get_current_user),
    service: SubmissionService = Depends(get_submission_service),
):
    """List all assessment results for the logged-in user."""
    rows = service.get_my_results(current_user["id"])
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 2b. GET /user/{user_id}/results — list results for a specific user (HR)
# ---------------------------------------------------------------------------

@router.get("/user/{user_id}/results")
def list_user_results(
    user_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_VIEW)),
    service: SubmissionService = Depends(get_submission_service),
):
    """List all assessment results for a specific user."""
    rows = service.get_my_results(user_id)
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 3. GET /results/{result_id} — full result details
# ---------------------------------------------------------------------------

@router.get("/results/{result_id}", dependencies=[Depends(require_module("verify"))])
def get_result_details(
    result_id: int,
    current_user: dict = Depends(get_current_user),
    service: SubmissionService = Depends(get_submission_service),
):
    result = service.get_result_by_id(result_id)
    if not result:
        raise HTTPException(status_code=404, detail="Result not found")
        
    user_id = current_user["id"]
    user_permissions = current_user.get("permissions", {})
    is_owner = result["user_id"] == user_id
    is_super = _is_platform_admin(_get_user_roles(current_user))

    if is_super:
        has_manage = True
    elif isinstance(user_permissions, dict):
        has_manage = (
            bool(user_permissions.get(P.VERIFY_RESULTS_VIEW))
            or bool(user_permissions.get(P.VERIFY_RESULTS_MANAGE))
        )
    else:
        has_manage = (
            P.VERIFY_RESULTS_VIEW in user_permissions
            or P.VERIFY_RESULTS_MANAGE in user_permissions
        )

    if not is_owner and not has_manage:
        raise HTTPException(status_code=403, detail="Access denied")

    if not has_manage:
        feedback_str = result.get("feedback") or "{}"
        try:
            feedback_json = json.loads(feedback_str) if isinstance(feedback_str, str) else feedback_str
        except Exception:
            feedback_json = {}
        is_released = bool(isinstance(feedback_json, dict) and feedback_json.get("_is_released", False))

        # Always strip answer keys, rubrics, and hidden test cases for candidates
        if result.get("assessment") and isinstance(result["assessment"].get("questions"), list):
            result["assessment"]["questions"] = [
                sanitize_question_for_candidate(q)
                for q in result["assessment"]["questions"]
            ]

        if not result.get("show_result_immediately") and not is_released:
            result["result_pending_release"] = True
            result["score"] = None
            result["pass_status"] = None
            result["feedback"] = None
            result["scores_per_question"] = None
            result["answers"] = {}
            result["weak_skill_ids"] = []
            result["flags"] = []
            if result.get("assessment"):
                result["assessment"]["questions"] = []
        else:
            result["result_pending_release"] = False

    # Enrich with matching Forge courses when weak_skill_ids are present and result is visible
    if not result.get("result_pending_release"):
        weak_ids = result.get("weak_skill_ids") or []
        if isinstance(weak_ids, str):
            try:
                weak_ids = json.loads(weak_ids)
            except Exception:
                weak_ids = []
        if isinstance(weak_ids, list) and weak_ids:
            try:
                from backend.core.database import get_db_connection, validate_schema_name
                from psycopg2.extras import RealDictCursor
                schema = validate_schema_name(current_user.get("tenant_id", "public"))
                weak_set = {str(w) for w in weak_ids}
                conn = get_db_connection()
                try:
                    with conn.cursor(cursor_factory=RealDictCursor) as cur:
                        cur.execute(f'SET search_path TO "{schema}", public')
                        cur.execute("SELECT id, title, description, difficulty, target_skill_ids FROM forge_courses WHERE is_active = TRUE LIMIT 100")
                        matched_courses = []
                        for c in cur.fetchall():
                            t_ids = c.get("target_skill_ids") or []
                            if isinstance(t_ids, str):
                                try:
                                    t_ids = json.loads(t_ids)
                                except Exception:
                                    t_ids = []
                            if any(str(tid) in weak_set for tid in t_ids):
                                matched_courses.append({
                                    "id": c["id"],
                                    "title": c["title"],
                                    "description": c.get("description") or "",
                                    "difficulty": c.get("difficulty") or "beginner",
                                })
                        result["recommended_courses"] = matched_courses[:4]
                finally:
                    conn.close()
            except Exception:
                result["recommended_courses"] = []

    return {"success": True, "data": result}

# ---------------------------------------------------------------------------
# 4. GET /assessments/{asm_id}/results — HR: list all submissions
# ---------------------------------------------------------------------------

@router.get("/assessments/{asm_id}/results")
def list_assessment_results(
    asm_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_VIEW)),
    service: SubmissionService = Depends(get_submission_service),
):
    rows = service.get_results_by_assessment(asm_id)
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 5. POST /results/{result_id}/release — release result to candidate
# ---------------------------------------------------------------------------

@router.post("/results/{result_id}/release")
def release_result(
    result_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_MANAGE)),
    service: SubmissionService = Depends(get_submission_service),
):
    """Release a result to the candidate (sets _is_released flag in feedback JSON)."""
    # Fetch result before releasing so we can notify the owner
    result = service.get_result_by_id(result_id)

    success = service.release_result(result_id)
    if not success:
        raise HTTPException(status_code=404, detail="Result not found or release failed")

    # Notify the candidate in-app that their result is now visible
    try:
        if result and result.get('user_id'):
            from backend.modules.deploy.services.notification_service import add_notification
            add_notification(
                title="Assessment Result Available",
                message="Your assessment result has been released. You can now view your score and feedback.",
                user_id=result['user_id'],
                n_type="Success",
                tenant_id=current_user.get('tenant_id', 'public'),
                event_key="assessment_result_released"
            )
    except Exception:
        pass  # Non-blocking

    return {"success": True, "message": "Result released"}


@router.patch("/results/{result_id}/grade")
def manual_grade_result(
    result_id: int,
    body: ManualGradeRequest,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_MANAGE)),
    service: SubmissionService = Depends(get_submission_service),
):
    """Manually score pending/written/file_upload questions or override grades."""
    updated = service.manual_grade_result(
        result_id,
        question_scores=body.question_scores,
        question_feedback=body.question_feedback,
        summary_note=body.summary_note,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Result not found")
    return {"success": True, "data": updated, "message": "Grades updated successfully"}


@router.post("/results/{result_id}/regrade")
def regrade_result(
    result_id: int,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_MANAGE)),
    service: SubmissionService = Depends(get_submission_service),
):
    """Trigger background re-grading for a failed or pending result."""
    ok = service.regrade_result(result_id, background_tasks=background_tasks)
    if not ok:
        raise HTTPException(status_code=404, detail="Result not found")
    return {"success": True, "message": "Re-grading queued"}

# ---------------------------------------------------------------------------
# 6. GET /assessments/{asm_id}/leaderboard
# ---------------------------------------------------------------------------

@router.get("/assessments/{asm_id}/leaderboard")
def get_leaderboard(
    asm_id: int,
    current_user: dict = Depends(get_current_user),
    service: SubmissionService = Depends(get_submission_service),
):
    """Get top 50 scores for a specific assessment (HR or assigned/completed users)."""
    perms = current_user.get("permissions", {})
    is_super = _is_platform_admin(_get_user_roles(current_user))
    has_view = is_super or (
        bool(perms.get(P.VERIFY_RESULTS_VIEW)) if isinstance(perms, dict) else P.VERIFY_RESULTS_VIEW in perms
    )
    if not has_view and not service.can_access_leaderboard(asm_id, current_user["id"]):
        raise HTTPException(status_code=403, detail="Access denied")
    rows = service.get_leaderboard(asm_id)
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 7. GET /assessments/{asm_id}/analytics
# ---------------------------------------------------------------------------

@router.get("/assessments/{asm_id}/analytics")
def get_assessment_analytics(
    asm_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_VIEW)),
    service: SubmissionService = Depends(get_submission_service),
):
    """Basic analytics: average score, pass rate, total completions."""
    data = service.get_assessment_analytics(asm_id)
    return {"success": True, "data": data}


# ---------------------------------------------------------------------------
# 8. AI Review Copilot, Proctoring Triage & Hiring Manager Readiness
# ---------------------------------------------------------------------------

@router.post("/results/{result_id}/ai-review-assistant")
async def ai_review_assistant(
    result_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_RESULTS_MANAGE)),
    service: SubmissionService = Depends(get_submission_service),
):
    """AI Copilot: suggest scores and feedback for written and file_upload responses."""
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    result = service.get_result_by_id(result_id)
    if not result:
        raise HTTPException(status_code=404, detail="Result not found")

    ai_svc = VerifyAIService(tenant_id=current_user.get("tenant_id", "public"))
    try:
        suggestions = await ai_svc.suggest_manual_grades(result)
        return {"success": True, "data": suggestions}
    except Exception as exc:
        logger.exception("AI review assistant failed for result %s: %s", result_id, exc)
        raise HTTPException(status_code=500, detail="AI grading assistant failed.")


@router.post("/results/{result_id}/proctoring-summary")
async def summarize_proctoring(
    result_id: int,
    current_user: dict = Depends(require_permission([P.VERIFY_RESULTS_VIEW, P.VERIFY_RESULTS_MANAGE])),
    service: SubmissionService = Depends(get_submission_service),
):
    """AI Proctoring Risk Triage: summarize violation logs and session integrity."""
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    result = service.get_result_by_id(result_id)
    if not result:
        raise HTTPException(status_code=404, detail="Result not found")

    ai_svc = VerifyAIService(tenant_id=current_user.get("tenant_id", "public"))
    try:
        summary = await ai_svc.summarize_proctoring_risk(result)
        return {"success": True, "data": summary}
    except Exception as exc:
        logger.exception("AI proctoring triage failed for result %s: %s", result_id, exc)
        raise HTTPException(status_code=500, detail="AI proctoring summary failed.")


@router.get("/user/{user_id}/readiness-summary")
async def get_candidate_readiness_summary(
    user_id: int,
    current_user: dict = Depends(require_permission([P.VERIFY_RESULTS_VIEW, P.SOURCE_CANDIDATES_VIEW])),
    service: SubmissionService = Depends(get_submission_service),
):
    """AI Hiring Manager Readiness Summary for a candidate across Assessment Central."""
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    results = service.get_my_results(user_id)
    ai_svc = VerifyAIService(tenant_id=current_user.get("tenant_id", "public"))
    try:
        summary = await ai_svc.summarize_candidate_readiness(results)
        return {"success": True, "data": summary}
    except Exception as exc:
        logger.exception("AI readiness summary failed for user %s: %s", user_id, exc)
        raise HTTPException(status_code=500, detail="AI readiness summary failed.")