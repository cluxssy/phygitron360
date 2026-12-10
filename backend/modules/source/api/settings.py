"""Tenant-scoped Talent Central settings API."""
import asyncio
import copy
import hashlib
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from backend.common.services.storage_service import save_file_content

from backend.core.dependencies import require_module, require_permission
from backend.modules.source.services.candidate_service import invalidate_candidate_caches
from backend.modules.source.services.source_settings_service import (
    DEFAULT_SOURCE_SETTINGS,
    SourceSettingsService,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/source/settings",
    tags=["source-settings"],
    dependencies=[Depends(require_module("source"))],
)


class CriterionConfig(BaseModel):
    enabled: bool = True
    weight: float = 0.0


class SourceSettingsUpdate(BaseModel):
    scoring: Optional[Dict[str, CriterionConfig]] = None
    education_options: Optional[List[str]] = None
    auto_apply_role_filters: Optional[bool] = None
    careers_branding: Optional[Dict[str, Any]] = None


def _recalculate_tenant_scores(tenant_id: str):
    """Recalculate all role_fit scores for a single tenant only."""
    from backend.core.database import get_db_connection
    from backend.modules.source.services.ats_tasks import _run_score_all_candidates_for_role

    role_ids = []
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{tenant_id}", public')
            cur.execute("SELECT id FROM job_roles ORDER BY id")
            role_ids = [r[0] for r in cur.fetchall()]
    finally:
        conn.close()

    for rid in role_ids:
        try:
            _run_score_all_candidates_for_role(rid, tenant_id)
        except Exception as exc:
            logger.warning(f"[SourceSettings] Failed rescoring role {rid} in {tenant_id}: {exc}")
    invalidate_candidate_caches(tenant_id)


async def _schedule_rescore(tenant_id: str):
    invalidate_candidate_caches(tenant_id)
    loop = asyncio.get_running_loop()
    loop.run_in_executor(None, _recalculate_tenant_scores, tenant_id)


@router.get("")
def get_source_settings(
    current_user: dict = Depends(require_permission(["source.candidates.view", "source.jobs.view"])),
):
    tenant_id = current_user.get("tenant_id", "public")
    svc = SourceSettingsService(tenant_id=tenant_id)
    return {
        "success": True,
        "data": svc.get_settings(),
        "defaults": copy.deepcopy(DEFAULT_SOURCE_SETTINGS),
    }


@router.put("")
async def update_source_settings(
    body: SourceSettingsUpdate,
    current_user: dict = Depends(require_permission(["source.jobs.manage", "source.candidates.manage"])),
):
    tenant_id = current_user.get("tenant_id", "public")
    svc = SourceSettingsService(tenant_id=tenant_id)
    payload: Dict[str, Any] = {}
    if body.scoring is not None:
        payload["scoring"] = {k: v.dict() for k, v in body.scoring.items()}
    if body.education_options is not None:
        payload["education_options"] = body.education_options
    if body.auto_apply_role_filters is not None:
        payload["auto_apply_role_filters"] = body.auto_apply_role_filters
    if body.careers_branding is not None:
        payload["careers_branding"] = body.careers_branding

    try:
        result = svc.update_settings(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if result["scoring_changed"]:
        await _schedule_rescore(tenant_id)

    return {
        "success": True,
        "data": result["settings"],
        "defaults": copy.deepcopy(DEFAULT_SOURCE_SETTINGS),
        "recalculating": result["scoring_changed"],
        "message": "Talent Central settings updated" + (" and ATS scores recalculating." if result["scoring_changed"] else "."),
    }


@router.post("/reset")
async def reset_source_settings(
    current_user: dict = Depends(require_permission(["source.jobs.manage", "source.candidates.manage"])),
):
    tenant_id = current_user.get("tenant_id", "public")
    svc = SourceSettingsService(tenant_id=tenant_id)
    result = svc.reset_settings()

    if result["scoring_changed"]:
        await _schedule_rescore(tenant_id)

    return {
        "success": True,
        "data": result["settings"],
        "defaults": copy.deepcopy(DEFAULT_SOURCE_SETTINGS),
        "recalculating": result["scoring_changed"],
        "message": "Talent Central settings reset to defaults.",
    }


_LOGO_MAX_BYTES = 2 * 1024 * 1024


def _detect_image_ext(content: bytes) -> Optional[tuple]:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


@router.post("/careers-logo")
async def upload_careers_logo(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_permission(["source.jobs.manage", "source.candidates.manage"])),
):
    tenant_id = current_user.get("tenant_id", "public")
    try:
        content = await file.read(_LOGO_MAX_BYTES + 1)
    finally:
        await file.close()

    if not content or len(content) > _LOGO_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Logo must be a PNG, JPG, or WebP file under 2 MB")

    detected = _detect_image_ext(content)
    if not detected:
        raise HTTPException(status_code=400, detail="Only PNG, JPG, or WebP images are allowed")

    ext, content_type = detected
    digest = hashlib.sha256(content).hexdigest()[:12]
    safe_filename = f"careers_logo_{digest}{ext}"
    stored = await asyncio.to_thread(
        save_file_content,
        content=content,
        filename=safe_filename,
        content_type=content_type,
        tenant_id=tenant_id,
        module_name="source",
        data_type="company_logo",
    )
    if not stored:
        raise HTTPException(status_code=500, detail="Could not save logo")

    public_url = stored if str(stored).startswith(("http://", "https://")) else f"/api/careers/{tenant_id}/logo/{safe_filename}"
    return {"success": True, "logo_url": public_url}
