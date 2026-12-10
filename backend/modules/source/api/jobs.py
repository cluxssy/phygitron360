"""
Phygitron 360 — Source Module: Jobs & Scoring API
===================================================
Job roles management, ATS scoring, candidate invite workflow,
and invite tracking for the Talent Vault (Source) module.
"""
import json
import logging
import secrets
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Depends, Query, UploadFile, File
from pydantic import BaseModel

from backend.core.dependencies import get_current_user, require_permission
from backend.modules.source.services.job_service import JobService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/source", tags=["Source - Jobs & Scoring"])


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class JobRoleCreate(BaseModel):
    title: str
    description: Optional[str] = None
    required_skills: Optional[list] = None
    min_experience: int = 0
    folder_id: Optional[int] = None
    education_requirements: Optional[List[str]] = None
    careers_published: Optional[bool] = None


class JobRoleUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    required_skills: Optional[list] = None
    min_experience: Optional[int] = None
    folder_id: Optional[int] = None
    education_requirements: Optional[List[str]] = None
    careers_published: Optional[bool] = None


class ScoreFolderRequest(BaseModel):
    folder_id: int


class ScoreRequest(BaseModel):
    role_id: int
    candidate_ids: List[int]


class InviteRequest(BaseModel):
    candidate_ids: List[int]
    email_addresses: Optional[List[str]] = None
    job_role_id: Optional[int] = None
    deadline: Optional[str] = None
    subject: Optional[str] = None
    custom_body: Optional[str] = None


class CancelInviteRequest(BaseModel):
    candidate_ids: List[int]


class JobRolesBulkDeleteRequest(BaseModel):
    role_ids: List[int]


# ---------------------------------------------------------------------------
# Job Roles
# ---------------------------------------------------------------------------

def get_job_service(user=Depends(get_current_user)):
    return JobService(tenant_id=user.get('tenant_id', 'public'))

@router.post("/job-roles/import-preview")
async def import_job_roles_preview(
    files: List[UploadFile] = File(...),
    current_user: dict = Depends(require_permission("source.jobs.manage")),
    service: JobService = Depends(get_job_service),
):
    from backend.modules.source.services.job_import import MAX_BYTES, read_job_document, extract_role_drafts
    if not 1 <= len(files) <= 10:
        raise HTTPException(400, "Upload between 1 and 10 files")
    drafts, errors = [], []
    for file in files:
        try:
            content = await file.read(MAX_BYTES + 1)
            document = read_job_document(file.filename or "", content)
            for raw in await extract_role_drafts(service.ai_agents, document):
                try:
                    role = JobRoleCreate(**raw)
                    if not role.title.strip() or role.min_experience < 0:
                        raise ValueError("Invalid role title or experience")
                    drafts.append(role.model_dump() if hasattr(role, "model_dump") else role.dict())
                except (TypeError, ValueError):
                    errors.append({"file": file.filename, "error": "Invalid extracted role; please review document"})
        except Exception as exc:
            logger.warning("Job import failed: %s", type(exc).__name__)
            errors.append({"file": file.filename, "error": str(exc) if isinstance(exc, ValueError) else "Extraction failed"})
        finally:
            await file.close()
    return {"success": True, "data": drafts, "errors": errors}


@router.get("/job-roles")
def list_job_roles(
    current_user: dict = Depends(require_permission("source.jobs.view")),
    service: JobService = Depends(get_job_service)
):
    """List all job roles for this tenant."""
    roles = service.get_all_job_roles()
    return {"success": True, "data": roles}


@router.post("/job-roles")
async def create_job_role(
    body: JobRoleCreate,
    current_user: dict = Depends(require_permission("source.jobs.manage")),
    service: JobService = Depends(get_job_service),
):
    """
    Create a new job role.
    If description is provided but no required_skills, attempts AI skill extraction.
    """
    role_id = await service.create_job_role({
        "title": body.title,
        "description": body.description,
        "required_skills": body.required_skills or [],
        "min_experience": body.min_experience,
        "folder_id": body.folder_id,
        "education_requirements": body.education_requirements or [],
        "careers_published": bool(body.careers_published),
    })
    return {"success": True, "message": "Job role created", "data": {"id": role_id}}


