"""
Phygitron 360 — Skills Demand Forecasting Service (Phase 1)
============================================================
Combines:
  1. Canonical skill normalization (ats_engine + open taxonomy aliases)
  2. Quantitative time-series demand/supply tracking & damped Holt forecasting
  3. Cold-start market blending (market baseline + tenant job_roles/candidates)
  4. Skill Flow & Adjacency Graph (evolving_to + co-occurrence adjacent_to)
  5. Adjacent Candidate Matcher & Role Future-Proofing Simulator
  6. Optional AI Executive Brief grounded strictly on computed metrics
"""
import json
import logging
import math
from collections import defaultdict, Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Dict, Any, Optional, Tuple

from backend.modules.source.services.ats_engine import _canonicalize_skill
from backend.modules.source.services.market_pulse_service import (
    MarketPulseService,
    _extract_skills_from_text_blob,
    is_mature_core_skill,
)
from backend.modules.source.services.ml_skill_forecaster import EnsembleSkillForecaster
from backend.modules.source.data.skills_market_baseline import BASELINE_SKILLS, get_baseline_map
from backend.modules.source.repositories.forecast_repo import ForecastRepository
from backend.modules.source.repositories.job_role_repo import JobRoleRepository

logger = logging.getLogger(__name__)

# Regional market standards & lead-lag diffusion profiles (US, Europe/UK, India)
REGION_PROFILES: Dict[str, Dict[str, Any]] = {
    "global": {
        "label": "Global Market",
        "standards": "Unified (O*NET + ESCO + NCO)",
        "lag_months": 0,
        "emerging_mult": 1.0,
        "compliance_mult": 1.0,
        "enterprise_mult": 1.0,
    },
    "us": {
        "label": "United States",
        "standards": "O*NET & BLS",
        "lag_months": 0,
        "emerging_mult": 1.07,
        "compliance_mult": 1.0,
        "enterprise_mult": 1.0,
    },
    "europe": {
        "label": "Europe & UK",
        "standards": "ESCO, UK Skills & Eurostat",
        "lag_months": 4,
        "emerging_mult": 0.98,
        "compliance_mult": 1.10,
        "enterprise_mult": 1.02,
    },
    "india": {
        "label": "India (GCC & IT)",
        "standards": "NCO, NSDC & NASSCOM",
        "lag_months": 8,
        "emerging_mult": 0.95,
        "compliance_mult": 0.98,
        "enterprise_mult": 1.08,
    },
}

_COMPLIANCE_SKILLS = {"ai security", "llm evaluation", "data governance", "cloud security", "zero trust", "finops"}
_ENTERPRISE_SKILLS = {"python", "java", "react", "typescript", "aws", "azure", "kubernetes", "sql", "playwright", "fastapi", "dbt", "snowflake"}


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, Decimal):
        return float(val)
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_json_list(val: Any) -> list:
    if val is None:
        return []
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return [s.strip() for s in val.split(",") if s.strip()]
    return []


def _month_sequence(n_months: int = 12, anchor: Optional[datetime] = None) -> List[str]:
    """Return trailing n_months YYYY-MM labels ordered oldest -> newest."""
    now = anchor or datetime.now(timezone.utc)
    y, m = now.year, now.month
    labels = []
    for _ in range(n_months):
        labels.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return list(reversed(labels))


def _future_months(horizon: int, anchor: Optional[datetime] = None) -> List[str]:
    """Return next `horizon` YYYY-MM labels starting after current month."""
    now = anchor or datetime.now(timezone.utc)
    y, m = now.year, now.month
    out = []
    for _ in range(horizon):
        m += 1
        if m == 13:
            m = 1
            y += 1
        out.append(f"{y:04d}-{m:02d}")
    return out


