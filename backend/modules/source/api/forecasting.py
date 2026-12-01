"""
Phygitron 360 — Source Module: Skills Demand Forecasting API
=============================================================
Exposes predictive skills intelligence, skill flow transitions, adjacent
talent matching, and role future-proofing simulation for Talent Central.
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.core.dependencies import get_current_user, require_permission
from backend.core.permissions import P
from backend.modules.source.services.skill_forecast_service import SkillForecastService
from backend.modules.source.services.market_pulse_service import MarketPulseService
from backend.modules.source.services.job_service import JobService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/source/forecast", tags=["Source - Skills Forecasting"])


def get_forecast_service(user: dict = Depends(get_current_user)) -> SkillForecastService:
    return SkillForecastService(tenant_id=user.get("tenant_id", "public"))


def get_market_pulse_service(user: dict = Depends(get_current_user)) -> MarketPulseService:
    return MarketPulseService(tenant_id=user.get("tenant_id", "public"))


def get_job_service(user: dict = Depends(get_current_user)) -> JobService:
    return JobService(tenant_id=user.get("tenant_id", "public"))


class RoleSimulatorRequest(BaseModel):
    job_role_id: Optional[int] = None
    title: Optional[str] = None
    skills: Optional[List[str]] = None
    horizon_months: int = 12


class BriefRequest(BaseModel):
    horizon_months: int = 6
    domain: str = "all"


class DraftRoleFromForecastRequest(BaseModel):
    title: str
    description: Optional[str] = None
    required_skills: List[str]
    min_experience: int = 2


class PromoteSkillRequest(BaseModel):
    skill_normalized: str
    skill_display: str
    domain: str = "AI & Data"
    category: str = "Emerging Technology"
    initial_demand: float = 58.0


class SyncPulseRequest(BaseModel):
    recompute_tenant: bool = True


class Scenario4BRequest(BaseModel):
    skill_normalized: str
    target_headcount: int = 8
    horizon_months: int = 6
    build_count: int = 0
    redeploy_count: int = 0
    buy_count: int = 0
    borrow_count: int = 0


class ForgeEnrollBridgeRequest(BaseModel):
    course_id: int
    user_ids: List[int]


class VerifyDraftBridgeRequest(BaseModel):
    skill_normalized: str
    title: Optional[str] = None


@router.get("/overview")
def get_forecast_overview(
    horizon: int = Query(60, description="Forecast horizon in months: 3, 6, 12, 36, 60, or 120"),
    domain: str = Query("all", description="Domain filter"),
    trend: str = Query("all", description="Trend filter: all, emerging, rising, stable, declining"),
    region: str = Query("global", description="Market region: global, us, europe, india"),
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Get ML ensemble skill trend trajectories, regional diffusion, and live feed metadata."""
    data = service.get_overview(horizon_months=horizon, domain=domain, trend=trend, region=region)
    return {"success": True, "data": data}


@router.post("/recompute")
def recompute_tenant_forecasts(
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_MANAGE, P.SOURCE_JOBS_MANAGE])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Recompute time-series demand, skill graph edges, and 3M/6M/12M forecasts for the tenant."""
    summary = service.recompute_forecasts()
    return {"success": True, "data": summary}


@router.get("/skills/{skill_name}")
def get_skill_forecast_detail(
    skill_name: str,
    horizon: int = Query(6),
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Get detailed projection curve, workspace time-series, and adjacent candidates for a skill."""
    detail = service.get_skill_detail(skill_name, horizon_months=horizon)
    if not detail.get("found"):
        raise HTTPException(status_code=404, detail=f"Skill '{skill_name}' not found in forecast index.")
    return {"success": True, "data": detail}


