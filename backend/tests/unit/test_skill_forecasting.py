from datetime import datetime, timezone
from unittest.mock import MagicMock, AsyncMock, patch
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.modules.source.data.skills_market_baseline import BASELINE_SKILLS
from backend.modules.source.services.skill_forecast_service import (
    holt_damped_forecast,
    SkillForecastService,
)
from backend.modules.source.api import forecasting as forecasting_api


def test_holt_damped_forecast_rising_and_bounded():
    series = [20, 25, 30, 36, 42, 48, 55, 62]
    res = holt_damped_forecast(series, horizon=6)
    assert res["current_level"] == 62.0
    assert res["projected_end"] > 62.0
    assert res["projected_end"] <= 100.0
    assert len(res["points"]) == 6
    for pt in res["points"]:
        assert 0.0 <= pt["p10"] <= pt["p50"] <= pt["p90"] <= 100.0


def test_holt_damped_forecast_declining():
    series = [65, 60, 56, 51, 46, 42, 38, 34]
    res = holt_damped_forecast(series, horizon=6)
    assert res["projected_end"] < 34.0
    assert res["slope"] < 0


def _make_mock_service():
    service = SkillForecastService(tenant_id="tenant_test")
    mock_repo = MagicMock()
    mock_repo.get_public_baselines.return_value = BASELINE_SKILLS
    mock_repo.get_tenant_modules_enabled.return_value = ["source"]
    now = datetime.now(timezone.utc)
    mock_repo.fetch_tenant_job_roles.return_value = [
        {
            "id": 1,
            "title": "Senior QA Automation Engineer",
            "description": "Playwright and API automation",
            "required_skills": [
                {"name": "Manual Testing", "level": "required"},
                {"name": "Selenium", "level": "required"},
                {"name": "Python", "level": "preferred"},
            ],
            "min_experience": 3,
            "created_at": now,
        },
        {
            "id": 2,
            "title": "AI Engineer",
            "description": "Build RAG and agentic workflows",
            "required_skills": [
                {"name": "Python", "level": "required"},
                {"name": "RAG", "level": "required"},
                {"name": "LangGraph", "level": "preferred"},
            ],
            "min_experience": 2,
            "created_at": now,
        },
    ]
    mock_repo.fetch_tenant_candidates.return_value = [
        {
            "id": 101,
            "full_name": "Asha Rao",
            "current_designation": "ML Engineer",
            "total_experience_years": 4,
            "primary_skills": ["Python", "LangChain", "LLM", "FastAPI"],
            "secondary_skills": ["RAG", "PostgreSQL"],
            "status": "active",
            "created_at": now,
        },
        {
            "id": 102,
            "full_name": "Vikram Sen",
            "current_designation": "QA Lead",
            "total_experience_years": 5,
            "primary_skills": ["Selenium", "Manual Testing", "API Testing"],
            "secondary_skills": ["Java"],
            "status": "new",
            "created_at": now,
        },
    ]
    mock_repo.fetch_tenant_applications.return_value = []
    mock_repo.fetch_optional_employee_skill_matrix.return_value = []
    mock_repo.get_skill_timeseries.return_value = []
    mock_repo.get_latest_pulse_run.return_value = None
    mock_repo.get_emerging_signals.return_value = []

    saved_forecasts = {}

    def _replace_forecasts(horizon, rows):
        saved_forecasts[horizon] = rows

    def _get_cached_forecasts(horizon_months=6):
        return saved_forecasts.get(horizon_months, [])

    mock_repo.replace_forecasts.side_effect = _replace_forecasts
    mock_repo.get_cached_forecasts.side_effect = _get_cached_forecasts

    mock_job_repo = MagicMock()
    mock_job_repo.get_job_role_by_id.return_value = mock_repo.fetch_tenant_job_roles.return_value[0]

    service.repo = mock_repo
    service.job_repo = mock_job_repo
    return service