@router.put("/job-roles/{role_id}")
async def update_job_role(
    role_id: int,
    body: JobRoleUpdate,
    current_user: dict = Depends(require_permission("source.jobs.manage")),
    service: JobService = Depends(get_job_service),
):
    """Update an existing job role."""
    updates = {}
    if body.title is not None:
        updates["title"] = body.title
    if body.description is not None:
        updates["description"] = body.description
    if body.required_skills is not None:
        import json
        updates["required_skills"] = body.required_skills
    if body.min_experience is not None:
        updates["min_experience"] = body.min_experience
    if body.folder_id is not None:
        updates["folder_id"] = body.folder_id

    if body.education_requirements is not None:
        updates["education_requirements"] = body.education_requirements
    if body.careers_published is not None:
        updates["careers_published"] = body.careers_published
    updated = await service.update_job_role(role_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Job role not found")

    return {"success": True, "message": "Job role updated", "data": {"id": role_id}}


@router.delete("/job-roles/{role_id}")
def delete_job_role(
    role_id: int,
    current_user: dict = Depends(require_permission(["source.jobs.manage", "source.candidates.manage"])),
    service: JobService = Depends(get_job_service)
):
    """Delete a single job role with cascade on invites and ai_scores."""
    try:
        deleted = service.delete_job_role(role_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Job role not found")
        return {"success": True, "message": "Job role deleted"}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to delete job role %s: %s", role_id, exc)
        raise HTTPException(status_code=500, detail=f"Failed to delete job role: {str(exc)}")


@router.post("/job-roles/bulk-delete")
def delete_job_roles_bulk(
    body: JobRolesBulkDeleteRequest,
    current_user: dict = Depends(require_permission(["source.jobs.manage", "source.candidates.manage"])),
    service: JobService = Depends(get_job_service)
):
    """Delete multiple job roles by ID and cascade delete their invites, ai_scores, and tags from candidates."""
    try:
        deleted_count = service.delete_job_roles_bulk(body.role_ids)
        return {"success": True, "message": f"{deleted_count} job role(s) deleted", "deleted_count": deleted_count}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to bulk delete job roles: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to delete job roles: {str(exc)}")


@router.post("/job-roles/bulk-delete")
def delete_job_roles_bulk(
    body: JobRolesBulkDeleteRequest,
    current_user: dict = Depends(require_permission("source.jobs.manage")),
    service: JobService = Depends(get_job_service)
):
    """Delete multiple job roles by ID and cascade delete their invites, ai_scores, and tags from candidates."""
    deleted_count = service.delete_job_roles_bulk(body.role_ids)
    return {"success": True, "message": f"{deleted_count} job role(s) deleted", "deleted_count": deleted_count}


@router.delete("/job-roles")
def delete_all_job_roles(
    current_user: dict = Depends(require_permission(["source.jobs.manage", "source.candidates.manage"])),
    service: JobService = Depends(get_job_service)
):
    """Delete ALL job roles for this tenant (with cascade)."""
    try:
        service.delete_all_job_roles()
        return {"success": True, "message": "All job roles deleted"}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to delete all job roles: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to delete all job roles: {str(exc)}")


@router.get("/job-roles/{role_id}/rankings")
def get_candidate_rankings(
    role_id: int,
    current_user: dict = Depends(require_permission("source.jobs.view")),
    service: JobService = Depends(get_job_service)
):
    """Get candidates ranked by AI score for a specific job role."""
    rankings = service.get_candidate_rankings(role_id)
    return {"success": True, "data": rankings}


@router.get("/job-roles/{role_id}/score-status")
def get_score_status(
    role_id: int,
    current_user: dict = Depends(require_permission("source.jobs.view")),
    service: JobService = Depends(get_job_service)
):
    """Return when scores were last computed for this role and how many candidates are scored."""
    last_scored_at = service.ai_score_repo.get_last_scored_at(role_id)
    scored_count = service.ai_score_repo.get_scored_count(role_id)
    return {
        "success": True,
        "data": {
            "last_scored_at": last_scored_at.isoformat() if last_scored_at else None,
            "scored_count": scored_count,
        }
    }


@router.post("/job-roles/{role_id}/score-folder")
def score_folder_candidates(
    role_id: int,
    body: ScoreFolderRequest,
    current_user: dict = Depends(require_permission("source.evaluations.manage")),
    service: JobService = Depends(get_job_service)
):
    """Run ATS role-fit scoring for only the candidates in a specific role folder."""
    try:
        results = service.score_folder_candidates(role_id, body.folder_id)
        return {
            "success": True,
            "message": f"Scored {len(results)} candidate(s) from folder.",
            "data": results,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as exc:
        logger.exception(f"score_folder(role={role_id}, folder={body.folder_id}) failed: {exc}")
        raise HTTPException(status_code=500, detail="Something went wrong while scoring folder candidates. Please try again.")


@router.post("/job-roles/{role_id}/auto-rank")
async def auto_rank_candidates(
    role_id: int,
    folder_id: Optional[int] = Query(None),
    tag: Optional[str] = Query(None),
    tags: Optional[List[str]] = Query(None),
    current_user: dict = Depends(require_permission("source.jobs.manage")),
    service: JobService = Depends(get_job_service)
):
    """
    Trigger ATS scoring for candidates against a specific role.
    If tags or tag is provided, scores only candidates with those tags.
    If folder_id is provided, scores only that folder.
    Otherwise, fires background scoring task for all candidates.
    """
    try:
        all_tags = []
        if tags:
            all_tags.extend(tags)
        if tag and tag not in all_tags:
            all_tags.append(tag)

        if all_tags:
            results = service.auto_rank_candidates(role_id, tags=all_tags)
            return {
                "success": True,
                "message": f"Scored {len(results)} candidate(s) matching selected tag(s).",
                "data": results,
            }

        role = service.repo.get_job_role_by_id(role_id)
        target_folder = folder_id or (role.get("folder_id") if role else None)
        if target_folder:
            results = service.score_folder_candidates(role_id, target_folder)
            return {
                "success": True,
                "message": f"Scored {len(results)} candidate(s) from folder.",
                "data": results,
            }

        from backend.modules.source.services.ats_tasks import score_all_candidates_for_role
        score_all_candidates_for_role.delay(role_id, service.tenant_id)
        return {
            "success": True,
            "message": "Scoring started in background. Scores will update within ~30 seconds.",
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as exc:
        logger.exception(f"auto_rank({role_id}) failed: {exc}")
        raise HTTPException(status_code=500, detail="Something went wrong while starting scoring for this role. Please try again.")


# ---------------------------------------------------------------------------
# Score selected candidates
# ---------------------------------------------------------------------------

@router.post("/score-candidates")
def score_candidates(
    body: ScoreRequest,
    current_user: dict = Depends(require_permission("source.evaluations.manage")),
    service: JobService = Depends(get_job_service)
):
    """
    Run ATS role-fit scoring for selected candidates against a role.
    Upserts results into ai_scores table.
    """
    try:
        results = service.score_selected_candidates(body.role_id, body.candidate_ids)
        return {"success": True, "data": results}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as exc:
        logger.exception(f"score_candidates(role={body.role_id}) failed: {exc}")
        raise HTTPException(status_code=500, detail="Something went wrong while scoring these candidates. Please try again.")


# ---------------------------------------------------------------------------
# Invite workflow
# ---------------------------------------------------------------------------

@router.post("/send-invite", dependencies=[Depends(require_permission("source.jobs.manage"))])
def send_invites(
    body: InviteRequest,
    current_user: dict = Depends(get_current_user),
    service: JobService = Depends(get_job_service)
):
    """
    Send talent-portal invitations to a list of candidates for a job role.
    Generates temp credentials, inserts candidate_invite row, and emails (best-effort).
    """
    hr_id = current_user.get("id")
    try:
        result = service.send_invites(
            role_id=body.job_role_id,
            hr_id=hr_id,
            candidate_ids=body.candidate_ids,
            email_addresses=body.email_addresses,
            deadline=body.deadline,
            subject=body.subject,
            custom_body=body.custom_body
        )
        return {
            "success": True,
            "message": f"Invites sent to {result['sent']} candidate(s)",
            "data": result,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as exc:
        logger.exception(f"send_invites failed: {exc}")
        raise HTTPException(status_code=500, detail="Something went wrong while sending invites. Please try again.")


@router.post("/cancel-invite", dependencies=[Depends(require_permission("source.jobs.manage"))])
def cancel_invites(
    body: CancelInviteRequest,
    service: JobService = Depends(get_job_service)
):
    """
    Cancel an invite for candidates. Deletes the trainee user account and converts them back to active candidate.
    """
    try:
        result = service.cancel_invites(candidate_ids=body.candidate_ids)
        return {
            "success": True,
            "message": f"Cancelled invites for {result['cancelled']} candidate(s)",
            "data": result,
        }
    except Exception as exc:
        logger.exception(f"cancel_invites failed: {exc}")
        raise HTTPException(status_code=500, detail="Something went wrong while cancelling invites. Please try again.")


@router.get("/invite-status/{job_role_id}", dependencies=[Depends(require_permission("source.jobs.manage"))])
def get_invite_status(
    job_role_id: int,
    service: JobService = Depends(get_job_service)
):
    """Get invite tracking details (sent/opened/logged_in timestamps) for a role."""
    try:
        invites = service.get_invite_status(job_role_id)
        return {"success": True, "data": invites}
    except Exception as exc:
        logger.exception(f"get_invite_status({job_role_id}) failed: {exc}")
        raise HTTPException(status_code=500, detail="Something went wrong while loading invite status. Please try again.")


@router.get("/tags", dependencies=[Depends(require_permission("source.candidates.view"))])
def get_source_tags_alias(user=Depends(get_current_user)):
    """Alias for /api/source/candidates/tags under /api/source/tags."""
    try:
        from backend.modules.source.services.candidate_service import CandidateService
        tenant_id = user.get("tenant_id") if user else None
        service = CandidateService(tenant_id=tenant_id)
        data = service.get_all_tags()
        return {"success": True, "data": data}
    except Exception as exc:
        logger.exception(f"get_source_tags_alias failed: {exc}")
        raise HTTPException(status_code=500, detail="Failed to fetch tags.")
