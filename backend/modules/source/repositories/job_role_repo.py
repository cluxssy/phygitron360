import json
from typing import Optional, List, Dict, Any
from backend.core.database import get_db_connection
from psycopg2.extras import RealDictCursor

class JobRoleRepository:
    def __init__(self, tenant_id: str = 'public'):
        self.tenant_id = tenant_id

    def _set_search_path(self, cur):
        cur.execute(f'SET search_path TO "{self.tenant_id}"')

    def create_job_role(self, data: Dict[str, Any]) -> int:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute('''
                    INSERT INTO job_roles (title, description, required_skills, min_experience, folder_id, education_requirements, careers_published)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                ''', (
                    data.get("title"),
                    data.get("description"),
                    json.dumps(data.get("required_skills", [])),
                    data.get("min_experience", 0),
                    data.get("folder_id"),
                    data.get("education_requirements") or [],
                    bool(data.get("careers_published"))
                ))
                role_id = cur.fetchone()[0]
                conn.commit()
                return role_id
        finally:
            conn.close()

    def get_all_job_roles(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute('''
                    SELECT 
                        jr.*,
                        rf.name AS folder_name,
                        rf.month_year AS folder_month_year,
                        COALESCE(
                            (
                                SELECT COUNT(DISTINCT c.id)
                                FROM candidates c
                                WHERE EXISTS (
                                    SELECT 1 FROM unnest(COALESCE(c.tags, '{}'::text[])) _t
                                    WHERE LOWER(TRIM(_t)) = LOWER(TRIM(jr.title))
                                )
                            ), 0
                        ) AS candidate_count
                    FROM job_roles jr
                    LEFT JOIN resume_folders rf ON jr.folder_id = rf.id
                    ORDER BY jr.created_at DESC
                ''')
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def get_job_role_by_id(self, role_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute('''
                    SELECT 
                        jr.*,
                        rf.name AS folder_name,
                        rf.month_year AS folder_month_year,
                        COALESCE(
                            (
                                SELECT COUNT(DISTINCT c.id)
                                FROM candidates c
                                WHERE EXISTS (
                                    SELECT 1 FROM unnest(COALESCE(c.tags, '{}'::text[])) _t
                                    WHERE LOWER(TRIM(_t)) = LOWER(TRIM(jr.title))
                                )
                            ), 0
                        ) AS candidate_count
                    FROM job_roles jr
                    LEFT JOIN resume_folders rf ON jr.folder_id = rf.id
                    WHERE jr.id = %s
                ''', (role_id,))
                row = cur.fetchone()
                return dict(row) if row else None
        finally:
            conn.close()
            
    def create_candidate_invite(self, data: Dict[str, Any]) -> int:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute('''
                    INSERT INTO candidate_invites 
                    (candidate_id, job_role_id, hr_user_id, temp_password_hash, email_sent_at, status)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                ''', (
                    data.get("candidate_id"),
                    data.get("job_role_id"),
                    data.get("hr_user_id"),
                    data.get("temp_password_hash"),
                    data.get("email_sent_at"),
                    data.get("status", "sent")
                ))
                invite_id = cur.fetchone()[0]
                conn.commit()
                return invite_id
        finally:
            conn.close()

    def get_invites_by_role(self, job_role_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute('''
                    SELECT i.*, c.full_name as candidate_name, c.email as candidate_email
                    FROM candidate_invites i
                    JOIN candidates c ON i.candidate_id = c.id
                    WHERE i.job_role_id = %s
                ''', (job_role_id,))
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def update_invite_status(self, invite_id: int, status: str, timestamp_field: str = None):
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                sql = f"UPDATE candidate_invites SET status = %s"
                params = [status]
                if timestamp_field:
                    sql += f", {timestamp_field} = CURRENT_TIMESTAMP"
                sql += " WHERE id = %s"
                params.append(invite_id)
                cur.execute(sql, params)
                conn.commit()
        finally:
            conn.close()

    def update_job_role(self, role_id: int, data: Dict[str, Any]) -> bool:
        if not data:
            return False
            
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                set_clause = ", ".join([f"{k} = %s" for k in data.keys()])
                values = list(data.values())
                values.append(role_id)
                cur.execute(f"UPDATE job_roles SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE id = %s", values)
                conn.commit()
                return cur.rowcount > 0
        finally:
            conn.close()

    def delete_job_role(self, role_id: int) -> bool:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                # Fetch role title before deletion so we can remove its tag from all resumes
                cur.execute("SELECT title FROM job_roles WHERE id = %s", (role_id,))
                row = cur.fetchone()
                role_title = row[0].strip() if row and row[0] else None

                # Unlink folders referencing this role
                cur.execute("UPDATE resume_folders SET job_role_id = NULL WHERE job_role_id = %s", (role_id,))

                # Delete dependent records
                cur.execute("DELETE FROM candidate_applications WHERE job_role_id = %s", (role_id,))
                cur.execute("DELETE FROM ai_scores WHERE job_role_id = %s", (role_id,))
                cur.execute("DELETE FROM candidate_invites WHERE job_role_id = %s", (role_id,))
                cur.execute("DELETE FROM job_roles WHERE id = %s", (role_id,))
                deleted = cur.rowcount > 0

                # Clean up this job tag from all candidates in this tenant
                if role_title:
                    cur.execute("""
                        UPDATE candidates
                        SET tags = ARRAY(
                            SELECT elem
                            FROM unnest(COALESCE(tags, '{}'::text[])) AS elem
                            WHERE LOWER(TRIM(elem)) <> LOWER(TRIM(%s))
                        ), updated_at = CURRENT_TIMESTAMP
                        WHERE tags IS NOT NULL AND (
                            %s = ANY(tags) 
                            OR LOWER(TRIM(%s)) = ANY(ARRAY(SELECT LOWER(TRIM(t)) FROM unnest(COALESCE(tags, '{}'::text[])) t))
                        )
                    """, (role_title, role_title, role_title))

                conn.commit()
                return deleted
        finally:
            conn.close()

    def delete_job_roles_bulk(self, role_ids: List[int]) -> int:
        if not role_ids:
            return 0
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                # Fetch role titles before deletion so we can remove their tags from all candidates
                cur.execute("SELECT title FROM job_roles WHERE id = ANY(%s)", (role_ids,))
                roles = [r[0].strip() for r in cur.fetchall() if r and r[0]]

                # Unlink folders referencing these roles
                cur.execute("UPDATE resume_folders SET job_role_id = NULL WHERE job_role_id = ANY(%s)", (role_ids,))

                # Delete dependent records
                cur.execute("DELETE FROM candidate_applications WHERE job_role_id = ANY(%s)", (role_ids,))
                cur.execute("DELETE FROM ai_scores WHERE job_role_id = ANY(%s)", (role_ids,))
                cur.execute("DELETE FROM candidate_invites WHERE job_role_id = ANY(%s)", (role_ids,))
                cur.execute("DELETE FROM job_roles WHERE id = ANY(%s)", (role_ids,))
                deleted_count = cur.rowcount

                # Clean up these job tags from candidates in this tenant
                if roles:
                    cur.execute("""
                        UPDATE candidates
                        SET tags = ARRAY(
                            SELECT elem
                            FROM unnest(COALESCE(tags, '{}'::text[])) AS elem
                            WHERE LOWER(TRIM(elem)) NOT IN (SELECT LOWER(TRIM(x)) FROM unnest(%s::text[]) x)
                        ), updated_at = CURRENT_TIMESTAMP
                        WHERE tags IS NOT NULL AND (
                            tags && %s::text[]
                            OR EXISTS (
                                SELECT 1 FROM unnest(COALESCE(tags, '{}'::text[])) t
                                WHERE LOWER(TRIM(t)) IN (SELECT LOWER(TRIM(x)) FROM unnest(%s::text[]) x)
                            )
                        )
                    """, (roles, roles, roles))

                conn.commit()
                return deleted_count
        finally:
            conn.close()

    def delete_all_job_roles(self):
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                # Fetch all role titles before deletion
                cur.execute("SELECT title FROM job_roles")
                roles = [r[0].strip() for r in cur.fetchall() if r and r[0]]

                cur.execute("UPDATE resume_folders SET job_role_id = NULL WHERE job_role_id IS NOT NULL")
                cur.execute("DELETE FROM candidate_applications WHERE job_role_id IS NOT NULL")
                cur.execute("DELETE FROM candidate_invites")
                cur.execute("DELETE FROM ai_scores WHERE job_role_id IS NOT NULL")
                cur.execute("DELETE FROM job_roles")

                # Clean up all job role tags from all candidates
                if roles:
                    cur.execute("""
                        UPDATE candidates
                        SET tags = ARRAY(
                            SELECT elem
                            FROM unnest(COALESCE(tags, '{}'::text[])) AS elem
                            WHERE LOWER(TRIM(elem)) NOT IN (SELECT LOWER(TRIM(x)) FROM unnest(%s::text[]) x)
                        ), updated_at = CURRENT_TIMESTAMP
                        WHERE tags IS NOT NULL AND (
                            tags && %s::text[]
                            OR EXISTS (
                                SELECT 1 FROM unnest(COALESCE(tags, '{}'::text[])) t
                                WHERE LOWER(TRIM(t)) IN (SELECT LOWER(TRIM(x)) FROM unnest(%s::text[]) x)
                            )
                        )
                    """, (roles, roles, roles))

                conn.commit()
        finally:
            conn.close()

    def get_candidate_rankings(self, role_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """SELECT a.*, c.full_name, c.email, c.current_designation, c.total_experience_years
                       FROM ai_scores a
                       JOIN candidates c ON a.entity_id = c.id
                       WHERE a.entity_type = 'candidate'
                         AND a.job_role_id = %s
                         AND a.score_type = 'role_fit'
                       ORDER BY a.score DESC""",
                    (role_id,),
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def get_all_candidates_for_scoring(self, tag: Optional[str] = None, tags: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                all_tags = []
                if tags:
                    all_tags.extend(tags)
                if tag and tag not in all_tags:
                    all_tags.append(tag)

                if all_tags:
                    sub_conds = []
                    params = []
                    for t in all_tags:
                        if not t:
                            continue
                        t_clean = t.strip().lower()
                        if t_clean in ("untagged", "general_pool", "general pool", "unassigned", "null", "none", "__untagged__"):
                            sub_conds.append("(tags IS NULL OR tags = '{}'::text[])")
                        else:
                            sub_conds.append("EXISTS (SELECT 1 FROM unnest(tags) _t WHERE LOWER(_t) = LOWER(%s))")
                            params.append(t.strip())

                    if sub_conds:
                        sql = f"SELECT id, total_experience_years FROM candidates WHERE status NOT IN ('Archived', 'Rejected') AND ({' OR '.join(sub_conds)})"
                        cur.execute(sql, tuple(params))
                    else:
                        cur.execute("SELECT id, total_experience_years FROM candidates WHERE status NOT IN ('Archived', 'Rejected')")
                else:
                    cur.execute("SELECT id, total_experience_years FROM candidates WHERE status NOT IN ('Archived', 'Rejected')")
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def get_candidate_for_scoring(self, candidate_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute("SELECT id, total_experience_years FROM candidates WHERE id = %s", (candidate_id,))
                row = cur.fetchone()
                return dict(row) if row else None
        finally:
            conn.close()

    def upsert_user_password_by_candidate(self, candidate_id: int, password_hash: str) -> dict:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                # Check if candidate already has a user account linked
                cur.execute("SELECT user_id, email, full_name FROM candidates WHERE id = %s", (candidate_id,))
                row = cur.fetchone()
                if not row:
                    return {"success": False}
                user_id, email, full_name = row
                
                if user_id:
                    # Candidate is already linked to a user account
                    cur.execute("SELECT employment_status FROM employees WHERE LOWER(email_id) = LOWER(%s)", (str(email or "").strip(),))
                    emp_row = cur.fetchone()
                    
                    is_exited = emp_row and emp_row[0] == 'Exited'
                    
                    cur.execute("SELECT role FROM users WHERE id = %s", (user_id,))
                    u_row = cur.fetchone()
                    
                    if u_row and u_row[0] != 'trainee' and not is_exited:
                        # Active Internal employee who is already linked - do NOT overwrite password
                        return {"is_internal": True, "user_id": user_id, "success": True}
                        
                    # Update password for existing linked account (external trainee or exited employee)
                    # We assume they need a fresh password for the new invite.
                    # If they are exited, we also make sure their account is active.
                    cur.execute(
                        """UPDATE users 
                           SET password_hash = %s, password_must_change = 1, is_active = 1
                           WHERE id = %s""",
                        (password_hash, user_id),
                    )
                    conn.commit()
                    return {"is_internal": False, "user_id": user_id, "success": True}
                else:
                    # Candidate is not linked. Check if an account exists with this email.
                    cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(%s)", (str(email or "").strip(),))
                    existing_user = cur.fetchone()
                    if existing_user:
                        existing_user_id = existing_user[0]
                        
                        cur.execute("SELECT employment_status FROM employees WHERE LOWER(email_id) = LOWER(%s)", (str(email or "").strip(),))
                        emp_row = cur.fetchone()
                        
                        is_exited = emp_row and emp_row[0] == 'Exited'
                        
                        if is_exited:
                            # Exited employee. Treat as external candidate.
                            cur.execute(
                                """UPDATE users 
                                   SET password_hash = %s, password_must_change = 1, is_active = 1
                                   WHERE id = %s""",
                                (password_hash, existing_user_id),
                            )
                            cur.execute("UPDATE candidates SET user_id = %s WHERE id = %s", (existing_user_id, candidate_id))
                            conn.commit()
                            return {"is_internal": False, "user_id": existing_user_id, "success": True}
                        else:
                            # Active Internal Employee
                            # Link candidate to existing internal employee, do NOT change their password or role
                            cur.execute("UPDATE candidates SET user_id = %s WHERE id = %s", (existing_user_id, candidate_id))
                            conn.commit()
                            return {"is_internal": True, "user_id": existing_user_id, "success": True}
                        
                    # Otherwise, create a brand new external trainee account
                    cur.execute(
                        """INSERT INTO users (username, password_hash, role, roles, password_must_change, is_active)
                           VALUES (%s, %s, 'trainee', ARRAY['trainee'], 1, 1)
                           RETURNING id""",
                        (email, password_hash)
                    )
                    new_user_id = cur.fetchone()[0]
                    cur.execute("UPDATE candidates SET user_id = %s WHERE id = %s", (new_user_id, candidate_id))
                    conn.commit()
                    return {"is_internal": False, "user_id": new_user_id, "success": True}
        finally:
            conn.close()

    def create_invite_if_not_exists(self, candidate_id: int, job_role_id: int, hr_id: int):
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                # Check if it exists manually since there's no unique constraint
                cur.execute("SELECT id FROM candidate_invites WHERE candidate_id = %s AND job_role_id = %s", (candidate_id, job_role_id))
                if not cur.fetchone():
                    cur.execute(
                        """INSERT INTO candidate_invites
                           (candidate_id, job_role_id, hr_user_id, email_sent_at, status)
                           VALUES (%s, %s, %s, CURRENT_TIMESTAMP, 'sent')""",
                        (candidate_id, job_role_id, hr_id),
                    )
                    conn.commit()
        finally:
            conn.close()

    def cancel_invite(self, candidate_id: int):
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                # Check if candidate exists and get their user_id
                cur.execute("SELECT user_id FROM candidates WHERE id = %s", (candidate_id,))
                row = cur.fetchone()
                if not row:
                    return {"success": False, "error": "Candidate not found"}
                
                user_id = row[0]
                
                # Delete the invite record
                cur.execute("DELETE FROM candidate_invites WHERE candidate_id = %s", (candidate_id,))
                
                # If they have a user account, check if it's a trainee
                if user_id:
                    cur.execute("SELECT role FROM users WHERE id = %s", (user_id,))
                    u_row = cur.fetchone()
                    if u_row and u_row[0] == 'trainee':
                        # Delete the trainee user account (which cascades or we manually unlink)
                        # First unlink from candidate to prevent cascade issues if candidates shouldn't be deleted
                        cur.execute("UPDATE candidates SET user_id = NULL, status = 'New' WHERE id = %s", (candidate_id,))
                        # Now delete the user account entirely
                        cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
                    else:
                        # Internal employee, just reset their candidate status but keep their user account
                        cur.execute("UPDATE candidates SET status = 'New' WHERE id = %s", (candidate_id,))
                else:
                    # No user account yet, just reset status
                    cur.execute("UPDATE candidates SET status = 'New' WHERE id = %s", (candidate_id,))
                
                conn.commit()
                return {"success": True}
        finally:
            conn.close()

    def get_invite_status(self, job_role_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """SELECT ci.id, ci.status, ci.email_sent_at, ci.opened_at, ci.logged_in_at,
                              c.full_name as candidate_name, c.email as candidate_email,
                              u.last_login
                       FROM candidate_invites ci
                       JOIN candidates c ON ci.candidate_id = c.id
                       LEFT JOIN users u ON c.user_id = u.id
                       WHERE ci.job_role_id = %s
                       ORDER BY ci.email_sent_at DESC""",
                    (job_role_id,),
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