def test_recompute_and_overview_flow():
    service = _make_mock_service()
    summary = service.recompute_forecasts(horizons=(3, 6, 12))
    assert summary["role_count"] == 2
    assert summary["candidate_count"] == 2
    assert summary["skills_evaluated"] >= len(BASELINE_SKILLS)

    overview = service.get_overview(horizon_months=6, domain="all", trend="all")
    assert overview["horizon_months"] == 6
    assert overview["kpis"]["emerging_skills_count"] > 0
    assert overview["module_enrichment"]["source"] is True
    assert overview["module_enrichment"]["deploy"] is False
    assert len(overview["transitions"]) > 0


def test_adjacent_candidate_matching():
    service = _make_mock_service()
    service.recompute_forecasts(horizons=(6,))
    detail = service.get_skill_detail("langgraph", horizon_months=6)
    assert detail["found"] is True
    # Asha Rao has Python, LangChain, LLM, RAG which are adjacent to LangGraph
    adj = detail["adjacent_candidates"]
    assert len(adj) >= 1
    assert adj[0]["full_name"] == "Asha Rao"
    assert adj[0]["has_direct_skill"] is False
    assert adj[0]["adjacency_readiness_pct"] > 0


def test_role_future_proofing_simulator():
    service = _make_mock_service()
    service.recompute_forecasts(horizons=(6, 12))
    sim = service.simulate_role_future_readiness(job_role_id=1, horizon_months=12)
    assert sim["role_title"] == "Senior QA Automation Engineer"
    aging_norms = {s["skill_normalized"] for s in sim["aging_skills"]}
    assert "manual testing" in aging_norms
    assert "selenium" in aging_norms
    rec_norms = {r["skill_normalized"] for r in sim["recommended_additions"]}
    assert "playwright" in rec_norms or "ai test automation" in rec_norms


def test_forecasting_api_router_endpoints():
    service = _make_mock_service()
    service.recompute_forecasts(horizons=(6, 12))

    app = FastAPI()
    app.include_router(forecasting_api.router)
    app.dependency_overrides[forecasting_api.get_current_user] = lambda: {
        "tenant_id": "tenant_test",
        "roles": ["super_admin"],
        "permissions": {"source.forecast.view": True, "source.jobs.manage": True},
    }
    app.dependency_overrides[forecasting_api.get_forecast_service] = lambda: service

    mock_job_svc = MagicMock()
    mock_job_svc.create_job_role = AsyncMock(return_value=42)
    app.dependency_overrides[forecasting_api.get_job_service] = lambda: mock_job_svc

    client = TestClient(app)

    r_overview = client.get("/api/source/forecast/overview?horizon=6")
    assert r_overview.status_code == 200
    assert r_overview.json()["success"] is True

    r_skill = client.get("/api/source/forecast/skills/langgraph?horizon=6")
    assert r_skill.status_code == 200
    assert r_skill.json()["data"]["skill"]["skill_normalized"] == "langgraph"

    r_sim = client.post("/api/source/forecast/role-simulator", json={"job_role_id": 1, "horizon_months": 12})
    assert r_sim.status_code == 200
    assert "future_readiness_score" in r_sim.json()["data"]

    r_draft = client.post(
        "/api/source/forecast/create-role-draft",
        json={"title": "Agentic AI Engineer", "required_skills": ["Python", "LangGraph", "RAG"]},
    )
    assert r_draft.status_code == 200
    assert r_draft.json()["data"]["role_id"] == 42

    # Phase 2 Market Pulse endpoints
    from backend.modules.source.services.market_pulse_service import MarketPulseService
    mock_pulse = MagicMock(spec=MarketPulseService)
    mock_pulse.get_pulse_status.return_value = {
        "connectors": [{"id": "github", "name": "GitHub Ecosystem Velocity", "enabled": True, "mode": "Public API"}],
        "latest_run": {"id": 1, "status": "completed", "started_at": "2026-11-30T10:00:00"},
        "external_emerging_signals": [
            {"skill_normalized": "model context protocol", "skill_display": "Model Context Protocol (MCP)", "domain": "AI & Data", "signal_source": "github,hackernews", "signal_score": 88.5, "mention_count": 42}
        ],
    }
    mock_pulse.sync_market_pulse = AsyncMock(return_value={
        "run_id": 2,
        "status": "completed",
        "sources_succeeded": ["github", "hackernews", "registries"],
        "skills_updated": 10,
        "new_emerging_discovered": 4,
    })
    mock_pulse.promote_emerging_skill.return_value = {
        "promoted": True,
        "skill_normalized": "model context protocol",
        "recompute_summary": {"skills_evaluated": 31},
    }
    app.dependency_overrides[forecasting_api.get_market_pulse_service] = lambda: mock_pulse

    r_status = client.get("/api/source/forecast/market-pulse/status")
    assert r_status.status_code == 200
    assert len(r_status.json()["data"]["external_emerging_signals"]) == 1

    r_sync = client.post("/api/source/forecast/market-pulse/sync", json={"recompute_tenant": True})
    assert r_sync.status_code == 200
    assert r_sync.json()["data"]["status"] == "completed"

    r_promote = client.post(
        "/api/source/forecast/market-pulse/promote",
        json={"skill_normalized": "model context protocol", "skill_display": "Model Context Protocol (MCP)", "domain": "AI & Data"},
    )
    assert r_promote.status_code == 200
    assert r_promote.json()["data"]["promoted"] is True