@router.post("/role-simulator")
def simulate_role_readiness(
    body: RoleSimulatorRequest,
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Evaluate a job role or custom skill stack for 6M/12M future readiness."""
    try:
        res = service.simulate_role_future_readiness(
            job_role_id=body.job_role_id,
            custom_title=body.title,
            custom_skills=body.skills,
            horizon_months=body.horizon_months,
        )
        return {"success": True, "data": res}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/executive-brief")
async def generate_executive_brief(
    body: BriefRequest,
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Generate a grounded AI recruiter advisory brief from computed forecast metrics."""
    brief = await service.generate_executive_brief(
        horizon_months=body.horizon_months,
        domain=body.domain,
    )
    return {"success": True, "data": brief}


@router.post("/create-role-draft")
async def create_role_from_forecast(
    body: DraftRoleFromForecastRequest,
    current_user: dict = Depends(require_permission(P.SOURCE_JOBS_MANAGE)),
    job_service: JobService = Depends(get_job_service),
):
    """One-click 'Buy' action: create a Job Role in Talent Central from forecasted skills."""
    if not body.title.strip() or not body.required_skills:
        raise HTTPException(status_code=400, detail="Title and at least one skill are required.")
    structured_skills = [
        {"name": s.strip(), "level": "required" if idx < 3 else "preferred"}
        for idx, s in enumerate(body.required_skills)
        if s.strip()
    ]
    role_id = await job_service.create_job_role({
        "title": body.title.strip(),
        "description": body.description or f"Future-ready role generated from Skills Forecast ({', '.join(body.required_skills[:5])}).",
        "required_skills": structured_skills,
        "min_experience": body.min_experience,
    })
    return {"success": True, "data": {"role_id": role_id, "title": body.title.strip()}}


@router.get("/market-pulse/status")
def get_market_pulse_status(
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    pulse_service: MarketPulseService = Depends(get_market_pulse_service),
):
    """Get live Market Pulse connector status, latest sync run, and external emerging signals."""
    return {"success": True, "data": pulse_service.get_pulse_status()}


@router.post("/market-pulse/sync")
async def sync_market_pulse(
    body: SyncPulseRequest = SyncPulseRequest(),
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_MANAGE, P.SOURCE_JOBS_MANAGE])),
    pulse_service: MarketPulseService = Depends(get_market_pulse_service),
):
    """Trigger live external Market Pulse ingestion (GitHub, HN, PyPI/npm, Adzuna) and refresh forecasts."""
    res = await pulse_service.sync_market_pulse(
        trigger_type="manual",
        recompute_tenant=body.recompute_tenant,
    )
    return {"success": True, "data": res}


@router.post("/market-pulse/promote")
def promote_emerging_skill(
    body: PromoteSkillRequest,
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_MANAGE, P.SOURCE_JOBS_MANAGE])),
    pulse_service: MarketPulseService = Depends(get_market_pulse_service),
):
    """Promote an external emerging signal or unmapped workspace skill into the forecasting model."""
    res = pulse_service.promote_emerging_skill(
        skill_normalized=body.skill_normalized,
        skill_display=body.skill_display,
        domain=body.domain,
        category=body.category,
        initial_demand=body.initial_demand,
    )
    return {"success": True, "data": res}


@router.post("/4b-scenario")
def run_4b_scenario_planner(
    body: Scenario4BRequest,
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Simulate a Build / Buy / Borrow / Redeploy workforce plan for a forecasted skill."""
    try:
        data = service.simulate_4b_scenario(
            skill_normalized=body.skill_normalized,
            target_headcount=body.target_headcount,
            horizon_months=body.horizon_months,
            build_count=body.build_count,
            redeploy_count=body.redeploy_count,
            buy_count=body.buy_count,
            borrow_count=body.borrow_count,
        )
        return {"success": True, "data": data}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/bridges/forge-enroll")
def bridge_enroll_in_forge(
    body: ForgeEnrollBridgeRequest,
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_MANAGE, P.SOURCE_JOBS_MANAGE])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Cross-module Build bridge: enroll adjacent employees into a Learning Central course."""
    try:
        res = service.enroll_adjacent_cohort(
            course_id=body.course_id,
            user_ids=body.user_ids,
            assigned_by_id=current_user.get("user_id") or current_user.get("id"),
        )
        return {"success": True, "data": res}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/bridges/verify-draft")
def bridge_create_verify_assessment(
    body: VerifyDraftBridgeRequest,
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_MANAGE, P.SOURCE_JOBS_MANAGE])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """Cross-module Verify bridge: create a skill-validation assessment draft in Assessment Central."""
    try:
        res = service.create_skill_assessment_draft(
            skill_normalized=body.skill_normalized,
            title=body.title,
            created_by=current_user.get("user_id") or current_user.get("id"),
        )
        return {"success": True, "data": res}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/predict")
async def predict_any_skill_realtime(
    skill: str = Query(..., min_length=1, max_length=100),
    horizon_months: int = Query(120, ge=3, le=120),
    region: str = Query("global", pattern="^(global|us|europe|india)$"),
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """
    Real-time ML prediction for ANY searched skill by querying live external databases
    (Stack Overflow, GitHub, Hacker News, arXiv, npm, ESCO) + Workspace JDs & Resumes.
    """
    data = await service.predict_skill_realtime(
        skill_query=skill,
        horizon_months=horizon_months,
        region=region,
    )
    return {"success": True, "data": data}


@router.get("/emerging-radar")
def get_realtime_emerging_radar(
    current_user: dict = Depends(require_permission([P.SOURCE_FORECAST_VIEW, P.SOURCE_JOBS_VIEW])),
    service: SkillForecastService = Depends(get_forecast_service),
):
    """
    Real-time feed of newly emerging skills extracted from active Workspace JDs
    plus live external feeds (HN Hiring, GitHub, arXiv, PyPI/npm).
    """
    data = service.get_emerging_radar()
    return {"success": True, "data": data}
