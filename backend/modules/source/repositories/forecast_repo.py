"""
Phygitron 360 — Skills Forecasting Repository
==============================================
Multi-tenant PostgreSQL persistence for:
  - Global shared skill taxonomy & market baselines (public schema)
  - Tenant skill demand time-series & computed forecasts (tenant schema)
  - Tenant skill graph transitions & co-occurrence edges (tenant schema)
  - Module-isolated reads across source (always) and deploy/verify/forge (only if enabled)
"""
import json
import logging
from typing import List, Dict, Any, Optional
from psycopg2.extras import RealDictCursor, execute_values

from backend.core.database import get_db_connection
from backend.modules.source.data.skills_market_baseline import BASELINE_SKILLS

logger = logging.getLogger(__name__)


class ForecastRepository:
    def __init__(self, tenant_id: str = "public"):
        self.tenant_id = tenant_id or "public"

    def _set_search_path(self, cur):
        cur.execute(f'SET search_path TO "{self.tenant_id}", public')

    # ------------------------------------------------------------------
    # Global Public Baselines (Idempotent Seeding & Reads)
    # ------------------------------------------------------------------

    def ensure_public_baselines_seeded(self) -> int:
        """Seed or refresh curated baseline skills into public schema."""
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                tax_rows = [
                    (
                        item["skill_display"],
                        item["skill_normalized"],
                        item["category"],
                        item["domain"],
                        json.dumps(item.get("aliases") or []),
                        item["trend_status"],
                    )
                    for item in BASELINE_SKILLS
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO global_skill_taxonomy
                        (name, normalized_name, category, domain, aliases, lifecycle_stage)
                    VALUES %s
                    ON CONFLICT (normalized_name) DO UPDATE SET
                        name = EXCLUDED.name,
                        category = EXCLUDED.category,
                        domain = EXCLUDED.domain,
                        aliases = EXCLUDED.aliases,
                        lifecycle_stage = EXCLUDED.lifecycle_stage,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    tax_rows,
                )

                base_rows = [
                    (
                        item["skill_normalized"],
                        item["skill_display"],
                        item["category"],
                        item["domain"],
                        item["demand_index"],
                        item["velocity_3m"],
                        item["velocity_6m"],
                        item["acceleration"],
                        item["trend_status"],
                        item["emerging_score"],
                        json.dumps(item.get("monthly_series") or []),
                        json.dumps(item.get("evolving_from") or []),
                        json.dumps(item.get("evolving_to") or []),
                        json.dumps(item.get("adjacent_skills") or []),
                        item.get("rationale") or "",
                    )
                    for item in BASELINE_SKILLS
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO market_skill_baselines (
                        skill_normalized, skill_display, category, domain,
                        demand_index, velocity_3m, velocity_6m, acceleration,
                        trend_status, emerging_score, monthly_series,
                        evolving_from, evolving_to, adjacent_skills, rationale
                    )
                    VALUES %s
                    ON CONFLICT (skill_normalized) DO UPDATE SET
                        skill_display = EXCLUDED.skill_display,
                        category = EXCLUDED.category,
                        domain = EXCLUDED.domain,
                        demand_index = EXCLUDED.demand_index,
                        velocity_3m = EXCLUDED.velocity_3m,
                        velocity_6m = EXCLUDED.velocity_6m,
                        acceleration = EXCLUDED.acceleration,
                        trend_status = EXCLUDED.trend_status,
                        emerging_score = EXCLUDED.emerging_score,
                        monthly_series = EXCLUDED.monthly_series,
                        evolving_from = EXCLUDED.evolving_from,
                        evolving_to = EXCLUDED.evolving_to,
                        adjacent_skills = EXCLUDED.adjacent_skills,
                        rationale = EXCLUDED.rationale,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    base_rows,
                )
                conn.commit()
                return len(BASELINE_SKILLS)
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed seeding public skill baselines: {exc}")
            return 0
        finally:
            conn.close()

    def get_public_baselines(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SET search_path TO public")
                cur.execute("SELECT * FROM market_skill_baselines ORDER BY demand_index DESC")
                rows = [dict(r) for r in cur.fetchall()]
                if not rows:
                    conn.close()
                    self.ensure_public_baselines_seeded()
                    return self.get_public_baselines_readonly()
                return rows
        except Exception as exc:
            logger.warning(f"Could not read market_skill_baselines: {exc}")
            return list(BASELINE_SKILLS)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def get_public_baselines_readonly(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SET search_path TO public")
                cur.execute("SELECT * FROM market_skill_baselines ORDER BY demand_index DESC")
                return [dict(r) for r in cur.fetchall()]
        except Exception:
            return list(BASELINE_SKILLS)
        finally:
            conn.close()

    def get_global_taxonomy(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SET search_path TO public")
                cur.execute("SELECT * FROM global_skill_taxonomy")
                return [dict(r) for r in cur.fetchall()]
        except Exception:
            return []
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Module Isolation Check (Feature #17)
    # ------------------------------------------------------------------

    def get_tenant_modules_enabled(self) -> List[str]:
        if self.tenant_id == "public":
            return ["source"]
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                cur.execute("SELECT modules_enabled FROM tenants WHERE id = %s", (self.tenant_id,))
                row = cur.fetchone()
                if row and row[0]:
                    return list(row[0])
                return ["source"]
        except Exception:
            return ["source"]
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Tenant Source Data Readers (Standalone Baseline)
    # ------------------------------------------------------------------

    def fetch_tenant_job_roles(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT id, title, description, required_skills, min_experience, created_at, updated_at
                    FROM job_roles
                    ORDER BY created_at ASC
                    """
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def fetch_tenant_candidates(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT id, first_name, last_name, full_name, email, current_designation,
                           total_experience_years, primary_skills, secondary_skills,
                           status, tags, created_at
                    FROM candidates
                    WHERE COALESCE(status, 'new') != 'archived'
                    ORDER BY created_at ASC
                    """
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def fetch_tenant_applications(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT ca.job_role_id, ca.candidate_id, ca.status, ca.created_at
                    FROM candidate_applications ca
                    """
                )
                return [dict(r) for r in cur.fetchall()]
        except Exception:
            return []
        finally:
            conn.close()

    def fetch_optional_employee_skill_matrix(self) -> List[Dict[str, Any]]:
        """
        Optional enrichment from Employee Central (deploy) ONLY when enabled.
        Respects module isolation cleanly.
        """
        if "deploy" not in self.get_tenant_modules_enabled():
            return []
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT sm.employee_code, sm.candidate_name, sm.primary_skillset, sm.secondary_skillset,
                           sm.experience_years, e.id AS employee_id, e.name AS employee_name,
                           e.team, e.designation, e.employment_status, e.exit_date,
                           u.id AS user_id
                    FROM skill_matrix sm
                    LEFT JOIN employees e ON sm.employee_code = e.employee_code
                    LEFT JOIN users u ON u.employee_code = sm.employee_code AND COALESCE(u.is_active, 1) = 1
                    WHERE COALESCE(e.employment_status, 'Active') = 'Active'
                    """
                )
                return [dict(r) for r in cur.fetchall()]
        except Exception as exc:
            logger.debug(f"Optional deploy skill_matrix read skipped: {exc}")
            return []
        finally:
            if conn:
                conn.close()

    def fetch_optional_verify_skill_signals(self) -> Dict[str, Any]:
        """
        Optional enrichment from Assessment Central (verify) ONLY when enabled.
        Returns published/draft assessments and skill-linked pass/score stats.
        """
        if "verify" not in self.get_tenant_modules_enabled():
            return {"assessments": [], "question_skills": [], "results": []}
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute("SELECT id, title, description, type, status FROM assessments WHERE COALESCE(is_deleted, FALSE) = FALSE ORDER BY created_at DESC LIMIT 100")
                assessments = [dict(r) for r in cur.fetchall()]

                cur.execute(
                    """
                    SELECT aq.assessment_id, aq.skill_id, aq.tags, st.normalized_name AS skill_normalized
                    FROM assessment_questions aq
                    LEFT JOIN skill_taxonomy st ON aq.skill_id = st.id
                    """
                )
                question_skills = [dict(r) for r in cur.fetchall()]

                cur.execute(
                    """
                    SELECT ar.assessment_id, ar.score, ar.pass_status, ar.weak_skill_ids
                    FROM assessment_results ar
                    ORDER BY ar.created_at DESC
                    LIMIT 500
                    """
                )
                results = [dict(r) for r in cur.fetchall()]
                return {
                    "assessments": assessments,
                    "question_skills": question_skills,
                    "results": results,
                }
        except Exception as exc:
            logger.debug(f"Optional verify read skipped: {exc}")
            return {"assessments": [], "question_skills": [], "results": []}
        finally:
            if conn:
                conn.close()

    def fetch_optional_forge_courses(self) -> List[Dict[str, Any]]:
        """
        Optional enrichment from Learning Central (forge) ONLY when enabled.
        """
        if "forge" not in self.get_tenant_modules_enabled():
            return []
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT id, title, description, category, difficulty, estimated_hours,
                           status, is_active, target_skill_ids, skill_ids
                    FROM forge_courses
                    WHERE COALESCE(is_active, TRUE) = TRUE
                    ORDER BY created_at DESC
                    LIMIT 150
                    """
                )
                return [dict(r) for r in cur.fetchall()]
        except Exception as exc:
            logger.debug(f"Optional forge read skipped: {exc}")
            return []
        finally:
            if conn:
                conn.close()

    def enroll_employees_in_forge_course(
        self,
        course_id: int,
        user_ids: List[int],
        assigned_by_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Enroll selected employee user_ids in a Learning Central course (idempotent)."""
        if not user_ids:
            return {"enrolled_count": 0, "skipped_existing": 0}
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute("SELECT id FROM forge_courses WHERE id = %s", (course_id,))
                if not cur.fetchone():
                    raise ValueError(f"Course {course_id} not found")

                enrolled = 0
                skipped = 0
                for uid in user_ids:
                    cur.execute(
                        "SELECT id FROM forge_enrollments WHERE user_id = %s AND course_id = %s",
                        (uid, course_id),
                    )
                    if cur.fetchone():
                        skipped += 1
                        continue
                    cur.execute(
                        """
                        INSERT INTO forge_enrollments
                            (user_id, course_id, status, progress_percent, enrolled_by, triggered_by, assigned_by_id)
                        VALUES (%s, %s, 'enrolled', 0, 'skills_forecast', 'skills_forecast', %s)
                        """,
                        (uid, course_id, assigned_by_id),
                    )
                    enrolled += 1
                conn.commit()
                return {"enrolled_count": enrolled, "skipped_existing": skipped}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def create_verify_assessment_draft(
        self,
        title: str,
        description: str,
        skill_normalized: str,
        created_by: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a draft skill-validation assessment in Assessment Central, seeding matching question_bank items."""
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    "SELECT id FROM skill_taxonomy WHERE normalized_name = %s",
                    (skill_normalized,),
                )
                sk_row = cur.fetchone()
                skill_id = sk_row["id"] if sk_row else None

                cur.execute(
                    """
                    INSERT INTO assessments (title, description, type, time_limit_minutes, pass_score, created_by, status)
                    VALUES (%s, %s, 'mixed', 30, 70.0, %s, 'draft')
                    RETURNING id
                    """,
                    (title, description, created_by),
                )
                assessment_id = cur.fetchone()["id"]

                # Pull up to 5 matching questions from question_bank if present
                cur.execute(
                    """
                    SELECT question_text, question_type, options, correct_answer, model_answer,
                           starter_code, test_cases, programming_language, accepted_file_types, marks, tags
                    FROM question_bank
                    WHERE COALESCE(is_deleted, FALSE) = FALSE
                      AND (
                        LOWER(COALESCE(topic, '')) LIKE %s
                        OR LOWER(question_text) LIKE %s
                        OR LOWER(COALESCE(tags::text, '')) LIKE %s
                      )
                    LIMIT 5
                    """,
                    (f"%{skill_normalized}%", f"%{skill_normalized}%", f"%{skill_normalized}%"),
                )
                bank_items = cur.fetchall()
                for idx, q in enumerate(bank_items):
                    cur.execute(
                        """
                        INSERT INTO assessment_questions (
                            assessment_id, question_text, question_type, options, correct_answer,
                            model_answer, starter_code, test_cases, programming_language,
                            accepted_file_types, skill_id, marks, order_index, tags
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            assessment_id,
                            q["question_text"],
                            q["question_type"],
                            json.dumps(q["options"]) if q["options"] is not None else None,
                            q["correct_answer"],
                            q["model_answer"],
                            q["starter_code"],
                            json.dumps(q["test_cases"]) if q["test_cases"] is not None else None,
                            q["programming_language"],
                            q["accepted_file_types"],
                            skill_id,
                            q["marks"] or 1.0,
                            idx,
                            json.dumps(q["tags"]) if q["tags"] is not None else "[]",
                        ),
                    )
                conn.commit()
                return {
                    "assessment_id": assessment_id,
                    "title": title,
                    "questions_seeded": len(bank_items),
                }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Tenant Taxonomy & Graph Persistence
    # ------------------------------------------------------------------

    def sync_tenant_skill_taxonomy_and_edges(
        self,
        skills_meta: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
    ) -> None:
        """Upsert discovered + baseline skills into tenant skill_taxonomy and skill_graph_edges."""
        if not skills_meta:
            return
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                rows = [
                    (
                        s["name"],
                        s["normalized_name"],
                        s.get("category") or "General",
                        s.get("domain") or "General",
                        json.dumps(s.get("aliases") or []),
                        s.get("source") or "internal",
                        bool(s.get("is_emerging", False)),
                    )
                    for s in skills_meta
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO skill_taxonomy
                        (name, normalized_name, category, domain, aliases, source, is_emerging)
                    VALUES %s
                    ON CONFLICT (normalized_name) DO UPDATE SET
                        category = COALESCE(NULLIF(EXCLUDED.category, 'General'), skill_taxonomy.category),
                        domain = COALESCE(NULLIF(EXCLUDED.domain, 'General'), skill_taxonomy.domain),
                        is_emerging = EXCLUDED.is_emerging OR skill_taxonomy.is_emerging,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    rows,
                )

                cur.execute("SELECT id, normalized_name FROM skill_taxonomy")
                id_map = {norm: sid for sid, norm in cur.fetchall()}

                edge_rows = []
                for e in edges:
                    from_id = id_map.get(e["from_norm"])
                    to_id = id_map.get(e["to_norm"])
                    if from_id and to_id and from_id != to_id:
                        edge_rows.append((
                            from_id,
                            to_id,
                            e["relation"],
                            float(e.get("weight", 0.5)),
                            int(e.get("evidence_count", 1)),
                        ))

                if edge_rows:
                    execute_values(
                        cur,
                        """
                        INSERT INTO skill_graph_edges
                            (from_skill_id, to_skill_id, relation, weight, evidence_count)
                        VALUES %s
                        ON CONFLICT (from_skill_id, to_skill_id, relation) DO UPDATE SET
                            weight = EXCLUDED.weight,
                            evidence_count = EXCLUDED.evidence_count,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        edge_rows,
                    )
                conn.commit()
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed syncing tenant skill graph for {self.tenant_id}: {exc}")
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Time-Series & Forecast Persistence
    # ------------------------------------------------------------------

    def replace_timeseries(self, rows: List[Dict[str, Any]]) -> None:
        if not rows:
            return
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                values = [
                    (
                        r["month_year"],
                        r["skill_normalized"],
                        r["skill_display"],
                        r["category"],
                        r["jd_demand_count"],
                        r["jd_demand_share"],
                        r["candidate_supply_count"],
                        r["hired_count"],
                    )
                    for r in rows
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO skill_demand_timeseries (
                        month_year, skill_normalized, skill_display, category,
                        jd_demand_count, jd_demand_share, candidate_supply_count, hired_count
                    )
                    VALUES %s
                    ON CONFLICT (month_year, skill_normalized) DO UPDATE SET
                        skill_display = EXCLUDED.skill_display,
                        category = EXCLUDED.category,
                        jd_demand_count = EXCLUDED.jd_demand_count,
                        jd_demand_share = EXCLUDED.jd_demand_share,
                        candidate_supply_count = EXCLUDED.candidate_supply_count,
                        hired_count = EXCLUDED.hired_count,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    values,
                )
                conn.commit()
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed writing skill_demand_timeseries: {exc}")
        finally:
            conn.close()

    def replace_forecasts(self, horizon_months: int, forecasts: List[Dict[str, Any]]) -> None:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                deduped: Dict[str, Dict[str, Any]] = {}
                for f in forecasts or []:
                    norm = f.get("skill_normalized")
                    if norm:
                        deduped[norm] = f
                unique_forecasts = list(deduped.values())

                cur.execute("DELETE FROM skill_forecasts WHERE horizon_months = %s", (horizon_months,))
                if unique_forecasts:
                    values = [
                        (
                            f["skill_normalized"],
                            f["skill_display"],
                            f["category"],
                            f["domain"],
                            horizon_months,
                            f["current_supply"],
                            f["internal_workforce_supply"],
                            f["active_jd_demand"],
                            f["current_demand_index"],
                            f["projected_demand_index"],
                            f["demand_delta_pct"],
                            f["market_velocity"],
                            f["internal_velocity"],
                            f["acceleration"],
                            f["scarcity_risk"],
                            f["trend_status"],
                            f["confidence_score"],
                            f["recommended_action"],
                            f["adjacent_supply_count"],
                            json.dumps(f.get("forecast_series") or []),
                            f.get("explanation") or "",
                        )
                        for f in unique_forecasts
                    ]
                    execute_values(
                        cur,
                        """
                        INSERT INTO skill_forecasts (
                            skill_normalized, skill_display, category, domain, horizon_months,
                            current_supply, internal_workforce_supply, active_jd_demand,
                            current_demand_index, projected_demand_index, demand_delta_pct,
                            market_velocity, internal_velocity, acceleration, scarcity_risk,
                            trend_status, confidence_score, recommended_action,
                            adjacent_supply_count, forecast_series, explanation
                        )
                        VALUES %s
                        ON CONFLICT (skill_normalized, horizon_months) DO UPDATE SET
                            skill_display = EXCLUDED.skill_display,
                            category = EXCLUDED.category,
                            domain = EXCLUDED.domain,
                            current_supply = EXCLUDED.current_supply,
                            internal_workforce_supply = EXCLUDED.internal_workforce_supply,
                            active_jd_demand = EXCLUDED.active_jd_demand,
                            current_demand_index = EXCLUDED.current_demand_index,
                            projected_demand_index = EXCLUDED.projected_demand_index,
                            demand_delta_pct = EXCLUDED.demand_delta_pct,
                            market_velocity = EXCLUDED.market_velocity,
                            internal_velocity = EXCLUDED.internal_velocity,
                            acceleration = EXCLUDED.acceleration,
                            scarcity_risk = EXCLUDED.scarcity_risk,
                            trend_status = EXCLUDED.trend_status,
                            confidence_score = EXCLUDED.confidence_score,
                            recommended_action = EXCLUDED.recommended_action,
                            adjacent_supply_count = EXCLUDED.adjacent_supply_count,
                            forecast_series = EXCLUDED.forecast_series,
                            explanation = EXCLUDED.explanation,
                            computed_at = CURRENT_TIMESTAMP
                        """,
                        values,
                    )
                conn.commit()
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed writing skill_forecasts: {exc}")
        finally:
            conn.close()

    def get_cached_forecasts(self, horizon_months: int = 6) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT * FROM skill_forecasts
                    WHERE horizon_months = %s
                    ORDER BY projected_demand_index DESC, demand_delta_pct DESC
                    """,
                    (horizon_months,),
                )
                return [dict(r) for r in cur.fetchall()]
        except Exception:
            return []
        finally:
            conn.close()

    def get_skill_timeseries(self, skill_normalized: str) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT month_year, jd_demand_count, jd_demand_share, candidate_supply_count, hired_count
                    FROM skill_demand_timeseries
                    WHERE skill_normalized = %s
                    ORDER BY month_year ASC
                    """,
                    (skill_normalized,),
                )
                return [dict(r) for r in cur.fetchall()]
        except Exception:
            return []
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Phase 2: External Market Pulse Tracking & Updates (public schema)
    # ------------------------------------------------------------------

    def create_pulse_run(self, trigger_type: str, sources_attempted: List[str]) -> Optional[int]:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                cur.execute(
                    """
                    INSERT INTO market_pulse_runs (trigger_type, sources_attempted, status)
                    VALUES (%s, %s, 'running')
                    RETURNING id
                    """,
                    (trigger_type, json.dumps(sources_attempted)),
                )
                run_id = cur.fetchone()[0]
                conn.commit()
                return run_id
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed creating market_pulse_run: {exc}")
            return None
        finally:
            conn.close()

    def finish_pulse_run(
        self,
        run_id: Optional[int],
        sources_succeeded: List[str],
        source_details: Dict[str, Any],
        skills_updated: int,
        new_emerging_discovered: int,
        status: str,
        error_summary: str = "",
    ) -> None:
        if run_id is None:
            return
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                cur.execute(
                    """
                    UPDATE market_pulse_runs
                    SET sources_succeeded = %s,
                        source_details = %s,
                        skills_updated = %s,
                        new_emerging_discovered = %s,
                        status = %s,
                        error_summary = %s,
                        completed_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                    """,
                    (
                        json.dumps(sources_succeeded),
                        json.dumps(source_details),
                        skills_updated,
                        new_emerging_discovered,
                        status,
                        error_summary,
                        run_id,
                    ),
                )
                conn.commit()
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed updating market_pulse_run {run_id}: {exc}")
        finally:
            conn.close()

    def get_latest_pulse_run(self) -> Optional[Dict[str, Any]]:
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SET search_path TO public")
                cur.execute(
                    """
                    SELECT * FROM market_pulse_runs
                    ORDER BY started_at DESC
                    LIMIT 1
                    """
                )
                row = cur.fetchone()
                return dict(row) if row else None
        except Exception:
            return None
        finally:
            if conn:
                conn.close()

    def upsert_emerging_signals(self, signals: List[Dict[str, Any]]) -> int:
        if not signals:
            return 0
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                rows = [
                    (
                        s["skill_normalized"],
                        s["skill_display"],
                        s.get("domain") or "AI & Data",
                        s.get("signal_source") or "external",
                        float(s.get("signal_score") or 50.0),
                        int(s.get("mention_count") or 1),
                        s.get("sample_context") or "",
                        s.get("esco_uri") or "",
                    )
                    for s in signals
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO market_emerging_signals (
                        skill_normalized, skill_display, domain, signal_source,
                        signal_score, mention_count, sample_context, esco_uri
                    )
                    VALUES %s
                    ON CONFLICT (skill_normalized) DO UPDATE SET
                        signal_score = GREATEST(market_emerging_signals.signal_score, EXCLUDED.signal_score),
                        mention_count = market_emerging_signals.mention_count + EXCLUDED.mention_count,
                        sample_context = COALESCE(NULLIF(EXCLUDED.sample_context, ''), market_emerging_signals.sample_context),
                        esco_uri = COALESCE(NULLIF(EXCLUDED.esco_uri, ''), market_emerging_signals.esco_uri),
                        last_seen_at = CURRENT_TIMESTAMP
                    """,
                    rows,
                )
                conn.commit()
                return len(rows)
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed upserting market_emerging_signals: {exc}")
            return 0
        finally:
            conn.close()

    def get_emerging_signals(self, include_promoted: bool = False, limit: int = 25) -> List[Dict[str, Any]]:
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SET search_path TO public")
                where = "" if include_promoted else "WHERE promoted_to_taxonomy = FALSE"
                cur.execute(
                    f"""
                    SELECT * FROM market_emerging_signals
                    {where}
                    ORDER BY signal_score DESC, mention_count DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return [dict(r) for r in cur.fetchall()]
        except Exception:
            return []
        finally:
            if conn:
                conn.close()

    def apply_market_baseline_updates(self, updates: List[Dict[str, Any]]) -> int:
        """Apply live external demand/velocity updates onto public.market_skill_baselines."""
        if not updates:
            return 0
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                for u in updates:
                    cur.execute(
                        """
                        UPDATE market_skill_baselines
                        SET demand_index = %s,
                            velocity_3m = %s,
                            velocity_6m = %s,
                            acceleration = %s,
                            trend_status = %s,
                            monthly_series = %s,
                            source = %s,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE skill_normalized = %s
                        """,
                        (
                            u["demand_index"],
                            u["velocity_3m"],
                            u["velocity_6m"],
                            u["acceleration"],
                            u["trend_status"],
                            json.dumps(u["monthly_series"]),
                            u["source"],
                            u["skill_normalized"],
                        ),
                    )
                conn.commit()
                return len(updates)
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed updating market_skill_baselines: {exc}")
            return 0
        finally:
            conn.close()

    def promote_skill_to_baselines(
        self,
        skill_normalized: str,
        skill_display: str,
        category: str = "Emerging Technology",
        domain: str = "AI & Data",
        initial_demand: float = 55.0,
        rationale: str = "",
    ) -> bool:
        """Promote an emerging external or unmapped workspace skill into global taxonomy + market baselines."""
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                cur.execute(
                    """
                    INSERT INTO global_skill_taxonomy (name, normalized_name, category, domain, aliases, lifecycle_stage)
                    VALUES (%s, %s, %s, %s, '[]'::jsonb, 'emerging')
                    ON CONFLICT (normalized_name) DO UPDATE SET
                        lifecycle_stage = 'emerging',
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (skill_display, skill_normalized, category, domain),
                )
                series = [
                    round(max(10.0, initial_demand * (0.35 + 0.059 * i)), 1)
                    for i in range(12)
                ]
                cur.execute(
                    """
                    INSERT INTO market_skill_baselines (
                        skill_normalized, skill_display, category, domain,
                        demand_index, velocity_3m, velocity_6m, acceleration,
                        trend_status, emerging_score, monthly_series,
                        evolving_from, evolving_to, adjacent_skills, rationale, source
                    )
                    VALUES (%s, %s, %s, %s, %s, 18.0, 34.0, 5.5, 'emerging', 86.0, %s, '[]'::jsonb, '[]'::jsonb, '[]'::jsonb, %s, 'promoted_market_signal')
                    ON CONFLICT (skill_normalized) DO UPDATE SET
                        demand_index = EXCLUDED.demand_index,
                        trend_status = 'emerging',
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (
                        skill_normalized,
                        skill_display,
                        category,
                        domain,
                        initial_demand,
                        json.dumps(series),
                        rationale or f"Promoted from live Market Pulse emerging signals ({domain}).",
                    ),
                )
                cur.execute(
                    """
                    UPDATE market_emerging_signals
                    SET promoted_to_taxonomy = TRUE, last_seen_at = CURRENT_TIMESTAMP
                    WHERE skill_normalized = %s
                    """,
                    (skill_normalized,),
                )
                conn.commit()
                return True
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed promoting skill {skill_normalized}: {exc}")
            return False
        finally:
            conn.close()

    def upsert_discovered_baselines(self, discovered: List[Dict[str, Any]]) -> int:
        """
        Batch-upsert dynamically discovered skills from live internet feeds
        into public.global_skill_taxonomy and public.market_skill_baselines.
        """
        if not discovered:
            return 0
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SET search_path TO public")
                tax_rows = [
                    (
                        d["skill_display"],
                        d["skill_normalized"],
                        d.get("category") or "Live Discovered",
                        d.get("domain") or "Technology & Engineering",
                        json.dumps(d.get("aliases") or []),
                        d.get("trend_status") or "emerging",
                    )
                    for d in discovered
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO global_skill_taxonomy
                        (name, normalized_name, category, domain, aliases, lifecycle_stage)
                    VALUES %s
                    ON CONFLICT (normalized_name) DO UPDATE SET
                        lifecycle_stage = EXCLUDED.lifecycle_stage,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    tax_rows,
                )

                base_rows = [
                    (
                        d["skill_normalized"],
                        d["skill_display"],
                        d.get("category") or "Live Discovered",
                        d.get("domain") or "Technology & Engineering",
                        float(d.get("demand_index") or 55.0),
                        float(d.get("velocity_3m") or 0.0),
                        float(d.get("velocity_6m") or 0.0),
                        float(d.get("acceleration") or 0.0),
                        d.get("trend_status") or "emerging",
                        float(d.get("emerging_score") or 75.0),
                        json.dumps(d.get("monthly_series") or []),
                        json.dumps(d.get("evolving_from") or []),
                        json.dumps(d.get("evolving_to") or []),
                        json.dumps(d.get("adjacent_skills") or []),
                        d.get("rationale") or "Dynamically discovered from live market feeds.",
                        d.get("source") or "live:discovered",
                    )
                    for d in discovered
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO market_skill_baselines (
                        skill_normalized, skill_display, category, domain,
                        demand_index, velocity_3m, velocity_6m, acceleration,
                        trend_status, emerging_score, monthly_series,
                        evolving_from, evolving_to, adjacent_skills, rationale, source
                    )
                    VALUES %s
                    ON CONFLICT (skill_normalized) DO UPDATE SET
                        demand_index = EXCLUDED.demand_index,
                        velocity_3m = EXCLUDED.velocity_3m,
                        velocity_6m = EXCLUDED.velocity_6m,
                        acceleration = EXCLUDED.acceleration,
                        trend_status = EXCLUDED.trend_status,
                        monthly_series = EXCLUDED.monthly_series,
                        rationale = EXCLUDED.rationale,
                        source = EXCLUDED.source,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    base_rows,
                )
                conn.commit()
                return len(discovered)
        except Exception as exc:
            conn.rollback()
            logger.warning(f"Failed upserting discovered baselines: {exc}")
            return 0
        finally:
            conn.close()
