"""
Phygitron 360 — Verify Module: Assessment Queries API
======================================================
Candidates raise disputes/appeals; HR manages resolution.
"""
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from backend.core.dependencies import get_current_user, require_permission
from backend.core.permissions import P, _get_user_roles, _is_platform_admin
from backend.modules.verify.services.query_service import QueryService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/verify/queries", tags=["Verify - Queries"])

def get_query_service(current_user: dict = Depends(get_current_user)) -> QueryService:
    return QueryService(tenant_id=current_user.get("tenant_id", "public"))

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class QueryCreate(BaseModel):
    assessment_result_id: int
    subject: Optional[str] = None
    message: str

class QueryUpdate(BaseModel):
    status: Optional[str] = None     # open, resolved, closed
    response: Optional[str] = None

# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("")
async def list_queries(
    status: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
    _: None = Depends(require_permission([
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_QUERIES_MANAGE,
        P.VERIFY_RESULTS_MANAGE,
        P.VERIFY_RESULTS_VIEW,
    ])),
    service: QueryService = Depends(get_query_service),
):
    """HR view: list all candidate queries for the tenant."""
    try:
        rows = service.get_queries(status)
        return {"success": True, "data": rows}
    except Exception as exc:
        logger.exception("Failed to list queries: %s", exc)
        raise HTTPException(status_code=500, detail="Something went wrong while fetching queries. Please try again.")

@router.post("")
async def create_query(
    body: QueryCreate,
    current_user: dict = Depends(get_current_user),
    service: QueryService = Depends(get_query_service),
):
    """Candidate raises a query/appeal for one of their results."""
    data = body.dict()
    data["user_id"] = current_user["id"]
    try:
        new_id = service.create_query(data)
        return {"success": True, "message": "Query submitted", "data": {"id": new_id}}
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as exc:
        logger.exception("Failed to create query: %s", exc)
        raise HTTPException(status_code=500, detail="Something went wrong while submitting your query. Please try again.")

@router.patch("/{query_id}")
async def respond_to_query(
    query_id: int,
    body: QueryUpdate,
    current_user: dict = Depends(get_current_user),
    _: None = Depends(require_permission([
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_QUERIES_MANAGE,
        P.VERIFY_RESULTS_MANAGE,
    ])),
    service: QueryService = Depends(get_query_service),
):
    """HR responds to or closes a candidate query."""
    if body.status is not None and body.status not in {"open", "resolved", "closed"}:
        raise HTTPException(status_code=422, detail="Status must be 'open', 'resolved', or 'closed'")
    try:
        success = service.respond_to_query(query_id, body.status, body.response)
        if not success:
            raise HTTPException(status_code=404, detail="Query not found")
        return {"success": True, "message": "Query updated"}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to update query %s: %s", query_id, exc)
        raise HTTPException(status_code=500, detail="Something went wrong while updating the query. Please try again.")

@router.get("/my")
async def my_queries(
    current_user: dict = Depends(get_current_user),
    service: QueryService = Depends(get_query_service),
):
    """Candidate: list their own submitted queries."""
    try:
        rows = service.get_my_queries(current_user["id"])
        return {"success": True, "data": rows}
    except Exception as exc:
        logger.exception("Failed to fetch queries for user %s: %s", current_user["id"], exc)
        raise HTTPException(status_code=500, detail="Something went wrong while fetching your queries. Please try again.")

@router.get("/result/{result_id}")
async def get_query_for_result(
    result_id: int,
    current_user: dict = Depends(get_current_user),
    service: QueryService = Depends(get_query_service),
):
    """Candidate/HR: fetch query status for a specific assessment result."""
    try:
        roles = _get_user_roles(current_user)
        perms = current_user.get("permissions", {})
        manage_keys = (
            P.VERIFY_ASSESS_MANAGE,
            P.VERIFY_QUERIES_MANAGE,
            P.VERIFY_RESULTS_VIEW,
            P.VERIFY_RESULTS_MANAGE,
        )
        if isinstance(perms, list):
            can_view_any = any(k in perms for k in manage_keys)
        elif isinstance(perms, dict):
            can_view_any = any(bool(perms.get(k, False)) for k in manage_keys)
        else:
            can_view_any = False

        user_id = None if (_is_platform_admin(roles) or can_view_any) else current_user["id"]
        row = service.get_query_by_result(result_id, user_id)
        return {"success": True, "data": row}
    except Exception as exc:
        logger.exception("Failed to fetch query for result %s: %s", result_id, exc)
        raise HTTPException(status_code=500, detail="Failed to fetch query status for this result.")


@router.post("/{query_id}/ai-draft")
async def draft_query_ai_response(
    query_id: int,
    current_user: dict = Depends(get_current_user),
    _: None = Depends(require_permission([
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_QUERIES_MANAGE,
        P.VERIFY_RESULTS_MANAGE,
    ])),
    service: QueryService = Depends(get_query_service),
):
    """AI Copilot: draft an evidence-backed HR response for a candidate dispute."""
    from backend.modules.verify.services.submission_service import SubmissionService
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    tenant_id = current_user.get("tenant_id", "public")
    queries_list = service.get_queries()
    query_row = next((q for q in queries_list if q.get("id") == query_id), None)
    if not query_row:
        raise HTTPException(status_code=404, detail="Query not found")

    sub_svc = SubmissionService(tenant_id=tenant_id)
    result_row = sub_svc.get_result_by_id(query_row["assessment_result_id"]) if query_row.get("assessment_result_id") else None

    ai_svc = VerifyAIService(tenant_id=tenant_id)
    try:
        draft = await ai_svc.draft_query_response(query_row, result_row)
        return {"success": True, "data": draft}
    except Exception as exc:
        logger.exception("AI draft for query %s failed: %s", query_id, exc)
        raise HTTPException(status_code=500, detail="Failed to draft AI response.")