@pytest.mark.anyio
async def test_market_pulse_sync_fault_tolerant_and_blending():
    from backend.modules.source.services.market_pulse_service import MarketPulseService

    pulse = MarketPulseService(tenant_id="public")
    mock_repo = MagicMock()
    mock_repo.get_public_baselines.return_value = BASELINE_SKILLS
    mock_repo.create_pulse_run.return_value = 99
    mock_repo.upsert_emerging_signals.side_effect = lambda sigs: len(sigs)
    mock_repo.upsert_discovered_baselines.side_effect = lambda items: len(items)
    mock_repo.apply_market_baseline_updates.side_effect = lambda ups: len(ups)
    pulse.repo = mock_repo

    # Simulate one failing connector (Adzuna raises) + succeeding dynamic HN/GitHub/SO/Registries
    pulse.fetch_adzuna_signals = AsyncMock(side_effect=RuntimeError("Adzuna timeout"))
    pulse.fetch_hn_hiring_trends = AsyncMock(return_value={
        "status": "ok",
        "scores": {"fastapi": 82.0, "clickhouse": 74.0},
        "discovered": [
            {
                "skill_normalized": "clickhouse",
                "skill_display": "ClickHouse",
                "category": "Live Job Feed",
                "domain": "AI & Data",
                "demand_index": 74.0,
                "velocity_3m": 16.0,
                "velocity_6m": 28.0,
                "acceleration": 4.0,
                "trend_status": "emerging",
                "emerging_score": 78.0,
                "monthly_series": [50.0] * 12,
                "rationale": "Live HN hiring mentions",
                "source": "live:hn_hiring",
            }
        ],
    })
    pulse.fetch_github_dynamic_discovery = AsyncMock(return_value={
        "status": "ok",
        "scores": {"langgraph": 90.0, "model context protocol": 88.0},
        "discovered": [
            {
                "skill_normalized": "model context protocol",
                "skill_display": "Model Context Protocol (MCP)",
                "category": "GitHub Trending",
                "domain": "AI & Data",
                "demand_index": 88.0,
                "velocity_3m": 20.0,
                "velocity_6m": 38.0,
                "acceleration": 6.0,
                "trend_status": "emerging",
                "emerging_score": 88.0,
                "monthly_series": [55.0] * 12,
                "rationale": "Trending on GitHub",
                "source": "live:github",
            },
            {
                "skill_normalized": "langgraph",
                "skill_display": "LangGraph",
                "category": "GitHub Trending",
                "domain": "AI & Data",
                "demand_index": 90.0,
                "velocity_3m": 18.0,
                "velocity_6m": 32.0,
                "acceleration": 5.0,
                "trend_status": "emerging",
                "emerging_score": 90.0,
                "monthly_series": [60.0] * 12,
                "rationale": "Already in BASELINE_SKILLS",
                "source": "live:github",
            },
        ],
        "emerging": [
            {
                "skill_normalized": "model context protocol",
                "skill_display": "Model Context Protocol (MCP)",
                "domain": "AI & Data",
                "signal_source": "github",
                "signal_score": 88.0,
                "mention_count": 25,
                "sample_context": "1,200 active repos",
            },
        ],
    })
    pulse.fetch_stackoverflow_tags = AsyncMock(return_value={
        "status": "ok",
        "scores": {"java": 88.0},
        "discovered": [
            {
                "skill_normalized": "java",
                "skill_display": "Java",
                "category": "Developer Ecosystem",
                "domain": "Software Engineering",
                "demand_index": 88.0,
                "velocity_3m": 1.5,
                "velocity_6m": 3.0,
                "acceleration": 0.2,
                "trend_status": "stable",
                "emerging_score": 50.0,
                "monthly_series": [86.0] * 12,
                "rationale": "Stack Overflow popular tag",
                "source": "live:stackoverflow",
            }
        ],
    })
    pulse.fetch_registry_signals = AsyncMock(return_value={
        "status": "ok",
        "scores": {"model context protocol": 85.0},
        "emerging": [],
    })
    pulse.fetch_arxiv_weak_signals = AsyncMock(return_value={
        "status": "ok",
        "scores": {"post-quantum cryptography": 62.0},
        "discovered": [
            {
                "skill_normalized": "post-quantum cryptography",
                "skill_display": "Post-Quantum Cryptography",
                "category": "R&D Weak Signal (arXiv)",
                "domain": "Cloud & Security",
                "demand_index": 62.0,
                "velocity_3m": 15.0,
                "velocity_6m": 28.0,
                "acceleration": 6.0,
                "trend_status": "emerging",
                "emerging_score": 78.0,
                "monthly_series": [40.0] * 12,
                "rationale": "arXiv preprints",
                "source": "live:arxiv",
            }
        ],
    })
    pulse.lookup_esco_uri = AsyncMock(return_value="")

    res = await pulse.sync_market_pulse(trigger_type="manual", recompute_tenant=False)
    assert res["status"] == "completed"
    assert "github" in res["sources_succeeded"]
    assert "hn_hiring" in res["sources_succeeded"]
    assert "stackoverflow" in res["sources_succeeded"]
    assert "arxiv" in res["sources_succeeded"]
    assert "adzuna" not in res["sources_succeeded"]
    # Discovered 'clickhouse', 'model context protocol', 'java', 'post-quantum cryptography'
    assert res["new_emerging_discovered"] == 4
    assert res["skills_updated"] >= 6
    mock_repo.finish_pulse_run.assert_called_once()