def holt_damped_forecast(
    series: List[float],
    horizon: int = 6,
    alpha: float = 0.45,
    beta: float = 0.25,
    phi: float = 0.88,
) -> Dict[str, Any]:
    """
    Damped Holt linear trend exponential smoothing.
    Produces point forecasts plus empirical p10/p90 intervals bounded to [0, 100].
    """
    clean = [max(0.0, min(100.0, float(x))) for x in (series or [])]
    if not clean:
        clean = [0.0] * 6
    if len(clean) == 1:
        clean = [clean[0], clean[0]]

    level = clean[0]
    trend = (clean[-1] - clean[0]) / max(len(clean) - 1, 1)
    residuals = []

    for val in clean[1:]:
        pred = level + phi * trend
        residuals.append(val - pred)
        prev_level = level
        level = alpha * val + (1.0 - alpha) * (level + phi * trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend

    rmse = math.sqrt(sum(r * r for r in residuals) / max(len(residuals), 1)) if residuals else 4.0
    rmse = max(rmse, 2.5)

    points = []
    damped_sum = 0.0
    for h in range(1, horizon + 1):
        damped_sum += phi ** h
        p50 = max(0.0, min(100.0, level + damped_sum * trend))
        spread = 1.28 * rmse * math.sqrt(h)
        points.append({
            "step": h,
            "p10": round(max(0.0, p50 - spread), 1),
            "p50": round(p50, 1),
            "p90": round(min(100.0, p50 + spread), 1),
        })

    return {
        "current_level": round(clean[-1], 1),
        "projected_end": points[-1]["p50"] if points else round(clean[-1], 1),
        "slope": round(trend, 2),
        "points": points,
    }


def long_horizon_lifecycle_forecast(
    series: List[float],
    horizon_months: int = 120,
    trend_status: str = "stable",
    velocity_6m: float = 0.0,
    anchor: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Multi-year (3Y / 5Y / 10Y) S-Curve adoption & half-life decay model.
    Outputs yearly checkpoints with widening uncertainty intervals bounded to [5, 98].
    """
    now = anchor or datetime.now(timezone.utc)
    clean = [max(5.0, min(98.0, float(x))) for x in (series or [50.0])]
    current = clean[-1]
    years = max(2, horizon_months // 12)

    points = []
    if trend_status == "emerging":
        # S-curve takeoff years 1-4, mainstream plateau ~85-94, slight commoditization by Y8-10
        ceiling = min(95.0, max(82.0, current + 22.0))
        k = 0.65
        t0 = 2.2
        raw_base = 1.0 / (1.0 + math.exp(-k * (0 - t0)))
        for yr in range(1, years + 1):
            s_val = 1.0 / (1.0 + math.exp(-k * (yr - t0)))
            progress = (s_val - raw_base) / max(1.0 - raw_base, 0.01)
            # Mild automation/tooling consolidation after year 6
            maturation_drag = max(0.0, (yr - 6) * 1.1)
            p50 = max(10.0, min(96.0, current + (ceiling - current) * progress - maturation_drag))
            spread = min(22.0, 4.5 * math.sqrt(yr))
            points.append({
                "label": f"{now.year + yr}",
                "p10": round(max(5.0, p50 - spread), 1),
                "p50": round(p50, 1),
                "p90": round(min(98.0, p50 + spread), 1),
            })
        outlook = (
            "10-Year Outlook: Rapid early adoption over Years 1–3, mainstream standardization by Years 4–6, "
            "then embedded into standard toolchains by Year 10."
        )
    elif trend_status == "rising":
        ceiling = min(95.0, max(current + 12.0, 78.0))
        for yr in range(1, years + 1):
            growth_factor = 1.0 - math.exp(-0.42 * yr)
            p50 = max(10.0, min(96.0, current + (ceiling - current) * growth_factor))
            spread = min(20.0, 4.0 * math.sqrt(yr))
            points.append({
                "label": f"{now.year + yr}",
                "p10": round(max(5.0, p50 - spread), 1),
                "p50": round(p50, 1),
                "p90": round(min(98.0, p50 + spread), 1),
            })
        outlook = (
            "10-Year Outlook: Steady expansion into core workflows over Years 1–5, stabilizing as an "
            "expected baseline capability by Year 10."
        )
    elif trend_status == "declining":
        floor = max(6.0, min(18.0, current * 0.25))
        half_life_rate = 0.22 if velocity_6m <= -12.0 else 0.14
        for yr in range(1, years + 1):
            p50 = max(floor, floor + (current - floor) * math.exp(-half_life_rate * yr))
            spread = min(16.0, 3.2 * math.sqrt(yr))
            points.append({
                "label": f"{now.year + yr}",
                "p10": round(max(4.0, p50 - spread), 1),
                "p50": round(p50, 1),
                "p90": round(min(95.0, p50 + spread), 1),
            })
        outlook = (
            "10-Year Outlook: Gradual legacy phase-out over Years 1–5; by Year 10 demand shrinks to "
            "maintenance of older systems—retrain talent into successor skills."
        )
    else:
        # Stable / evergreen foundational skill
        drift = max(-0.8, min(0.8, velocity_6m * 0.05))
        for yr in range(1, years + 1):
            p50 = max(15.0, min(96.0, current + drift * min(yr, 5)))
            spread = min(18.0, 3.5 * math.sqrt(yr))
            points.append({
                "label": f"{now.year + yr}",
                "p10": round(max(8.0, p50 - spread), 1),
                "p50": round(p50, 1),
                "p90": round(min(98.0, p50 + spread), 1),
            })
        outlook = (
            "10-Year Outlook: Durable foundational skill expected to remain relevant across the decade, "
            "though daily tasks will increasingly pair with AI-assisted tooling."
        )

    return {
        "current_level": round(current, 1),
        "projected_end": points[-1]["p50"] if points else round(current, 1),
        "points": points,
        "outlook": outlook,
    }


def _extract_role_skills(role: Dict[str, Any]) -> List[str]:
    raw = _parse_json_list(role.get("required_skills"))
    out = []
    for item in raw:
        if isinstance(item, dict):
            name = item.get("name") or item.get("skill") or ""
        else:
            name = str(item or "")
        if name.strip():
            out.append(name.strip())
    return out


def _extract_candidate_skills(cand: Dict[str, Any]) -> List[str]:
    primary = _parse_json_list(cand.get("primary_skills"))
    secondary = _parse_json_list(cand.get("secondary_skills"))
    combined = []
    for s in primary + secondary:
        if isinstance(s, dict):
            name = s.get("name") or s.get("skill") or ""
        else:
            name = str(s or "")
        if name.strip():
            combined.append(name.strip())
    return combined


def _extract_employee_skills(emp: Dict[str, Any]) -> List[str]:
    out = []
    for col in ("primary_skillset", "secondary_skillset"):
        raw = emp.get(col) or ""
        if isinstance(raw, list):
            parts = raw
        else:
            parts = [p.strip() for p in str(raw).split(",") if p.strip()]
        out.extend(parts)
    return out


class SkillForecastService:
    def __init__(self, tenant_id: str = "public"):
        self.tenant_id = tenant_id or "public"
        self.repo = ForecastRepository(tenant_id=self.tenant_id)
        self.job_repo = JobRoleRepository(tenant_id=self.tenant_id)

    def _build_alias_resolver(self, baselines: List[Dict[str, Any]]) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]]]:
        """Build alias -> canonical normalized name map and metadata lookup."""
        alias_map: Dict[str, str] = {}
        meta_map: Dict[str, Dict[str, Any]] = {}

        for b in baselines:
            norm = _canonicalize_skill(b["skill_normalized"])
            meta_map[norm] = {
                "skill_normalized": norm,
                "skill_display": b["skill_display"],
                "category": b.get("category") or "General",
                "domain": b.get("domain") or "General",
            }
            alias_map[norm] = norm
            alias_map[_canonicalize_skill(b["skill_display"])] = norm
            for a in _parse_json_list(b.get("aliases")):
                alias_map[_canonicalize_skill(a)] = norm

        return alias_map, meta_map

    def _canonical(self, raw_skill: str, alias_map: Dict[str, str]) -> str:
        c = _canonicalize_skill(raw_skill)
        return alias_map.get(c, c)

    def _collect_tenant_signals(
        self,
        alias_map: Dict[str, str],
        meta_map: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Aggregate internal job_roles, candidates, applications, and optional employee skill_matrix."""
        roles = self.repo.fetch_tenant_job_roles()
        candidates = self.repo.fetch_tenant_candidates()
        applications = self.repo.fetch_tenant_applications()
        emp_skills = self.repo.fetch_optional_employee_skill_matrix()
        modules_enabled = self.repo.get_tenant_modules_enabled()

        months = _month_sequence(12)
        month_set = set(months)
        fallback_month = months[-1]

        # Monthly counters
        jd_monthly: Dict[str, Counter] = defaultdict(Counter)
        jd_totals: Counter = Counter()
        cand_monthly: Dict[str, Counter] = defaultdict(Counter)
        active_jd_counts: Counter = Counter()
        total_cand_supply: Counter = Counter()
        skill_to_cand_ids: Dict[str, set] = defaultdict(set)
        hired_counts: Counter = Counter()
        internal_emp_supply: Counter = Counter()
        co_occurrence: Counter = Counter()
        display_names: Dict[str, str] = {}
        recent_unmapped: Counter = Counter()

        hired_cand_ids = {
            c["id"] for c in candidates if (c.get("status") or "").lower() == "hired"
        }
        for app in applications:
            if (app.get("status") or "").lower() == "hired":
                hired_cand_ids.add(app["candidate_id"])

        for role in roles:
            dt = role.get("created_at")
            m_key = dt.strftime("%Y-%m") if isinstance(dt, datetime) else fallback_month
            if m_key not in month_set:
                m_key = months[0] if m_key < months[0] else fallback_month

            raw_skills = _extract_role_skills(role)
            seen_in_role = set()
            for raw in raw_skills:
                norm = self._canonical(raw, alias_map)
                if not norm:
                    continue
                display_names.setdefault(norm, raw)
                seen_in_role.add(norm)
                if norm not in meta_map:
                    recent_unmapped[norm] += 1

            if seen_in_role:
                jd_totals[m_key] += 1
                for s in seen_in_role:
                    jd_monthly[m_key][s] += 1
                    active_jd_counts[s] += 1

            s_list = sorted(seen_in_role)
            for i in range(len(s_list)):
                for j in range(i + 1, len(s_list)):
                    co_occurrence[(s_list[i], s_list[j])] += 1

        for cand in candidates:
            dt = cand.get("created_at")
            m_key = dt.strftime("%Y-%m") if isinstance(dt, datetime) else fallback_month
            if m_key not in month_set:
                m_key = months[0] if m_key < months[0] else fallback_month

            raw_skills = _extract_candidate_skills(cand)
            seen_in_cand = set()
            for raw in raw_skills:
                norm = self._canonical(raw, alias_map)
                if not norm:
                    continue
                display_names.setdefault(norm, raw)
                seen_in_cand.add(norm)
                if norm not in meta_map and m_key >= months[-3]:
                    recent_unmapped[norm] += 1

            for s in seen_in_cand:
                cand_monthly[m_key][s] += 1
                total_cand_supply[s] += 1
                skill_to_cand_ids[s].add(cand["id"])
                if cand["id"] in hired_cand_ids:
                    hired_counts[s] += 1

            s_list = sorted(seen_in_cand)[:15]
            for i in range(len(s_list)):
                for j in range(i + 1, len(s_list)):
                    co_occurrence[(s_list[i], s_list[j])] += 1

        for emp in emp_skills:
            seen_emp = set()
            for raw in _extract_employee_skills(emp):
                norm = self._canonical(raw, alias_map)
                if norm:
                    display_names.setdefault(norm, raw)
                    seen_emp.add(norm)
            for s in seen_emp:
                internal_emp_supply[s] += 1

        return {
            "months": months,
            "role_count": len(roles),
            "candidate_count": len(candidates),
            "employee_skill_count": len(emp_skills),
            "modules_enabled": modules_enabled,
            "jd_monthly": jd_monthly,
            "jd_totals": jd_totals,
            "cand_monthly": cand_monthly,
            "active_jd_counts": active_jd_counts,
            "total_cand_supply": total_cand_supply,
            "skill_to_cand_ids": skill_to_cand_ids,
            "hired_counts": hired_counts,
            "internal_emp_supply": internal_emp_supply,
            "co_occurrence": co_occurrence,
            "display_names": display_names,
            "recent_unmapped": recent_unmapped,
        }

    def recompute_forecasts(self, horizons: Tuple[int, ...] = (3, 6, 12, 36, 60, 120)) -> Dict[str, Any]:
        """Compute and persist tenant skill time-series, skill graph edges, and forecasts."""
        self.repo.ensure_public_baselines_seeded()
        baselines = self.repo.get_public_baselines()
        alias_map, meta_map = self._build_alias_resolver(baselines)
        baseline_by_norm = {_canonicalize_skill(b["skill_normalized"]): b for b in baselines}

        signals = self._collect_tenant_signals(alias_map, meta_map)
        months = signals["months"]
        role_count = signals["role_count"]
        candidate_count = signals["candidate_count"]

        # Cold-start blend weight alpha: 0.0 for zero internal JDs -> up to 0.70 at 25+ JDs
        alpha = min(0.70, role_count / 25.0) if role_count > 0 else 0.0

        # Candidate skill universe = all baseline skills + top workspace role/resume skills
        internal_top = [
            s for s, cnt in signals["active_jd_counts"].most_common(60)
            if s not in baseline_by_norm
        ] + [
            s for s, cnt in signals["total_cand_supply"].most_common(60)
            if s not in baseline_by_norm
        ]
        universe = list(baseline_by_norm.keys()) + list(dict.fromkeys(internal_top))

        # 1) Build & persist time-series rows
        ts_rows = []
        internal_series_by_skill: Dict[str, List[float]] = {}
        for norm in universe:
            b = baseline_by_norm.get(norm)
            display = b["skill_display"] if b else signals["display_names"].get(norm, norm.title())
            category = b["category"] if b else "Workspace Extracted"
            series_vals = []
            for m in months:
                jd_cnt = signals["jd_monthly"][m][norm]
                tot = max(signals["jd_totals"][m], 1)
                share = round(jd_cnt / tot, 4) if signals["jd_totals"][m] > 0 else 0.0
                cand_cnt = signals["cand_monthly"][m][norm]
                series_vals.append(min(100.0, share * 100.0))
                if jd_cnt > 0 or cand_cnt > 0:
                    ts_rows.append({
                        "month_year": m,
                        "skill_normalized": norm,
                        "skill_display": display,
                        "category": category,
                        "jd_demand_count": jd_cnt,
                        "jd_demand_share": share,
                        "candidate_supply_count": cand_cnt,
                        "hired_count": signals["hired_counts"][norm] if m == months[-1] else 0,
                    })
            internal_series_by_skill[norm] = series_vals

        self.repo.replace_timeseries(ts_rows)

        # 2) Sync tenant skill_taxonomy & skill_graph_edges
        tax_meta = []
        edges = []
        for norm in universe:
            b = baseline_by_norm.get(norm)
            tax_meta.append({
                "name": b["skill_display"] if b else signals["display_names"].get(norm, norm.title()),
                "normalized_name": norm,
                "category": b["category"] if b else "Workspace Extracted",
                "domain": b["domain"] if b else "General",
                "aliases": _parse_json_list(b.get("aliases")) if b else [],
                "source": "market_baseline" if b else "internal",
                "is_emerging": bool(b and b.get("trend_status") == "emerging"),
            })
            if b:
                for tgt in _parse_json_list(b.get("evolving_to")):
                    tgt_norm = self._canonical(tgt, alias_map)
                    edges.append({
                        "from_norm": norm,
                        "to_norm": tgt_norm,
                        "relation": "evolving_to",
                        "weight": 0.85,
                        "evidence_count": 1,
                    })
                for adj in _parse_json_list(b.get("adjacent_skills")):
                    adj_norm = self._canonical(adj, alias_map)
                    edges.append({
                        "from_norm": norm,
                        "to_norm": adj_norm,
                        "relation": "adjacent_to",
                        "weight": 0.75,
                        "evidence_count": 1,
                    })

        for (s1, s2), cnt in signals["co_occurrence"].most_common(120):
            if cnt >= 2:
                edges.append({
                    "from_norm": s1,
                    "to_norm": s2,
                    "relation": "co_occurs",
                    "weight": min(0.95, 0.35 + cnt * 0.1),
                    "evidence_count": cnt,
                })

        self.repo.sync_tenant_skill_taxonomy_and_edges(tax_meta, edges)

        # 3) Prepare historical panel & train Global ML Ensemble Forecaster
        panel_data: Dict[str, Dict[str, Any]] = {}
        for norm in universe:
            b = baseline_by_norm.get(norm)
            domain = b["domain"] if b else "Workspace Pipeline"
            supply = signals["total_cand_supply"][norm]
            jd_demand = signals["active_jd_counts"][norm]
            internal_hist = internal_series_by_skill.get(norm, [0.0] * 12)

            if b:
                market_hist = [
                    _to_float(x) for x in (_parse_json_list(b.get("monthly_series")) or [])
                ]
                if not market_hist:
                    market_hist = [50.0] * 12
                role_boost = min(14.0, (jd_demand / max(role_count, 1)) * 45.0) if jd_demand > 0 else 0.0
                blended_hist = [
                    round(min(99.0, mh + role_boost * (0.5 + 0.5 * (idx / 11.0))), 1)
                    for idx, mh in enumerate(market_hist)
                ]
            else:
                jd_intensity = min(82.0, (jd_demand / max(role_count, 1)) * 180.0) if jd_demand > 0 else 0.0
                pool_intensity = min(65.0, 22.0 + (supply / max(candidate_count, 1)) * 140.0) if supply > 0 else 20.0
                base_idx = round(max(25.0, min(92.0, jd_intensity * 0.65 + pool_intensity * 0.35)), 1)
                recent_share = sum(internal_hist[-3:]) / 3.0
                prior_share = sum(internal_hist[:6]) / 6.0
                tilt = max(-8.0, min(14.0, (recent_share - prior_share) * 0.4))
                market_hist = [round(max(15.0, min(95.0, base_idx - tilt * (1.0 - i / 11.0))), 1) for i in range(12)]
                blended_hist = list(market_hist)

            recent_3 = sum(internal_hist[-3:]) / 3.0
            prior_3 = sum(internal_hist[-6:-3]) / 3.0
            internal_vel = round(recent_3 - prior_3, 2)
            prelim_delta = round(((blended_hist[-1] - blended_hist[0]) / max(blended_hist[0], 1.0)) * 100.0, 1)
            trend_status = b["trend_status"] if b else (
                "rising" if (internal_vel > 2 or prelim_delta >= 5.0) else ("declining" if (internal_vel < -2 or prelim_delta <= -5.0) else "stable")
            )
            market_vel = _to_float(b.get("velocity_6m")) if b else round(prelim_delta, 1)
            if is_mature_core_skill(norm) and trend_status == "emerging":
                trend_status = "rising" if market_vel >= 8.0 else ("declining" if market_vel <= -8.0 else "stable")

            panel_data[norm] = {
                "domain": domain,
                "series": blended_hist,
                "market_hist": market_hist,
                "internal_hist": internal_hist,
                "trend_status": trend_status,
                "internal_vel": internal_vel,
                "market_vel": market_vel,
            }

        ml_forecaster = EnsembleSkillForecaster()
        ml_meta = ml_forecaster.fit_panel(panel_data)

        # 4) Compute & persist ML forecasts for each horizon
        saved_by_horizon: Dict[int, List[Dict[str, Any]]] = {}
        for horizon in horizons:
            future_labels = _future_months(horizon) if horizon <= 12 else []
            forecast_rows = []
            for norm in universe:
                b = baseline_by_norm.get(norm)
                pdata = panel_data[norm]
                display = b["skill_display"] if b else signals["display_names"].get(norm, norm.title())
                category = b["category"] if b else "Workspace Skill"
                domain = pdata["domain"]

                supply = signals["total_cand_supply"][norm]
                emp_supply = signals["internal_emp_supply"][norm]
                jd_demand = signals["active_jd_counts"][norm]
                blended_hist = pdata["series"]
                market_hist = pdata["market_hist"]
                internal_hist = pdata["internal_hist"]
                trend_status = pdata["trend_status"]
                internal_vel = pdata["internal_vel"]
                market_vel = pdata["market_vel"]
                accel = _to_float(b.get("acceleration") if b else 0.0)

                evolving_to = _parse_json_list(b.get("evolving_to")) if b else []
                evolving_from = _parse_json_list(b.get("evolving_from")) if b else []

                fc = ml_forecaster.forecast(
                    series=blended_hist,
                    horizon_months=horizon,
                    domain=domain,
                    trend_status=trend_status,
                    velocity_6m=market_vel,
                    evolving_to=evolving_to,
                    evolving_from=evolving_from,
                )
                current_idx = fc["current_level"]
                projected_idx = fc["projected_end"]
                long_outlook = fc.get("outlook") or ""

                if horizon <= 12:
                    series_payload = [
                        {
                            "month": m,
                            "actual": round(blended_hist[idx], 1),
                            "market": round(market_hist[idx], 1),
                            "internal": round(internal_hist[idx], 1),
                            "type": "historical",
                            "driver": "Observed Market",
                            "reason": "Observed historical demand & live market signal.",
                        }
                        for idx, m in enumerate(months)
                    ]
                    for pt in fc["points"]:
                        m_lbl = future_labels[pt["step"] - 1]
                        series_payload.append({
                            "month": m_lbl,
                            "p10": pt["p10"],
                            "p50": pt["p50"],
                            "p90": pt["p90"],
                            "delta": pt.get("delta", 0.0),
                            "driver": pt.get("driver", ""),
                            "reason": pt.get("reason", ""),
                            "type": "forecast",
                        })
                else:
                    now_yr = datetime.now(timezone.utc).year
                    hist_delta = round(blended_hist[-1] - blended_hist[0], 1)
                    hist_reason = (
                        f"Observed 12-month growth (+{hist_delta}) across job postings & developer feeds."
                        if hist_delta >= 1.5
                        else f"Observed 12-month contraction ({hist_delta}) as newer stacks gained share."
                        if hist_delta <= -1.5
                        else "Stable observed baseline demand over the past year."
                    )
                    series_payload = [
                        {
                            "month": f"{now_yr - 1}",
                            "actual": round(blended_hist[0], 1),
                            "type": "historical",
                            "driver": "Prior Year",
                            "reason": "Prior year baseline demand level.",
                        },
                        {
                            "month": f"{now_yr}",
                            "actual": round(blended_hist[-1], 1),
                            "delta": hist_delta,
                            "type": "historical",
                            "driver": "Current Year",
                            "reason": hist_reason,
                        },
                    ]
                    for pt in fc["points"]:
                        series_payload.append({
                            "month": pt["label"],
                            "p10": pt["p10"],
                            "p50": pt["p50"],
                            "p90": pt["p90"],
                            "delta": pt.get("delta", 0.0),
                            "driver": pt.get("driver", ""),
                            "reason": pt.get("reason", ""),
                            "type": "forecast",
                        })

                delta_pct = round(
                    ((projected_idx - current_idx) / max(current_idx, 1.0)) * 100.0, 1
                )

                # Unique candidates with adjacent/prerequisite skills
                adj_cand_ids = set()
                if b:
                    direct_ids = signals["skill_to_cand_ids"].get(norm, set())
                    for k in _parse_json_list(b.get("adjacent_skills")) + _parse_json_list(b.get("evolving_from")):
                        ak = self._canonical(k, alias_map)
                        adj_cand_ids.update(signals["skill_to_cand_ids"].get(ak, set()))
                    adj_cand_ids -= direct_ids
                adj_supply = len(adj_cand_ids)

                pool_pct = (supply / max(candidate_count, 25)) * 100.0
                direct_relief = min(0.70, (pool_pct / 10.0) * 0.70)
                adj_relief = min(0.15, (adj_supply / max(candidate_count, 25)) * 0.45)
                scarcity_risk = round(
                    max(8.0, min(96.0, projected_idx * (1.0 - direct_relief - adj_relief))),
                    1,
                )

                if trend_status == "declining" and (supply + emp_supply) > 0:
                    action = "redeploy"
                elif emp_supply >= 2 or (adj_supply >= max(5, supply * 2) and trend_status in ("emerging", "rising")):
                    action = "build"
                elif scarcity_risk >= 72 and horizon <= 6 and trend_status == "emerging":
                    action = "borrow"
                else:
                    action = "buy"

                confidence = fc.get("accuracy", 82.0)

                base_rationale = (b.get("rationale") if b else "") or (
                    "Tracked from live market feeds & workspace pool."
                )
                role_txt = f"{jd_demand} of {role_count} job roles" if role_count > 0 else "0 job roles"
                explanation = (
                    f"{base_rationale} "
                    f"{long_outlook + ' ' if long_outlook else ''}"
                    f"Workspace: {role_txt}, {supply} matching candidates."
                ).strip()

                forecast_rows.append({
                    "skill_normalized": norm,
                    "skill_display": display,
                    "category": category,
                    "domain": domain,
                    "current_supply": supply,
                    "internal_workforce_supply": emp_supply,
                    "active_jd_demand": jd_demand,
                    "current_demand_index": current_idx,
                    "projected_demand_index": projected_idx,
                    "demand_delta_pct": delta_pct,
                    "market_velocity": market_vel,
                    "internal_velocity": internal_vel,
                    "acceleration": accel,
                    "scarcity_risk": scarcity_risk,
                    "trend_status": trend_status,
                    "confidence_score": confidence,
                    "recommended_action": action,
                    "adjacent_supply_count": adj_supply,
                    "forecast_series": series_payload,
                    "explanation": explanation,
                })

            self.repo.replace_forecasts(horizon, forecast_rows)
            saved_by_horizon[horizon] = forecast_rows

        return {
            "horizons_computed": list(horizons),
            "skills_evaluated": len(universe),
            "role_count": role_count,
            "candidate_count": candidate_count,
            "blend_alpha": round(alpha, 2),
            "ml_models": ml_meta.get("models_active", []),
        }

    # ------------------------------------------------------------------
    # Public Read APIs
    # ------------------------------------------------------------------

    def get_overview(
        self,
        horizon_months: int = 6,
        domain: str = "all",
        trend: str = "all",
        region: str = "global",
    ) -> Dict[str, Any]:
        """Return ML skill trend trajectories, regional diffusion adjustments, and live feed metadata."""
        horizon = horizon_months if horizon_months in (3, 6, 12, 36, 60, 120) else 6
        reg_key = region.lower() if region and region.lower() in REGION_PROFILES else "global"
        reg_prof = REGION_PROFILES[reg_key]

        rows = self.repo.get_cached_forecasts(horizon_months=horizon)
        sample_series = _parse_json_list(rows[0].get("forecast_series")) if rows else []
        missing_reasons = bool(sample_series) and "reason" not in (sample_series[-1] or {})
        if not rows or missing_reasons or max((_to_float(r.get("projected_demand_index")) for r in rows), default=0.0) < 60.0:
            self.recompute_forecasts(horizons=(3, 6, 12, 36, 60, 120))
            rows = self.repo.get_cached_forecasts(horizon_months=horizon)

        baselines = self.repo.get_public_baselines()
        baseline_source_map = {_canonicalize_skill(b["skill_normalized"]): b.get("source", "baseline") for b in baselines}
        alias_map, meta_map = self._build_alias_resolver(baselines)
        signals = self._collect_tenant_signals(alias_map, meta_map)

        # Normalize Decimal & JSONB fields and apply regional lead-lag diffusion multiplier
        formatted = []
        domains = set()
        seen_canons = set()
        seen_displays: Dict[str, int] = {}
        for r in rows:
            canon = _canonicalize_skill(r["skill_normalized"])
            if canon in seen_canons:
                continue
            seen_canons.add(canon)

            disp_key = (r.get("skill_display") or canon).strip().lower()
            if disp_key in seen_displays:
                # Duplicate display name (e.g. "ai agents" vs "agentic workflows"):
                # keep whichever has a higher projected_demand_index
                prev_idx = seen_displays[disp_key]
                if _to_float(r.get("projected_demand_index")) <= _to_float(formatted[prev_idx].get("projected_demand_index")):
                    continue
                # Replace the earlier weaker duplicate in-place
                replace_pos = prev_idx
            else:
                replace_pos = None

            d_name = r.get("domain") or "General"
            domains.add(d_name)
            if domain != "all" and d_name.lower() != domain.lower():
                continue
            t_status = (r.get("trend_status") or "stable").lower()
            if is_mature_core_skill(canon) and t_status == "emerging":
                t_status = "stable"
            if trend != "all" and t_status != trend.lower():
                continue

            norm = canon
            src_tag = baseline_source_map.get(norm, "workspace")

            # Compute regional multiplier (US R&D lead, EU/UK compliance lift, India GCC scale)
            mult = 1.0
            if reg_key != "global":
                if t_status == "emerging":
                    mult *= reg_prof["emerging_mult"]
                if norm in _COMPLIANCE_SKILLS:
                    mult *= reg_prof["compliance_mult"]
                if norm in _ENTERPRISE_SKILLS:
                    mult *= reg_prof["enterprise_mult"]

            raw_series = _parse_json_list(r.get("forecast_series"))
            if mult != 1.0 and raw_series:
                adj_series = []
                for idx, pt in enumerate(raw_series):
                    copy_pt = dict(pt)
                    if copy_pt.get("type") == "forecast":
                        # Ramp regional diffusion progressively over forecast points
                        step_factor = 1.0 + (mult - 1.0) * min(1.0, (idx + 1) / max(len(raw_series), 1))
                        for k in ("p10", "p50", "p90"):
                            if copy_pt.get(k) is not None:
                                copy_pt[k] = round(min(99.0, max(2.0, float(copy_pt[k]) * step_factor)), 1)
                    adj_series.append(copy_pt)
            else:
                adj_series = raw_series

            curr_idx = _to_float(r.get("current_demand_index"))
            proj_idx = round(min(99.0, max(2.0, _to_float(r.get("projected_demand_index")) * mult)), 1) if mult != 1.0 else _to_float(r.get("projected_demand_index"))
            delta_pct = round(((proj_idx - curr_idx) / max(curr_idx, 1.0)) * 100.0, 1)

            entry = {
                "skill_normalized": norm,
                "skill_display": r["skill_display"],
                "category": r.get("category") or "General",
                "domain": d_name,
                "data_source": src_tag,
                "horizon_months": int(r.get("horizon_months") or horizon),
                "current_supply": int(r.get("current_supply") or 0),
                "internal_workforce_supply": int(r.get("internal_workforce_supply") or 0),
                "active_jd_demand": int(r.get("active_jd_demand") or 0),
                "current_demand_index": curr_idx,
                "projected_demand_index": proj_idx,
                "demand_delta_pct": delta_pct,
                "market_velocity": _to_float(r.get("market_velocity")),
                "internal_velocity": _to_float(r.get("internal_velocity")),
                "acceleration": _to_float(r.get("acceleration")),
                "scarcity_risk": _to_float(r.get("scarcity_risk")),
                "trend_status": t_status,
                "confidence_score": _to_float(r.get("confidence_score")),
                "recommended_action": r.get("recommended_action") or "buy",
                "adjacent_supply_count": int(r.get("adjacent_supply_count") or 0),
                "forecast_series": adj_series,
                "explanation": r.get("explanation") or "",
            }
            if replace_pos is not None:
                formatted[replace_pos] = entry
                seen_displays[disp_key] = replace_pos
            else:
                seen_displays[disp_key] = len(formatted)
                formatted.append(entry)

        # Build Skill Flow transitions from baseline + workspace counts
        by_norm = {item["skill_normalized"]: item for item in formatted}
        all_by_norm = {
            r["skill_normalized"]: r for r in rows
        }
        transitions = []
        for b in baselines:
            from_norm = _canonicalize_skill(b["skill_normalized"])
            for to_raw in _parse_json_list(b.get("evolving_to")):
                to_norm = self._canonical(to_raw, alias_map)
                src = all_by_norm.get(from_norm)
                dst = all_by_norm.get(to_norm)
                if not src or not dst:
                    continue
                if domain != "all" and (src.get("domain") or "").lower() != domain.lower():
                    continue
                transitions.append({
                    "from_skill": src["skill_normalized"],
                    "from_display": src["skill_display"],
                    "from_trend": src.get("trend_status", "stable"),
                    "from_supply": int(src.get("current_supply") or 0),
                    "to_skill": dst["skill_normalized"],
                    "to_display": dst["skill_display"],
                    "to_trend": dst.get("trend_status", "emerging"),
                    "to_supply": int(dst.get("current_supply") or 0),
                    "to_velocity": _to_float(dst.get("market_velocity")),
                    "to_scarcity": _to_float(dst.get("scarcity_risk")),
                    "domain": src.get("domain") or "General",
                    "transition_rationale": dst.get("explanation") or b.get("rationale") or "",
                })

        transitions.sort(key=lambda t: t["to_velocity"], reverse=True)

        # Unmapped emerging signals detected in workspace resumes/JDs
        unmapped_signals = [
            {
                "skill_normalized": k,
                "skill_display": signals["display_names"].get(k, k.title()),
                "mentions": cnt,
            }
            for k, cnt in signals["recent_unmapped"].most_common(12)
            if cnt >= 1
        ]

        emerging_count = sum(1 for x in formatted if x["trend_status"] == "emerging")
        high_scarcity_count = sum(1 for x in formatted if x["scarcity_risk"] >= 65)
        avg_confidence = round(
            sum(x["confidence_score"] for x in formatted) / max(len(formatted), 1), 1
        )
        avg_scarcity = round(
            sum(x["scarcity_risk"] for x in formatted) / max(len(formatted), 1), 1
        )

        modules_enabled = signals["modules_enabled"]
        role_count = signals["role_count"]
        blend_alpha = round(min(0.70, role_count / 25.0), 2) if role_count > 0 else 0.0

        from backend.modules.source.services.market_pulse_service import MarketPulseService
        from backend.modules.source.services.ml_skill_forecaster import _HAS_SKLEARN, _HAS_STATSMODELS, _HAS_SCIPY
        pulse_status = MarketPulseService(tenant_id=self.tenant_id, repo=self.repo).get_pulse_status()

        active_models = [
            name for name, ok in [
                ("HistGradientBoosting", _HAS_SKLEARN),
                ("HoltStateSpace", _HAS_STATSMODELS),
                ("RidgeTrend", _HAS_SKLEARN),
                ("SciPySCurve", _HAS_SCIPY),
            ] if ok
        ]

        return {
            "horizon_months": horizon,
            "region": reg_key,
            "region_profile": reg_prof,
            "ml_models_active": active_models,
            "kpis": {
                "emerging_skills_count": emerging_count,
                "critical_scarcity_count": high_scarcity_count,
                "avg_scarcity_risk": avg_scarcity,
                "avg_confidence": avg_confidence,
                "workspace_roles_analyzed": role_count,
                "workspace_candidates_analyzed": signals["candidate_count"],
                "blend_alpha": blend_alpha,
            },
            "module_enrichment": {
                "source": True,
                "deploy": "deploy" in modules_enabled,
                "verify": "verify" in modules_enabled,
                "forge": "forge" in modules_enabled,
                "employee_profiles_linked": signals["employee_skill_count"],
            },
            "market_pulse": pulse_status,
            "domains": sorted(domains),
            "skills": formatted,
            "transitions": transitions[:20],
            "unmapped_signals": unmapped_signals,
            "computed_at": rows[0]["computed_at"].isoformat() if rows and rows[0].get("computed_at") else None,
        }

    def get_skill_detail(self, skill_normalized: str, horizon_months: int = 6) -> Dict[str, Any]:
        """Return detailed forecast, historical series, transitions, and adjacent candidates for a skill."""
        horizon = horizon_months if horizon_months in (3, 6, 12, 36, 60, 120) else 6
        overview = self.get_overview(horizon_months=horizon)
        target_norm = _canonicalize_skill(skill_normalized)
        skill_row = next(
            (s for s in overview["skills"] if s["skill_normalized"] == target_norm),
            None,
        )
        if not skill_row:
            return {"found": False, "skill_normalized": target_norm}

        baselines = get_baseline_map()
        b = baselines.get(target_norm, {})
        adj_list = [_canonicalize_skill(x) for x in (b.get("adjacent_skills") or [])]
        evolving_from = [_canonicalize_skill(x) for x in (b.get("evolving_from") or [])]
        evolving_to = [_canonicalize_skill(x) for x in (b.get("evolving_to") or [])]
        prereqs = list(dict.fromkeys(adj_list + evolving_from))

        adjacent_candidates = self.find_adjacent_candidates(target_norm, prereqs, limit=15)
        ts_history = self.repo.get_skill_timeseries(target_norm)

        modules_enabled = self.repo.get_tenant_modules_enabled()
        deploy_on = "deploy" in modules_enabled
        verify_on = "verify" in modules_enabled
        forge_on = "forge" in modules_enabled

        adjacent_employees = self.find_adjacent_employees(target_norm, prereqs, limit=15) if deploy_on else []
        verify_coverage = self.get_verify_skill_coverage(target_norm) if verify_on else None
        forge_courses = self.get_matching_forge_courses(target_norm, prereqs) if forge_on else []

        return {
            "found": True,
            "skill": skill_row,
            "adjacent_skills": prereqs,
            "evolving_from": evolving_from,
            "evolving_to": evolving_to,
            "workspace_timeseries": ts_history,
            "adjacent_candidates": adjacent_candidates,
            "module_bridges": {
                "deploy_enabled": deploy_on,
                "verify_enabled": verify_on,
                "forge_enabled": forge_on,
            },
            "adjacent_employees": adjacent_employees,
            "verify_coverage": verify_coverage,
            "forge_courses": forge_courses,
        }

    def find_adjacent_employees(
        self,
        target_skill_norm: str,
        prereq_skills: Optional[List[str]] = None,
        limit: int = 15,
    ) -> List[Dict[str, Any]]:
        """
        Identify active internal employees (from Employee Central skill_matrix)
        who hold adjacent/transferable skills for internal Build or Redeploy tracks.
        """
        if "deploy" not in self.repo.get_tenant_modules_enabled():
            return []

        baselines = self.repo.get_public_baselines()
        alias_map, _ = self._build_alias_resolver(baselines)
        target = self._canonical(target_skill_norm, alias_map)

        if prereq_skills is None:
            b = get_baseline_map().get(target, {})
            prereq_skills = (b.get("adjacent_skills") or []) + (b.get("evolving_from") or [])

        prereq_norms = {self._canonical(p, alias_map) for p in prereq_skills if p}
        if not prereq_norms:
            return []

        emp_rows = self.repo.fetch_optional_employee_skill_matrix()
        matches = []
        for emp in emp_rows:
            raw_skills = _extract_employee_skills(emp)
            emp_norms = {self._canonical(s, alias_map) for s in raw_skills if s}
            has_direct = target in emp_norms
            overlap = sorted(emp_norms & prereq_norms)
            if not overlap and not has_direct:
                continue
            readiness = 100 if has_direct else int(round((len(overlap) / len(prereq_norms)) * 100.0, 0))
            matches.append({
                "employee_code": emp.get("employee_code"),
                "user_id": emp.get("user_id"),
                "full_name": emp.get("employee_name") or emp.get("candidate_name") or emp.get("employee_code"),
                "team": emp.get("team") or "General",
                "designation": emp.get("designation") or "—",
                "experience_years": _to_float(emp.get("experience_years")),
                "has_direct_skill": has_direct,
                "matched_adjacent_skills": overlap,
                "adjacency_readiness_pct": readiness,
            })

        matches.sort(key=lambda m: (not m["has_direct_skill"], m["adjacency_readiness_pct"], m["experience_years"]), reverse=True)
        return matches[:limit]

    def get_verify_skill_coverage(self, skill_normalized: str) -> Dict[str, Any]:
        """Compute verified assessment coverage & pass rate for a skill when Assessment Central is enabled."""
        if "verify" not in self.repo.get_tenant_modules_enabled():
            return {"enabled": False}

        data = self.repo.fetch_optional_verify_skill_signals()
        assessments = data.get("assessments") or []
        q_skills = data.get("question_skills") or []
        results = data.get("results") or []

        target = _canonicalize_skill(skill_normalized)
        matched_assessment_ids = set()
        for q in q_skills:
            q_norm = _canonicalize_skill(q.get("skill_normalized") or "")
            tags = [str(t).lower() for t in _parse_json_list(q.get("tags"))]
            if q_norm == target or any(target in t for t in tags):
                matched_assessment_ids.add(q["assessment_id"])

        for a in assessments:
            hay = f"{a.get('title', '')} {a.get('description', '')}".lower()
            if target in hay:
                matched_assessment_ids.add(a["id"])

        matched_assessments = [
            {"id": a["id"], "title": a["title"], "status": a.get("status", "draft"), "type": a.get("type", "mixed")}
            for a in assessments if a["id"] in matched_assessment_ids
        ]

        relevant_results = [r for r in results if r.get("assessment_id") in matched_assessment_ids]
        attempts = len(relevant_results)
        pass_rate = round(
            (sum(1 for r in relevant_results if r.get("pass_status")) / attempts) * 100.0, 1
        ) if attempts > 0 else None
        avg_score = round(
            sum(_to_float(r.get("score")) for r in relevant_results) / attempts, 1
        ) if attempts > 0 else None

        return {
            "enabled": True,
            "matching_assessments": matched_assessments[:6],
            "total_attempts": attempts,
            "verified_pass_rate": pass_rate,
            "avg_score": avg_score,
        }

    def get_matching_forge_courses(
        self,
        skill_normalized: str,
        prereq_skills: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Find Learning Central courses relevant to a forecasted skill."""
        if "forge" not in self.repo.get_tenant_modules_enabled():
            return []

        courses = self.repo.fetch_optional_forge_courses()
        terms = {_canonicalize_skill(skill_normalized)}
        for p in (prereq_skills or [])[:4]:
            terms.add(_canonicalize_skill(p))

        matched = []
        for c in courses:
            hay = f"{c.get('title', '')} {c.get('description', '')} {c.get('category', '')}".lower()
            direct_hit = _canonicalize_skill(skill_normalized) in hay
            adj_hit = any(t in hay for t in terms if len(t) >= 3)
            if direct_hit or adj_hit:
                matched.append({
                    "id": c["id"],
                    "title": c["title"],
                    "category": c.get("category") or "General",
                    "difficulty": c.get("difficulty") or "beginner",
                    "estimated_hours": _to_float(c.get("estimated_hours"), 4.0),
                    "status": c.get("status") or "published",
                    "match_type": "direct" if direct_hit else "adjacent",
                })
        matched.sort(key=lambda x: x["match_type"] == "direct", reverse=True)
        return matched[:8]

    def simulate_4b_scenario(
        self,
        skill_normalized: str,
        target_headcount: int = 8,
        horizon_months: int = 6,
        build_count: int = 0,
        redeploy_count: int = 0,
        buy_count: int = 0,
        borrow_count: int = 0,
    ) -> Dict[str, Any]:
        """
        Simulate a Build / Buy / Borrow / Redeploy workforce plan for a forecasted skill gap.
        Calculates time-to-readiness, relative cost efficiency vs 100% Buy, and feasibility alerts.
        """
        detail = self.get_skill_detail(skill_normalized, horizon_months=horizon_months)
        if not detail.get("found"):
            raise ValueError(f"Skill '{skill_normalized}' not found in forecast index.")

        skill = detail["skill"]
        bridges = detail["module_bridges"]
        adj_employees = detail["adjacent_employees"]
        adj_candidates = detail["adjacent_candidates"]
        forge_courses = detail["forge_courses"]

        total_allocated = max(build_count + redeploy_count + buy_count + borrow_count, 1)
        scarcity = _to_float(skill.get("scarcity_risk"), 50.0)

        # Realistic lead times in weeks per strategy
        buy_weeks = 6.0 + (scarcity / 15.0)       # 6–12.5 weeks depending on market scarcity
        build_weeks = 5.0 if forge_courses else 8.0
        redeploy_weeks = 3.5
        borrow_weeks = 2.0

        weighted_weeks = round(
            (
                build_count * build_weeks
                + redeploy_count * redeploy_weeks
                + buy_count * buy_weeks
                + borrow_count * borrow_weeks
            )
            / total_allocated,
            1,
        )

        # Cost index normalized to 100% Buy = 100 per FTE
        # Build (~35), Redeploy (~25), Buy (~100), Borrow (~130)
        baseline_cost = total_allocated * 100.0
        plan_cost = (
            build_count * 35.0
            + redeploy_count * 25.0
            + buy_count * 100.0
            + borrow_count * 130.0
        )
        cost_savings_pct = round(((baseline_cost - plan_cost) / max(baseline_cost, 1.0)) * 100.0, 1)
        internal_mobility_pct = round(((build_count + redeploy_count) / total_allocated) * 100.0, 1)

        warnings = []
        if build_count > 0 and not bridges["forge_enabled"]:
            warnings.append("Learning Central (Forge) is not enabled in this workspace; Build enrollments are tracked externally.")
        if (build_count + redeploy_count) > 0 and not bridges["deploy_enabled"]:
            warnings.append("Employee Central (Deploy) is not enabled; internal employee counts cannot be verified automatically.")
        elif (build_count + redeploy_count) > len(adj_employees):
            warnings.append(
                f"Only {len(adj_employees)} adjacent active employees found in Employee Central for {skill['skill_display']}."
            )
        if total_allocated != target_headcount:
            warnings.append(f"Allocated {total_allocated} FTE across 4B tracks vs target gap of {target_headcount} FTE.")

        return {
            "skill": skill,
            "horizon_months": horizon_months,
            "target_headcount": target_headcount,
            "allocation": {
                "build": build_count,
                "redeploy": redeploy_count,
                "buy": buy_count,
                "borrow": borrow_count,
                "total": total_allocated,
            },
            "metrics": {
                "estimated_weeks_to_impact": weighted_weeks,
                "cost_savings_vs_pure_buy_pct": cost_savings_pct,
                "internal_mobility_pct": internal_mobility_pct,
                "baseline_buy_weeks": round(buy_weeks, 1),
            },
            "capacity": {
                "adjacent_employees_count": len(adj_employees),
                "adjacent_candidates_count": len(adj_candidates),
                "matching_forge_courses_count": len(forge_courses),
            },
            "module_bridges": bridges,
            "adjacent_employees": adj_employees,
            "forge_courses": forge_courses,
            "verify_coverage": detail["verify_coverage"],
            "warnings": warnings,
        }

    def enroll_adjacent_cohort(
        self,
        course_id: int,
        user_ids: List[int],
        assigned_by_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Bridge action: enroll internal employees in a Learning Central course."""
        modules = self.repo.get_tenant_modules_enabled()
        if "forge" not in modules:
            raise PermissionError("Learning Central (forge) is not enabled for this workspace.")
        return self.repo.enroll_employees_in_forge_course(
            course_id=course_id,
            user_ids=user_ids,
            assigned_by_id=assigned_by_id,
        )

    def create_skill_assessment_draft(
        self,
        skill_normalized: str,
        title: Optional[str] = None,
        created_by: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Bridge action: create a skill validation assessment draft in Assessment Central."""
        modules = self.repo.get_tenant_modules_enabled()
        if "verify" not in modules:
            raise PermissionError("Assessment Central (verify) is not enabled for this workspace.")
        norm = _canonicalize_skill(skill_normalized)
        final_title = (title or "").strip() or f"{norm.title()} Proficiency Validation"
        description = f"Auto-generated from Talent Central Skills Forecast to validate '{norm}' readiness."
        return self.repo.create_verify_assessment_draft(
            title=final_title,
            description=description,
            skill_normalized=norm,
            created_by=created_by,
        )

    def find_adjacent_candidates(
        self,
        target_skill_norm: str,
        prereq_skills: Optional[List[str]] = None,
        limit: int = 15,
    ) -> List[Dict[str, Any]]:
        """
        Identify candidates who lack `target_skill_norm` directly (or have partial match)
        but possess high overlap with its adjacent/prerequisite skills.
        """
        baselines = self.repo.get_public_baselines()
        alias_map, _ = self._build_alias_resolver(baselines)
        target = self._canonical(target_skill_norm, alias_map)

        if prereq_skills is None:
            b = get_baseline_map().get(target, {})
            prereq_skills = (b.get("adjacent_skills") or []) + (b.get("evolving_from") or [])

        prereq_norms = {self._canonical(p, alias_map) for p in prereq_skills if p}
        if not prereq_norms:
            return []

        candidates = self.repo.fetch_tenant_candidates()
        matches = []
        for cand in candidates:
            raw_skills = _extract_candidate_skills(cand)
            cand_norms = {self._canonical(s, alias_map) for s in raw_skills if s}
            has_direct = target in cand_norms
            overlap = sorted(cand_norms & prereq_norms)
            if not overlap:
                continue
            readiness = round((len(overlap) / len(prereq_norms)) * 100.0, 0)
            full_name = cand.get("full_name") or f"{cand.get('first_name') or ''} {cand.get('last_name') or ''}".strip() or "Candidate"
            matches.append({
                "candidate_id": cand["id"],
                "full_name": full_name,
                "current_designation": cand.get("current_designation") or "—",
                "total_experience_years": _to_float(cand.get("total_experience_years")),
                "status": cand.get("status") or "new",
                "has_direct_skill": has_direct,
                "matched_adjacent_skills": overlap,
                "adjacency_readiness_pct": int(readiness),
            })

        matches.sort(key=lambda m: (not m["has_direct_skill"], m["adjacency_readiness_pct"], m["total_experience_years"]), reverse=True)
        return matches[:limit]

    def simulate_role_future_readiness(
        self,
        job_role_id: Optional[int] = None,
        custom_title: Optional[str] = None,
        custom_skills: Optional[List[str]] = None,
        horizon_months: int = 12,
    ) -> Dict[str, Any]:
        """
        Evaluate a Job Role's skill mix against 6M/12M market & workspace forecasts.
        Flags declining skills, scores Future-Readiness (0-100), and suggests emerging additions.
        """
        horizon = horizon_months if horizon_months in (3, 6, 12, 36, 60, 120) else 12
        overview = self.get_overview(horizon_months=horizon)
        forecast_by_norm = {s["skill_normalized"]: s for s in overview["skills"]}
        baselines = self.repo.get_public_baselines()
        alias_map, _ = self._build_alias_resolver(baselines)
        baseline_map = get_baseline_map()

        role_title = custom_title or "Custom Role"
        raw_skills: List[str] = list(custom_skills or [])

        if job_role_id is not None:
            role = self.job_repo.get_job_role_by_id(job_role_id)
            if not role:
                raise ValueError(f"Job role {job_role_id} not found")
            role_title = role.get("title") or role_title
            raw_skills = _extract_role_skills(role)

        evaluated_skills = []
        recommended_additions: Dict[str, Dict[str, Any]] = {}
        role_domains = Counter()
        role_norms = set()

        for raw in raw_skills:
            norm = self._canonical(raw, alias_map)
            if not norm or norm in role_norms:
                continue
            role_norms.add(norm)
            f = forecast_by_norm.get(norm)
            if f:
                role_domains[f["domain"]] += 1
                evaluated_skills.append({
                    "skill_normalized": norm,
                    "skill_display": f["skill_display"],
                    "trend_status": f["trend_status"],
                    "demand_delta_pct": f["demand_delta_pct"],
                    "market_velocity": f["market_velocity"],
                    "scarcity_risk": f["scarcity_risk"],
                    "current_supply": f["current_supply"],
                    "recommended_action": f["recommended_action"],
                })
                b = baseline_map.get(norm, {})
                for next_sk in _parse_json_list(b.get("evolving_to")):
                    next_norm = self._canonical(next_sk, alias_map)
                    if next_norm not in role_norms and next_norm in forecast_by_norm:
                        nf = forecast_by_norm[next_norm]
                        recommended_additions[next_norm] = {
                            "skill_normalized": nf["skill_normalized"],
                            "skill_display": nf["skill_display"],
                            "trend_status": nf["trend_status"],
                            "market_velocity": nf["market_velocity"],
                            "scarcity_risk": nf["scarcity_risk"],
                            "reason": f"Natural evolution from '{f['skill_display']}'",
                        }
            else:
                evaluated_skills.append({
                    "skill_normalized": norm,
                    "skill_display": raw,
                    "trend_status": "stable",
                    "demand_delta_pct": 0.0,
                    "market_velocity": 0.0,
                    "scarcity_risk": 40.0,
                    "current_supply": 0,
                    "recommended_action": "buy",
                })

        # Add top rising/emerging skills in the role's primary domain
        primary_domain = role_domains.most_common(1)[0][0] if role_domains else None
        if primary_domain:
            for s in overview["skills"]:
                if (
                    s["domain"] == primary_domain
                    and s["skill_normalized"] not in role_norms
                    and s["trend_status"] in ("emerging", "rising")
                    and s["skill_normalized"] not in recommended_additions
                ):
                    recommended_additions[s["skill_normalized"]] = {
                        "skill_normalized": s["skill_normalized"],
                        "skill_display": s["skill_display"],
                        "trend_status": s["trend_status"],
                        "market_velocity": s["market_velocity"],
                        "scarcity_risk": s["scarcity_risk"],
                        "reason": f"High-velocity skill in {primary_domain} (+{s['market_velocity']}%)",
                    }

        # Score readiness (0-100)
        if not evaluated_skills:
            readiness_score = 50.0
        else:
            score_map = {"emerging": 95.0, "rising": 85.0, "stable": 68.0, "declining": 32.0}
            readiness_score = round(
                sum(score_map.get(s["trend_status"], 65.0) for s in evaluated_skills) / len(evaluated_skills),
                1,
            )

        aging_skills = [s for s in evaluated_skills if s["trend_status"] == "declining"]
        recs_sorted = sorted(
            recommended_additions.values(),
            key=lambda x: x["market_velocity"],
            reverse=True,
        )[:6]

        return {
            "job_role_id": job_role_id,
            "role_title": role_title,
            "horizon_months": horizon,
            "primary_domain": primary_domain or "General",
            "future_readiness_score": readiness_score,
            "evaluated_skills": evaluated_skills,
            "aging_skills": aging_skills,
            "recommended_additions": recs_sorted,
        }

    async def generate_executive_brief(self, horizon_months: int = 6, domain: str = "all") -> Dict[str, Any]:
        """
        Generate a concise, grounded recruiter advisory brief from computed forecast metrics.
        Falls back gracefully to a deterministic summary if LLM quota is unavailable.
        """
        overview = self.get_overview(horizon_months=horizon_months, domain=domain)
        skills = overview["skills"]
        top_emerging = sorted(
            [s for s in skills if s["trend_status"] in ("emerging", "rising")],
            key=lambda x: (x["market_velocity"], x["projected_demand_index"]),
            reverse=True,
        )[:6]
        top_scarcity = sorted(skills, key=lambda x: x["scarcity_risk"], reverse=True)[:5]
        top_declining = [s for s in skills if s["trend_status"] == "declining"][:4]

        facts_payload = {
            "horizon_months": overview["horizon_months"],
            "domain_filter": domain,
            "kpis": overview["kpis"],
            "top_emerging_rising": [
                {
                    "skill": s["skill_display"],
                    "velocity_6m_pct": s["market_velocity"],
                    "projected_index": s["projected_demand_index"],
                    "supply": s["current_supply"],
                    "adjacent_supply": s["adjacent_supply_count"],
                    "recommended_action": s["recommended_action"],
                }
                for s in top_emerging
            ],
            "highest_scarcity": [
                {"skill": s["skill_display"], "scarcity_risk": s["scarcity_risk"], "supply": s["current_supply"]}
                for s in top_scarcity
            ],
            "declining_skills": [
                {"skill": s["skill_display"], "velocity_6m_pct": s["market_velocity"]}
                for s in top_declining
            ],
            "top_transitions": [
                f"{t['from_display']} -> {t['to_display']}" for t in overview["transitions"][:5]
            ],
        }

        try:
            from backend.common.services.ai.base import AIService
            ai = AIService(tenant_id=self.tenant_id)
            system_prompt = (
                "You are a Strategic Talent Intelligence Advisor for recruiters. "
                "Using ONLY the verified metrics in the JSON input, produce a crisp executive brief. "
                "Do not invent numbers or skills not present in the input. "
                "Respond ONLY with valid JSON matching this schema:\n"
                '{"headline": "", "summary": "", "immediate_actions": [{"action_type": "BUY|BUILD|REDEPLOY|BORROW", "title": "", "detail": ""}], "watchouts": []}'
            )
            result = await ai.generate_json(
                prompt=json.dumps(facts_payload),
                system_prompt=system_prompt,
            )
            if isinstance(result, dict) and result.get("headline"):
                result["grounded_on"] = facts_payload["kpis"]
                return result
        except Exception as exc:
            logger.warning(f"LLM brief unavailable, returning deterministic brief: {exc}")

        # Deterministic fallback grounded directly on computed numbers
        lead = top_emerging[0]["skill_display"] if top_emerging else "Emerging AI & Cloud Skills"
        scarce = top_scarcity[0]["skill_display"] if top_scarcity else "Specialized Roles"
        return {
            "headline": f"{overview['horizon_months']}-Month Talent Outlook: Prioritize {lead} & Adjacent Pipelines",
            "summary": (
                f"Analyzed {len(skills)} tracked skills across {overview['kpis']['workspace_roles_analyzed']} workspace roles "
                f"and {overview['kpis']['workspace_candidates_analyzed']} candidate profiles. "
                f"{overview['kpis']['emerging_skills_count']} breakout skills are accelerating while "
                f"{overview['kpis']['critical_scarcity_count']} face high supply scarcity (led by {scarce})."
            ),
            "immediate_actions": [
                {
                    "action_type": s["recommended_action"].upper(),
                    "title": f"{s['skill_display']} ({s['market_velocity']:+.1f}% velocity)",
                    "detail": f"Current pool: {s['current_supply']} direct, {s['adjacent_supply_count']} adjacent candidates.",
                }
                for s in top_emerging[:3]
            ],
            "watchouts": [
                f"{d['skill_display']} demand is contracting ({d['market_velocity']:+.1f}%). Consider redeploying talent into adjacent skills."
                for d in top_declining[:2]
            ],
            "grounded_on": facts_payload["kpis"],
        }

    async def predict_skill_realtime(
        self,
        skill_query: str,
        horizon_months: int = 120,
        region: str = "global",
    ) -> Dict[str, Any]:
        """
        Real-time skill predictor for ANY arbitrary skill searched by the user.
        Queries Stack Overflow, GitHub, Hacker News, arXiv, npm & ESCO in real time,
        checks workspace JDs & resumes, and runs the 4-model ML ensemble on the fly.
        """
        horizon = horizon_months if horizon_months in (3, 6, 12, 36, 60, 120) else 120
        reg_key = (region or "global").strip().lower()
        if reg_key not in REGION_PROFILES:
            reg_key = "global"
        reg_prof = REGION_PROFILES[reg_key]

        baselines = self.repo.get_public_baselines()
        q_low = (skill_query or "").strip().lower()
        q_canon = _canonicalize_skill(skill_query)
        baseline_match = next(
            (
                b for b in baselines
                if _canonicalize_skill(b["skill_normalized"]) == q_canon
                or (b.get("skill_display") or "").strip().lower() == q_low
            ),
            None,
        )
        # If the user clicked a multi-word display name like "Agentic Workflows & Tool Use",
        # query external APIs using the cleaner canonical keyword (e.g. "agentic workflows").
        effective_query = (
            baseline_match["skill_normalized"]
            if baseline_match and ("&" in skill_query or "(" in skill_query)
            else skill_query
        )

        pulse_svc = MarketPulseService(tenant_id=self.tenant_id)
        live_res = await pulse_svc.query_realtime_skill_databases(effective_query)

        norm = baseline_match["skill_normalized"] if baseline_match else live_res["skill_normalized"]
        resolved_domain = (baseline_match.get("domain") if baseline_match else None) or live_res["domain"]
        resolved_display = (baseline_match.get("skill_display") if baseline_match else None) or live_res["skill_display"]
        evolving_to = list(dict.fromkeys((_parse_json_list(baseline_match.get("evolving_to")) if baseline_match else []) + (live_res.get("evolving_to") or [])))
        evolving_from = _parse_json_list(baseline_match.get("evolving_from")) if baseline_match else []

        # If external APIs returned 0 hits for a known baseline skill, preserve baseline trend/series
        db_info_raw = live_res.get("live_databases") or {}
        total_live_hits = (
            (db_info_raw.get("github") or {}).get("total_repos", 0)
            + (db_info_raw.get("stackoverflow") or {}).get("count", 0)
            + (db_info_raw.get("hacker_news") or {}).get("recent_6m_mentions", 0)
            + (db_info_raw.get("arxiv") or {}).get("total_papers", 0)
        )
        if total_live_hits == 0 and baseline_match:
            b_series = [_to_float(x) for x in (_parse_json_list(baseline_match.get("monthly_series")) or [])]
            if len(b_series) >= 3:
                live_res["monthly_series"] = b_series
            live_res["trend_status"] = baseline_match.get("trend_status") or live_res["trend_status"]
            live_res["velocity_6m"] = _to_float(baseline_match.get("velocity_6m"), live_res["velocity_6m"])

        alias_map, meta_map = self._build_alias_resolver(baselines)
        signals = self._collect_tenant_signals(alias_map, meta_map)

        jd_demand = signals["active_jd_counts"].get(norm, 0)
        cand_supply = signals["total_cand_supply"].get(norm, 0)
        emp_supply = signals["internal_emp_supply"].get(norm, 0)

        # Train panel ML on existing baselines + this live-queried skill
        panel_data: Dict[str, Dict[str, Any]] = {}
        for b in baselines:
            bn = _canonicalize_skill(b["skill_normalized"])
            ms = [_to_float(x) for x in (_parse_json_list(b.get("monthly_series")) or [])]
            if len(ms) >= 3:
                panel_data[bn] = {"domain": b.get("domain") or "General", "series": ms}

        hist_series = list(live_res["monthly_series"])
        panel_data[norm] = {"domain": resolved_domain, "series": hist_series}

        ml_forecaster = EnsembleSkillForecaster()
        ml_forecaster.fit_panel(panel_data)

        fc = ml_forecaster.forecast(
            series=hist_series,
            horizon_months=horizon,
            domain=resolved_domain,
            trend_status=live_res["trend_status"],
            velocity_6m=live_res["velocity_6m"],
            evolving_to=evolving_to,
            evolving_from=evolving_from,
        )

        mult = 1.0
        if reg_key != "global":
            if live_res["trend_status"] == "emerging":
                mult *= reg_prof["emerging_mult"]
            if norm in _COMPLIANCE_SKILLS:
                mult *= reg_prof["compliance_mult"]
            if norm in _ENTERPRISE_SKILLS:
                mult *= reg_prof["enterprise_mult"]

        base_year = datetime.now(timezone.utc).year
        if horizon > 12:
            y_prev = round(hist_series[0], 1)
            y_curr = round(hist_series[-1], 1)
            hist_delta = round(y_curr - y_prev, 1)
            series_payload = [
                {
                    "month": str(base_year - 1),
                    "actual": y_prev,
                    "type": "historical",
                    "driver": "Live Database Baseline",
                    "reason": f"Baseline index ({y_prev}/100) synthesized from Stack Overflow, GitHub & Hacker News.",
                },
                {
                    "month": str(base_year),
                    "actual": y_curr,
                    "delta": hist_delta,
                    "type": "historical",
                    "driver": "Live Market Momentum",
                    "reason": (
                        f"Current index ({y_curr}/100, {hist_delta:+.1f} pts): "
                        f"GitHub {live_res['live_databases']['github'].get('total_repos', 0):,} repos, "
                        f"SO {live_res['live_databases']['stackoverflow'].get('count', 0):,} Qs, "
                        f"HN {live_res['live_databases']['hacker_news'].get('recent_6m_mentions', 0):,} mentions."
                    ),
                },
            ]
            for idx, pt in enumerate(fc["points"]):
                step_factor = 1.0 + (mult - 1.0) * min(1.0, (idx + 1) / max(len(fc["points"]), 1))
                p50 = round(min(99.0, max(2.0, pt["p50"] * step_factor)), 1)
                series_payload.append({
                    "month": str(base_year + idx + 1),
                    "p10": round(min(99.0, max(2.0, pt["p10"] * step_factor)), 1),
                    "p50": p50,
                    "p90": round(min(99.0, max(2.0, pt["p90"] * step_factor)), 1),
                    "delta": pt.get("delta", 0.0),
                    "driver": pt.get("driver", "ML Forecast"),
                    "reason": pt.get("reason", ""),
                    "type": "forecast",
                })
        else:
            future_labels = _future_months(horizon)
            hist_labels = _month_sequence(len(hist_series))
            series_payload = [
                {
                    "month": lbl,
                    "actual": val,
                    "type": "historical",
                    "driver": "Live Database Signal",
                    "reason": f"Estimated live index ({val}/100) from real-time external databases.",
                }
                for lbl, val in zip(hist_labels, hist_series)
            ]
            for idx, (lbl, pt) in enumerate(zip(future_labels, fc["points"])):
                step_factor = 1.0 + (mult - 1.0) * min(1.0, (idx + 1) / max(len(fc["points"]), 1))
                series_payload.append({
                    "month": lbl,
                    "p10": round(min(99.0, max(2.0, pt["p10"] * step_factor)), 1),
                    "p50": round(min(99.0, max(2.0, pt["p50"] * step_factor)), 1),
                    "p90": round(min(99.0, max(2.0, pt["p90"] * step_factor)), 1),
                    "delta": pt.get("delta", 0.0),
                    "driver": pt.get("driver", "ML Forecast"),
                    "reason": pt.get("reason", ""),
                    "type": "forecast",
                })

        curr_idx = round(hist_series[-1], 1)
        proj_idx = round(min(99.0, max(2.0, fc["projected_end"] * mult)), 1)
        delta_pct = round(((proj_idx - curr_idx) / max(curr_idx, 1.0)) * 100.0, 1)

        db_info = live_res["live_databases"]
        explanation = (
            f"Real-time scan across GitHub ({db_info['github'].get('total_repos', 0):,} repos, "
            f"{db_info['github'].get('recent_6m_repos', 0):,} created in last 6M), "
            f"Stack Overflow ({db_info['stackoverflow'].get('count', 0):,} questions), "
            f"Hacker News ({db_info['hacker_news'].get('recent_6m_mentions', 0):,} recent mentions), "
            f"and arXiv ({db_info['arxiv'].get('total_papers', 0):,} papers). "
            f"Workspace: {jd_demand} active JDs, {cand_supply} matching candidates. {fc.get('outlook', '')}"
        ).strip()

        return {
            "skill": {
                "skill_normalized": norm,
                "skill_display": resolved_display,
                "category": "Live Real-Time Search",
                "domain": resolved_domain,
                "data_source": "realtime_databases",
                "evolving_to": evolving_to,
                "evolving_from": evolving_from,
                "horizon_months": horizon,
                "current_supply": cand_supply,
                "internal_workforce_supply": emp_supply,
                "active_jd_demand": jd_demand,
                "current_demand_index": curr_idx,
                "projected_demand_index": proj_idx,
                "demand_delta_pct": delta_pct,
                "market_velocity": live_res["velocity_6m"],
                "internal_velocity": 0.0,
                "acceleration": round(live_res["velocity_6m"] * 0.2, 1),
                "scarcity_risk": round(max(10.0, min(95.0, proj_idx - min(40.0, cand_supply * 1.5))), 1),
                "trend_status": live_res["trend_status"],
                "is_mature": live_res["is_mature"],
                "confidence_score": fc.get("accuracy", 78.0),
                "recommended_action": "build" if emp_supply >= 2 else "buy",
                "adjacent_supply_count": 0,
                "forecast_series": series_payload,
                "explanation": explanation,
                "live_databases": db_info,
            },
            "region_profile": {"region": reg_key, **reg_prof},
            "ml_models_active": fc.get("models_used", ["HistGradientBoosting", "Holt-Damped", "Ridge", "SciPy-SCurve"]),
        }

    def get_emerging_radar(self) -> Dict[str, Any]:
        """
        Real-Time Emerging Skills Radar:
        Combines newly emerging skills extracted directly from active Workspace JDs
        with live external feeds (HN Hiring, GitHub Breakout Repos, arXiv, PyPI/npm),
        explicitly excluding mature legacy technologies.
        """
        baselines = self.repo.get_public_baselines()
        baseline_map = {_canonicalize_skill(b["skill_normalized"]): b for b in baselines}
        job_roles = self.repo.fetch_tenant_job_roles() or []
        candidates = self.repo.fetch_tenant_candidates() or []

        # 1. Scan active Workspace Job Descriptions in real time
        jd_skill_roles: Dict[str, Dict[str, Any]] = {}
        for role in job_roles:
            title = role.get("title") or "Untitled Role"
            req_raw = _parse_json_list(role.get("required_skills"))
            blob_parts = [title, role.get("description") or ""]
            for s in req_raw:
                if isinstance(s, dict):
                    blob_parts.append(str(s.get("name") or s.get("skill") or ""))
                else:
                    blob_parts.append(str(s))
            blob = " ".join(blob_parts)

            found_norms: Dict[str, Tuple[str, str]] = {}
            for norm, display, dom in _extract_skills_from_text_blob(blob):
                found_norms[norm] = (display, dom)
            for s in req_raw:
                s_name = (s.get("name") or s.get("skill") or "") if isinstance(s, dict) else str(s)
                if s_name.strip():
                    c = _canonicalize_skill(s_name)
                    if c and c not in found_norms:
                        found_norms[c] = (s_name.strip(), "Workspace JD")

            for norm, (display, dom) in found_norms.items():
                if is_mature_core_skill(norm):
                    continue
                entry = jd_skill_roles.setdefault(norm, {
                    "skill_normalized": norm,
                    "skill_display": display,
                    "domain": dom,
                    "jd_count": 0,
                    "role_titles": [],
                })
                entry["jd_count"] += 1
                if title not in entry["role_titles"] and len(entry["role_titles"]) < 4:
                    entry["role_titles"].append(title)

        # Count matching candidates per skill
        cand_counts: Dict[str, int] = defaultdict(int)
        for c in candidates:
            c_skills = _parse_json_list(c.get("skills"))
            seen_c = set()
            for s in c_skills:
                cn = _canonicalize_skill(str(s))
                if cn and cn not in seen_c:
                    seen_c.add(cn)
                    cand_counts[cn] += 1

        # 2. Merge live external emerging signals + live-discovered baselines + JD emerging skills
        radar_map: Dict[str, Dict[str, Any]] = {}

        for norm, jd_info in jd_skill_roles.items():
            b = baseline_map.get(norm)
            if b:
                b_trend = (b.get("trend_status") or "stable").lower()
                b_cat = (b.get("category") or "").lower()
                b_vel = _to_float(b.get("velocity_6m"), 0.0)
                # Exclude established/stable/declining/negative-velocity stacks from Emerging Radar
                if b_cat == "developer ecosystem" or b_trend in ("stable", "declining") or b_vel <= 0.0 or (b_trend == "rising" and b_vel < 18.0):
                    continue
            radar_map[norm] = {
                "skill_normalized": norm,
                "skill_display": (b["skill_display"] if b else jd_info["skill_display"]),
                "domain": (b["domain"] if b else jd_info["domain"]),
                "source_type": "Workspace JDs + Live Market" if b else "Workspace JDs (Real-Time)",
                "sources": ["Workspace JDs"] + ([b.get("source")] if b and b.get("source") else []),
                "jd_mentions": jd_info["jd_count"],
                "role_titles": jd_info["role_titles"],
                "candidate_supply": cand_counts.get(norm, 0),
                "signal_score": round(min(98.0, (_to_float(b.get("emerging_score") or b.get("demand_index"), 64.0) if b else 64.0) + jd_info["jd_count"] * 3.0), 1),
                "velocity_6m": _to_float(b.get("velocity_6m"), 26.0) if b else 26.0,
                "rationale": (
                    f"Appearing in {jd_info['jd_count']} active JDs ({', '.join(jd_info['role_titles'])})."
                    + (f" {b.get('rationale')}" if b and b.get("rationale") else "")
                ),
            }

        for sig in self.repo.get_emerging_signals(limit=40):
            norm = _canonicalize_skill(sig.get("skill_normalized") or sig.get("skill_display") or "")
            if not norm or is_mature_core_skill(norm):
                continue
            b = baseline_map.get(norm)
            if b:
                b_trend = (b.get("trend_status") or "stable").lower()
                b_cat = (b.get("category") or "").lower()
                b_vel = _to_float(b.get("velocity_6m"), 0.0)
                if b_cat == "developer ecosystem" or b_trend in ("stable", "declining") or b_vel <= 0.0:
                    continue
            if norm in radar_map:
                radar_map[norm]["sources"].append(sig.get("source") or "live_feed")
                radar_map[norm]["signal_score"] = max(radar_map[norm]["signal_score"], _to_float(sig.get("signal_score"), 60.0))
            else:
                radar_map[norm] = {
                    "skill_normalized": norm,
                    "skill_display": sig.get("skill_display") or norm.title(),
                    "domain": sig.get("domain") or "Emerging Tech",
                    "source_type": "Live Internet Feed",
                    "sources": [sig.get("source") or "live_feed"],
                    "jd_mentions": jd_skill_roles.get(norm, {}).get("jd_count", 0),
                    "role_titles": jd_skill_roles.get(norm, {}).get("role_titles", []),
                    "candidate_supply": cand_counts.get(norm, 0),
                    "signal_score": _to_float(sig.get("signal_score"), 65.0),
                    "velocity_6m": round(min(70.0, _to_float(sig.get("signal_score"), 65.0) * 0.45), 1),
                    "rationale": sig.get("evidence_summary") or sig.get("sample_context") or "Detected accelerating in live external feeds.",
                }

        for b in baselines:
            norm = _canonicalize_skill(b["skill_normalized"])
            if is_mature_core_skill(norm):
                continue
            if (b.get("trend_status") or "").lower() != "emerging":
                continue
            if (b.get("category") or "").lower() == "developer ecosystem":
                continue
            if _to_float(b.get("velocity_6m"), 0.0) <= 0.0:
                continue
            if norm not in radar_map:
                radar_map[norm] = {
                    "skill_normalized": norm,
                    "skill_display": b["skill_display"],
                    "domain": b.get("domain") or "AI & Data",
                    "source_type": "Live Feed + ML Baseline",
                    "sources": [b.get("source") or "market_baseline"],
                    "jd_mentions": 0,
                    "role_titles": [],
                    "candidate_supply": cand_counts.get(norm, 0),
                    "signal_score": _to_float(b.get("emerging_score") or b.get("demand_index"), 62.0),
                    "velocity_6m": _to_float(b.get("velocity_6m"), 22.0),
                    "rationale": b.get("rationale") or "Emerging skill tracked by ML radar.",
                }

        items = sorted(
            radar_map.values(),
            key=lambda x: (x["velocity_6m"], x["jd_mentions"] > 0, x["signal_score"]),
            reverse=True,
        )
        return {
            "total_emerging": len(items),
            "workspace_jds_scanned": len(job_roles),
            "items": items[:40],
        }
