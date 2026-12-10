import json
import decimal
import datetime
from typing import Optional, List, Dict, Any
from backend.core.database import get_db_connection
from psycopg2.extras import RealDictCursor

def _json_dumps(obj: Any) -> str:
    def _default(o):
        if isinstance(o, decimal.Decimal):
            return int(o) if o % 1 == 0 else float(o)
        if isinstance(o, (datetime.datetime, datetime.date)):
            return o.isoformat()
        return str(o)
    return json.dumps(obj, default=_default)

class AssignmentRepository:
    def __init__(self, tenant_id: str = 'public'):
        self.tenant_id = tenant_id

    def _set_search_path(self, cur):
        cur.execute(f'SET search_path TO "{self.tenant_id}", public')

    def get_assignable_users(self, assessment_id: Optional[int] = None) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                if assessment_id is not None:
                    cur.execute('''
                        SELECT u.id, u.username, u.role, u.is_active,
                               aa.id AS assignment_id, aa.status AS assignment_status,
                               CASE WHEN aa.id IS NOT NULL THEN TRUE ELSE FALSE END AS is_assigned
                        FROM users u
                        LEFT JOIN assessment_assignments aa ON aa.user_id = u.id AND aa.assessment_id = %s
                        WHERE u.role != 'candidate' AND u.is_active = 1
                        ORDER BY (aa.id IS NOT NULL) ASC, u.username ASC
                    ''', (assessment_id,))
                else:
                    cur.execute('''
                        SELECT id, username, role, is_active,
                               FALSE AS is_assigned, NULL AS assignment_status
                        FROM users 
                        WHERE role != 'candidate' AND is_active = 1
                        ORDER BY username ASC
                    ''')
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def get_user_info(self, user_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT u.id AS user_id, u.username AS email,
                           COALESCE(
                               NULLIF(e.name, ''),
                               NULLIF((SELECT full_name FROM candidates c WHERE c.user_id = u.id OR c.email = u.username ORDER BY c.id DESC LIMIT 1), '')
                           ) AS name
                    FROM users u
                    LEFT JOIN employees e ON e.employee_code = u.employee_code
                    WHERE u.id = %s
                    """,
                    (user_id,)
                )
                row = cur.fetchone()
                return dict(row) if row else None
        finally:
            conn.close()

    def get_user_assignments(self, user_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT
                        aa.id              AS assignment_id,
                        a.id               AS assessment_id,
                        a.title,
                        a.description,
                        a.time_limit_minutes,
                        a.pass_score,
                        aa.proctoring_config,
                        a.sections,
                        aa.status,
                        COALESCE(aa.strike_count, 0) AS strike_count,
                        aa.deadline,
                        aa.started_at,
                        aa.resume_count,
                        aa.terminated_by_proctor,
                        aa.created_at      AS assigned_at,
                        ar.id              AS result_id,
                        ar.score           AS score_percentage,
                        ar.pass_status     AS passed,
                        ar.submitted_at    AS graded_at
                    FROM assessment_assignments aa
                    JOIN assessments a ON a.id = aa.assessment_id
                    LEFT JOIN LATERAL (
                        SELECT id, score, pass_status, submitted_at
                        FROM assessment_results
                        WHERE assessment_id = a.id AND user_id = aa.user_id
                        ORDER BY submitted_at DESC NULLS LAST, id DESC
                        LIMIT 1
                    ) ar ON TRUE
                    WHERE aa.user_id = %s AND a.is_deleted = FALSE
                    ORDER BY aa.created_at DESC
                    """,
                    (user_id,),
                )
                rows = []
                for r in cur.fetchall():
                    row = dict(r)
                    for k, v in list(row.items()):
                        if isinstance(v, decimal.Decimal):
                            row[k] = int(v) if v % 1 == 0 else float(v)
                    rows.append(row)
                return rows
        finally:
            conn.close()

    def get_assignment(self, asm_id: int, user_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    "SELECT id, status FROM assessment_assignments WHERE assessment_id = %s AND user_id = %s",
                    (asm_id, user_id),
                )
                row = cur.fetchone()
                return dict(row) if row else None
        finally:
            conn.close()

    def update_assignment_status(
        self, asm_id: int, user_id: int, status: str, 
        deadline: Optional[str] = None, proctoring_config: Optional[Dict[str, Any]] = None
    ) -> None:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    UPDATE assessment_assignments
                    SET status = %s, 
                        deadline = COALESCE(%s, deadline),
                        proctoring_config = COALESCE(%s, proctoring_config),
                        started_at = CASE WHEN %s = 'pending' THEN NULL ELSE started_at END,
                        strike_count = CASE WHEN %s = 'pending' THEN 0 ELSE strike_count END,
                        resume_count = CASE WHEN %s = 'pending' THEN 0 ELSE resume_count END,
                        terminated_by_proctor = CASE WHEN %s = 'pending' THEN FALSE ELSE terminated_by_proctor END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE assessment_id = %s AND user_id = %s
                    """,
                    (status, deadline, _json_dumps(proctoring_config) if proctoring_config else None, status, status, status, status, asm_id, user_id),
                )
                conn.commit()
        finally:
            conn.close()

    def create_assignment(
        self, asm_id: int, user_id: int, assigned_by: int, 
        deadline: Optional[str] = None, proctoring_config: Optional[Dict[str, Any]] = None
    ) -> None:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    INSERT INTO assessment_assignments
                        (assessment_id, user_id, assigned_by, deadline, proctoring_config, status)
                    VALUES (%s, %s, %s, %s, %s, 'pending')
                    """,
                    (asm_id, user_id, assigned_by, deadline, _json_dumps(proctoring_config) if proctoring_config else None),
                )
                conn.commit()
        finally:
            conn.close()

    def get_assignment_candidates(self, asm_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT
                        aa.id              AS assignment_id,
                        u.id               AS user_id,
                        COALESCE(
                            NULLIF(e.name, ''),
                            NULLIF((SELECT full_name FROM candidates c WHERE c.user_id = u.id OR LOWER(c.email) = LOWER(u.username) ORDER BY c.id DESC LIMIT 1), '')
                        ) AS name,
                        u.username         AS email,
                        aa.status,
                        COALESCE(aa.strike_count, 0) AS strike_count,
                        COALESCE(aa.resume_count, 0) AS resume_count,
                        COALESCE(aa.extra_time_seconds, 0) AS extra_time_seconds,
                        COALESCE(aa.terminated_by_proctor, FALSE) AS terminated_by_proctor,
                        a.time_limit_minutes,
                        aa.deadline,
                        aa.started_at,
                        aa.created_at      AS assigned_at
                    FROM assessment_assignments aa
                    JOIN assessments a ON a.id = aa.assessment_id
                    JOIN users u ON u.id = aa.user_id
                    LEFT JOIN employees e ON e.employee_code = u.employee_code
                    WHERE aa.assessment_id = %s
                    ORDER BY aa.created_at DESC
                    """,
                    (asm_id,),
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def get_recent_assignments(self, limit: int = 10) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT
                        aa.id              AS assignment_id,
                        u.id               AS user_id,
                        u.username         AS email,
                        a.title            AS assessment_title,
                        aa.status,
                        aa.created_at      AS assigned_at
                    FROM assessment_assignments aa
                    JOIN users u ON u.id = aa.user_id
                    JOIN assessments a ON a.id = aa.assessment_id
                    ORDER BY aa.created_at DESC
                    LIMIT %s
                    """,
                    (limit,)
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def update_custom_questions(self, asm_id: int, user_id: int, custom_questions: List[Dict[str, Any]]) -> None:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    UPDATE assessment_assignments
                    SET custom_questions = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE assessment_id = %s AND user_id = %s
                    """,
                    (_json_dumps(custom_questions), asm_id, user_id),
                )
                conn.commit()
        finally:
            conn.close()

    def start_session(self, asm_id: int, user_id: int) -> Optional[Dict[str, Any]]:
        """
        Start or resume an assigned session.
        - Unassigned or non-active assessment: raises PermissionError.
        - Already submitted / graded / terminated / expired: raises PermissionError.
        - Deadline elapsed before starting: marks expired and raises PermissionError.
        - Fresh start: sets started_at, status='in_progress'. Returns session meta.
        - Resume (already started): increments resume_count without resetting started_at.
        """
        from datetime import datetime, timezone

        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT aa.id, aa.started_at, aa.resume_count, aa.strike_count,
                           aa.terminated_by_proctor, aa.proctoring_config, aa.status,
                           aa.deadline, COALESCE(aa.extra_time_seconds, 0) AS extra_time_seconds,
                           a.time_limit_minutes, a.status AS assessment_status, a.is_deleted
                    FROM assessment_assignments aa
                    JOIN assessments a ON a.id = aa.assessment_id
                    WHERE aa.assessment_id = %s AND aa.user_id = %s
                    LIMIT 1
                    """,
                    (asm_id, user_id)
                )
                row = cur.fetchone()
                if not row:
                    return None

                if row.get("is_deleted") or (row.get("assessment_status") or "").lower() != "active":
                    raise PermissionError("This assessment is not currently active.")

                status_lower = (row.get("status") or "").lower()
                if row.get("terminated_by_proctor") or status_lower == "terminated":
                    raise PermissionError("This assessment was terminated due to proctoring violations.")
                if status_lower in ("submitted", "graded"):
                    raise PermissionError("You have already submitted this assessment.")
                if status_lower == "expired":
                    raise PermissionError("The deadline for this assessment has expired.")

                now = datetime.now(timezone.utc)
                deadline = row.get("deadline")
                if deadline is not None:
                    if isinstance(deadline, str):
                        try:
                            deadline = datetime.fromisoformat(deadline.replace("Z", "+00:00"))
                        except Exception:
                            deadline = None
                    if isinstance(deadline, datetime):
                        if deadline.tzinfo is None:
                            deadline = deadline.replace(tzinfo=timezone.utc)
                        if row["started_at"] is None and now > deadline:
                            cur.execute(
                                "UPDATE assessment_assignments SET status = 'expired', updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                                (row["id"],),
                            )
                            conn.commit()
                            raise PermissionError("The deadline for this assessment has passed.")

                limit_mins = int(row["time_limit_minutes"]) if row.get("time_limit_minutes") else None
                extra_secs = int(row.get("extra_time_seconds") or 0)
                if row["started_at"] is None:
                    cur.execute(
                        """
                        UPDATE assessment_assignments
                        SET status = 'in_progress', started_at = CURRENT_TIMESTAMP,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = %s
                        RETURNING started_at
                        """,
                        (row["id"],)
                    )
                    cur.fetchone()
                    time_remaining = (limit_mins * 60 + extra_secs) if limit_mins else None
                else:
                    cur.execute(
                        """
                        UPDATE assessment_assignments
                        SET resume_count = COALESCE(resume_count, 0) + 1,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = %s
                        """,
                        (row["id"],)
                    )
                    started_at = row["started_at"]
                    if limit_mins and started_at:
                        if started_at.tzinfo is None:
                            started_at = started_at.replace(tzinfo=timezone.utc)
                        elapsed = (now - started_at).total_seconds()
                        time_remaining = max(0, int(limit_mins * 60 + extra_secs - elapsed))
                    else:
                        time_remaining = None

                conn.commit()
                return {
                    "assignment_id": row["id"],
                    "session_already_started": row["started_at"] is not None,
                    "strike_count": row["strike_count"] or 0,
                    "terminated_by_proctor": row["terminated_by_proctor"] or False,
                    "proctoring_config": row["proctoring_config"],
                    "time_remaining_seconds": time_remaining,
                }
        finally:
            conn.close()

    def record_strike(
        self,
        asm_id: int,
        user_id: int,
        violation_name: str = "proctoring_violation",
        flag_type: str = "proctoring_violation",
        is_terminal: bool = False,
        max_strikes: int = 5,
    ) -> Dict[str, Any]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)

                cur.execute(
                    """
                    SELECT id, strike_count, terminated_by_proctor, proctoring_config, status
                    FROM assessment_assignments
                    WHERE assessment_id = %s AND user_id = %s
                    """,
                    (asm_id, user_id)
                )
                row = cur.fetchone()
                if not row:
                    raise PermissionError("No assignment found for this assessment.")

                assignment_id = row['id']

                if row['terminated_by_proctor'] or (row.get('status') or '').lower() == 'terminated':
                    return {"strike_count": row['strike_count'] or 0, "terminated_by_proctor": True}

                if (row.get('status') or '').lower() in ('submitted', 'graded'):
                    return {"strike_count": row['strike_count'] or 0, "terminated_by_proctor": False}

                cfg = row.get('proctoring_config')
                if isinstance(cfg, str):
                    try:
                        cfg = json.loads(cfg)
                    except Exception:
                        cfg = {}
                cfg = cfg if isinstance(cfg, dict) else {}

                if cfg.get('disabled') is True or cfg.get('strictness') in ('none', 'disabled'):
                    return {"strike_count": row['strike_count'] or 0, "terminated_by_proctor": False}

                server_max = cfg.get('max_strikes')
                effective_max = int(server_max) if isinstance(server_max, (int, float)) and server_max > 0 else max_strikes

                new_count = (row['strike_count'] or 0) + 1
                should_terminate = new_count >= effective_max

                cur.execute(
                    """
                    UPDATE assessment_assignments
                    SET strike_count = %s,
                        terminated_by_proctor = %s,
                        status = CASE WHEN %s THEN 'terminated' ELSE status END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                    """,
                    (new_count, should_terminate, should_terminate, assignment_id)
                )

                try:
                    cur.execute(
                        """
                        INSERT INTO proctoring_strikes
                            (assignment_id, violation_name, flag_type, strike_index)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (assignment_id, violation_name, flag_type, new_count)
                    )
                except Exception as e:
                    logger.warning("Failed to write proctoring_strike detail: %s", e)

                conn.commit()
                return {"strike_count": new_count, "terminated_by_proctor": should_terminate}
        finally:
            conn.close()

    def get_strike_history(self, asm_id: int, limit: int = 200) -> List[Dict[str, Any]]:
        """Fetch recent recorded strikes for this assessment across all assigned users."""
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT ps.id, aa.user_id, ps.assignment_id, ps.violation_name,
                           ps.flag_type, ps.strike_index, ps.created_at
                    FROM proctoring_strikes ps
                    JOIN assessment_assignments aa ON aa.id = ps.assignment_id
                    WHERE aa.assessment_id = %s
                    ORDER BY ps.created_at DESC
                    LIMIT %s
                    """,
                    (asm_id, limit),
                )
                rows = []
                for r in cur.fetchall():
                    d = dict(r)
                    if isinstance(d.get("created_at"), datetime.datetime):
                        d["created_at"] = d["created_at"].isoformat()
                    rows.append(d)
                return rows
        finally:
            conn.close()

    def extend_candidate_time(self, asm_id: int, user_id: int, add_seconds: int) -> Optional[Dict[str, Any]]:
        """Add extra proctor-approved seconds to a candidate assignment and return updated remaining time."""
        from datetime import datetime, timezone
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT aa.id, aa.started_at, COALESCE(aa.extra_time_seconds, 0) AS extra_time_seconds,
                           a.time_limit_minutes
                    FROM assessment_assignments aa
                    JOIN assessments a ON a.id = aa.assessment_id
                    WHERE aa.assessment_id = %s AND aa.user_id = %s
                    LIMIT 1
                    """,
                    (asm_id, user_id),
                )
                row = cur.fetchone()
                if not row:
                    return None
                new_extra = max(0, int(row["extra_time_seconds"] or 0) + int(add_seconds))
                cur.execute(
                    """
                    UPDATE assessment_assignments
                    SET extra_time_seconds = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                    """,
                    (new_extra, row["id"]),
                )
                conn.commit()
                limit_mins = int(row["time_limit_minutes"]) if row.get("time_limit_minutes") else None
                started_at = row.get("started_at")
                time_remaining = None
                if limit_mins and started_at:
                    if started_at.tzinfo is None:
                        started_at = started_at.replace(tzinfo=timezone.utc)
                    elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
                    time_remaining = max(0, int(limit_mins * 60 + new_extra - elapsed))
                elif limit_mins:
                    time_remaining = limit_mins * 60 + new_extra
                return {
                    "assignment_id": row["id"],
                    "user_id": user_id,
                    "added_seconds": int(add_seconds),
                    "extra_time_seconds": new_extra,
                    "time_remaining_seconds": time_remaining,
                }
        finally:
            conn.close()

    def force_terminate_session(self, asm_id: int, user_id: int, reason: str = "Terminated by proctor") -> Optional[Dict[str, Any]]:
        """Mark an active candidate assignment as force-terminated by a proctor."""
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    UPDATE assessment_assignments
                    SET terminated_by_proctor = TRUE,
                        status = CASE WHEN LOWER(COALESCE(status, '')) IN ('submitted', 'graded') THEN status ELSE 'terminated' END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE assessment_id = %s AND user_id = %s
                    RETURNING id, strike_count, status, terminated_by_proctor
                    """,
                    (asm_id, user_id),
                )
                row = cur.fetchone()
                if not row:
                    return None
                try:
                    cur.execute(
                        """
                        INSERT INTO proctoring_strikes (assignment_id, violation_name, flag_type, strike_index)
                        VALUES (%s, %s, 'proctor_terminated', %s)
                        """,
                        (row["id"], reason[:200], row["strike_count"] or 0),
                    )
                except Exception as exc:
                    logger.warning("Failed to record proctor termination strike: %s", exc)
                conn.commit()
                return {
                    "assignment_id": row["id"],
                    "user_id": user_id,
                    "status": row["status"],
                    "terminated_by_proctor": True,
                }
        finally:
            conn.close()