def test_ensemble_ml_forecaster_and_regions():
    from backend.modules.source.services.ml_skill_forecaster import EnsembleSkillForecaster

    ens = EnsembleSkillForecaster()
    assert ens.has_sklearn is True
    assert ens.has_statsmodels is True
    assert ens.has_scipy is True

    panel = {
        b["skill_normalized"]: {"domain": b["domain"], "series": b["monthly_series"]}
        for b in BASELINE_SKILLS
    }
    fit_meta = ens.fit_panel(panel)
    assert fit_meta["gbr_fitted"] is True
    assert "HistGradientBoosting" in fit_meta["models_active"]

    fc_10y = ens.forecast(
        [20, 24, 29, 34, 40, 46, 52, 58, 64, 69, 74, 78],
        horizon_months=120,
        domain="AI & Data",
        trend_status="emerging",
        velocity_6m=46.0,
    )
    assert len(fc_10y["points"]) == 10
    assert fc_10y["projected_end"] > 78.0
    assert "10-Year ML Outlook" in fc_10y["outlook"]
    assert 55.0 <= fc_10y["accuracy"] <= 98.5
    for pt in fc_10y["points"]:
        assert isinstance(pt["delta"], (int, float))
        assert isinstance(pt["driver"], str) and len(pt["driver"]) > 0
        assert isinstance(pt["reason"], str) and len(pt["reason"]) > 15

    dec_10y = ens.forecast(
        [75, 70, 64, 58, 51, 45],
        horizon_months=120,
        domain="Web & Mobile",
        trend_status="declining",
        velocity_6m=-22.0,
        evolving_to=["React 19", "HTMX"],
    )
    assert len(dec_10y["points"]) == 10
    assert dec_10y["projected_end"] < 45.0
    for pt in dec_10y["points"]:
        assert isinstance(pt["delta"], (int, float))
        assert isinstance(pt["driver"], str) and len(pt["driver"]) > 0
        assert isinstance(pt["reason"], str) and len(pt["reason"]) > 15

    # Verify US / Europe / India regional diffusion on overview
    service = _make_mock_service()
    service.recompute_forecasts(horizons=(120,))
    ov_us = service.get_overview(horizon_months=120, region="us")
    ov_eu = service.get_overview(horizon_months=120, region="europe")
    ov_in = service.get_overview(horizon_months=120, region="india")
    assert ov_us["region_profile"]["standards"] == "O*NET & BLS"
    assert ov_eu["region_profile"]["standards"] == "ESCO, UK Skills & Eurostat"
    assert ov_in["region_profile"]["standards"] == "NCO, NSDC & NASSCOM"
    assert "HistGradientBoosting" in ov_us["ml_models_active"]
    first_series = ov_us["skills"][0]["forecast_series"]
    assert any(pt.get("driver") and pt.get("reason") for pt in first_series if pt["type"] == "forecast")
    for pt in first_series:
        assert isinstance(pt.get("driver"), str) and len(pt["driver"]) > 0
        assert isinstance(pt.get("reason"), str) and len(pt["reason"]) > 10
        if pt["type"] == "forecast":
            assert isinstance(pt.get("delta"), (int, float))


def test_ten_year_lifecycle_forecast():
    from backend.modules.source.services.skill_forecast_service import long_horizon_lifecycle_forecast

    em = long_horizon_lifecycle_forecast([30, 45, 62], horizon_months=120, trend_status="emerging", velocity_6m=40.0)
    assert len(em["points"]) == 10
    assert em["projected_end"] > 62.0
    assert "10-Year Outlook" in em["outlook"]
    for pt in em["points"]:
        assert pt["p10"] <= pt["p50"] <= pt["p90"]

    dec = long_horizon_lifecycle_forecast([60, 50, 42], horizon_months=120, trend_status="declining", velocity_6m=-15.0)
    assert len(dec["points"]) == 10
    assert dec["projected_end"] < 42.0

    service = _make_mock_service()
    service.recompute_forecasts(horizons=(120,))
    ov_10y = service.get_overview(horizon_months=120)
    assert ov_10y["horizon_months"] == 120
    assert len(ov_10y["skills"][0]["forecast_series"]) == 12  # 2 baseline years + 10 forecast years


def test_phase3_cross_module_isolation_and_4b_planner():
    service = _make_mock_service()
    service.recompute_forecasts(horizons=(6,))

    # Case 1: Standalone (only 'source' enabled) -> bridges disabled, planner still works
    detail_isolated = service.get_skill_detail("langgraph", horizon_months=6)
    assert detail_isolated["module_bridges"] == {
        "deploy_enabled": False,
        "verify_enabled": False,
        "forge_enabled": False,
    }
    assert detail_isolated["adjacent_employees"] == []
    assert detail_isolated["verify_coverage"] is None
    assert detail_isolated["forge_courses"] == []

    # Case 2: All modules enabled -> Employee Central, Verify & Forge bridges active
    service.repo.get_tenant_modules_enabled.return_value = ["source", "deploy", "verify", "forge"]
    service.repo.fetch_optional_employee_skill_matrix.return_value = [
        {
            "employee_code": "EMP001",
            "user_id": 10,
            "employee_name": "Neha Kulkarni",
            "team": "AI Platform",
            "designation": "Senior Python Dev",
            "primary_skillset": "Python, LangChain, LLM",
            "secondary_skillset": "FastAPI, PostgreSQL",
            "experience_years": "5",
        }
    ]
    service.repo.fetch_optional_verify_skill_signals.return_value = {
        "assessments": [{"id": 7, "title": "LangGraph & LLM Eval", "status": "published", "type": "mixed"}],
        "question_skills": [{"assessment_id": 7, "skill_id": 1, "tags": ["langgraph"], "skill_normalized": "langgraph"}],
        "results": [{"assessment_id": 7, "score": 84.0, "pass_status": True, "weak_skill_ids": []}],
    }
    service.repo.fetch_optional_forge_courses.return_value = [
        {
            "id": 55,
            "title": "Building Stateful Agents with LangGraph",
            "description": "Hands-on LangGraph & agentic workflows",
            "category": "AI & Data",
            "difficulty": "intermediate",
            "estimated_hours": 6.0,
            "status": "published",
        }
    ]
    service.repo.enroll_employees_in_forge_course.return_value = {"enrolled_count": 1, "skipped_existing": 0}
    service.repo.create_verify_assessment_draft.return_value = {"assessment_id": 88, "title": "LangGraph Check", "questions_seeded": 3}

    plan = service.simulate_4b_scenario(
        skill_normalized="langgraph",
        target_headcount=4,
        horizon_months=6,
        build_count=1,
        redeploy_count=1,
        buy_count=2,
        borrow_count=0,
    )
    assert plan["capacity"]["adjacent_employees_count"] == 1
    assert plan["capacity"]["matching_forge_courses_count"] == 1
    assert plan["metrics"]["internal_mobility_pct"] == 50.0
    assert plan["metrics"]["cost_savings_vs_pure_buy_pct"] > 0
    assert plan["verify_coverage"]["verified_pass_rate"] == 100.0

    # Router test for Phase 3 endpoints (both allowed and isolated 403)
    app = FastAPI()
    app.include_router(forecasting_api.router)
    app.dependency_overrides[forecasting_api.get_current_user] = lambda: {
        "user_id": 1,
        "tenant_id": "tenant_test",
        "roles": ["super_admin"],
        "permissions": {"source.forecast.view": True, "source.forecast.manage": True},
    }
    app.dependency_overrides[forecasting_api.get_forecast_service] = lambda: service
    client = TestClient(app)

    r_4b = client.post(
        "/api/source/forecast/4b-scenario",
        json={"skill_normalized": "langgraph", "target_headcount": 4, "build_count": 1, "buy_count": 3},
    )
    assert r_4b.status_code == 200

    r_enroll = client.post("/api/source/forecast/bridges/forge-enroll", json={"course_id": 55, "user_ids": [10]})
    assert r_enroll.status_code == 200
    assert r_enroll.json()["data"]["enrolled_count"] == 1

    r_verify = client.post("/api/source/forecast/bridges/verify-draft", json={"skill_normalized": "langgraph"})
    assert r_verify.status_code == 200
    assert r_verify.json()["data"]["assessment_id"] == 88

    # Severed module isolation check: disable forge & verify -> must return 403
    service.repo.get_tenant_modules_enabled.return_value = ["source"]
    assert client.post("/api/source/forecast/bridges/forge-enroll", json={"course_id": 55, "user_ids": [10]}).status_code == 403
    assert client.post("/api/source/forecast/bridges/verify-draft", json={"skill_normalized": "langgraph"}).status_code == 403


@pytest.mark.anyio
async def test_realtime_skill_predictor_and_emerging_radar():
    from backend.modules.source.services.market_pulse_service import (
        is_mature_core_skill,
        _infer_domain_from_topic,
        MarketPulseService,
    )
    from backend.modules.source.services.ml_skill_forecaster import _scipy_lifecycle_curve

    assert is_mature_core_skill("java") is True
    assert is_mature_core_skill("sql") is True
    assert is_mature_core_skill("mojo", so_questions=120, gh_repos=800) is False
    assert is_mature_core_skill("custom-legacy", so_questions=120000, gh_repos=50000) is True

    # Non-tech skills must NOT default to Software Engineering
    assert _infer_domain_from_topic("Telemarketing", has_dev_footprint=False) == "Sales, Marketing & CX"
    assert _infer_domain_from_topic("Financial Accounting", has_dev_footprint=False) == "Finance, Ops & HR"
    assert _infer_domain_from_topic("Supply Chain", has_dev_footprint=False) == "Finance, Ops & HR"

    # Anchored S-curve must never jump +25 pts in Year 1 from a low starting index
    sc_pts = _scipy_lifecycle_curve([26.0, 27.5, 29.0, 30.5, 32.0, 33.4], 10, "emerging", 25.0)
    assert sc_pts[0] - 33.4 <= 12.0
    assert sc_pts[-1] <= 66.0

    # Emerging skill (e.g. MCP) must NOT enter exponential decay even if velocity_6m is slightly negative
    mcp_pts = _scipy_lifecycle_curve([63.0, 62.5, 62.0, 61.8, 61.6, 61.5], 10, "emerging", -10.0)
    assert mcp_pts[2] > 61.5
    assert mcp_pts[-1] >= 58.0

    # Mature core stacks like MySQL, Redis, GCP, Ruby on Rails must not leak into Emerging Radar
    assert is_mature_core_skill("mysql") is True
    assert is_mature_core_skill("redis") is True
    assert is_mature_core_skill("google cloud") is True
    assert is_mature_core_skill("ruby on rails") is True

    service = _make_mock_service()
    radar = service.get_emerging_radar()
    assert radar["workspace_jds_scanned"] == 2
    radar_norms = {item["skill_normalized"] for item in radar["items"]}
    assert "java" not in radar_norms
    assert "sql" not in radar_norms
    assert "langgraph" in radar_norms

    mock_db_payload = {
        "skill_normalized": "mojo",
        "skill_display": "Mojo",
        "domain": "AI & Data",
        "demand_index": 64.0,
        "velocity_6m": 32.0,
        "trend_status": "emerging",
        "is_mature": False,
        "monthly_series": [42.0, 44.0, 46.0, 48.0, 50.0, 52.0, 54.0, 56.0, 58.0, 60.0, 62.0, 64.0],
        "esco_uri": None,
        "live_databases": {
            "stackoverflow": {"status": "ok", "count": 410},
            "github": {"status": "ok", "total_repos": 2400, "recent_6m_repos": 950},
            "hacker_news": {"status": "ok", "recent_6m_mentions": 120, "prior_6m_mentions": 60},
            "arxiv": {"status": "ok", "total_papers": 18},
            "npm": {"status": "ok", "total_packages": 12},
            "esco_uri": None,
        },
    }
    with patch.object(MarketPulseService, "query_realtime_skill_databases", new=AsyncMock(return_value=mock_db_payload)):
        res = await service.predict_skill_realtime("Mojo", horizon_months=120, region="us")
        res_12m = await service.predict_skill_realtime("Mojo", horizon_months=12, region="global")

    sk = res["skill"]
    assert sk["skill_normalized"] == "mojo"
    assert sk["trend_status"] == "emerging"
    assert sk["live_databases"]["github"]["total_repos"] == 2400
    assert len(sk["forecast_series"]) == 12
    assert any(pt.get("driver") and pt.get("reason") for pt in sk["forecast_series"] if pt["type"] == "forecast")

    sk_12 = res_12m["skill"]
    assert len(sk_12["forecast_series"]) == 24
    assert sk_12["forecast_series"][0]["type"] == "historical"
    assert sk_12["forecast_series"][-1]["type"] == "forecast"
