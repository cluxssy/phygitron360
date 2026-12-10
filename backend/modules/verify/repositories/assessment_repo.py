import json
import decimal
from typing import Optional, List, Dict, Any
from backend.core.database import get_db_connection
from psycopg2.extras import RealDictCursor
from datetime import datetime

class AssessmentRepository:
    def __init__(self, tenant_id: str = 'public'):
        self.tenant_id = tenant_id

    def _set_search_path(self, cur):
        cur.execute(f'SET search_path TO "{self.tenant_id}", public')

    def create_assessment(self, data: Dict[str, Any]) -> int:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute('''
                    INSERT INTO assessments 
                    (title, description, type, time_limit_minutes, pass_score, 
                     shuffle_questions, show_result_immediately, is_adaptive, created_by, status, is_deleted, org_id, sections)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                ''', (
                    data.get("title"),
                    data.get("description"),
                    data.get("type", "mcq"),
                    data.get("time_limit_minutes"),
                    data.get("pass_score", 70.0),
                    data.get("shuffle_questions", False),
                    data.get("show_result_immediately", True),
                    bool(data.get("is_adaptive", False)),
                    data.get("created_by"),
                    data.get("status", "draft"),
                    False,
                    data.get("org_id"),
                    json.dumps(data.get("sections", []))
                ))
                asm_id = cur.fetchone()[0]
                
                # Create Questions
                for q in data.get("questions", []):
                    cur.execute('''
                        INSERT INTO assessment_questions 
                        (assessment_id, question_text, question_type, options, correct_answer, 
                         model_answer, starter_code, test_cases, programming_language, 
                         accepted_file_types, skill_id, marks, order_index, tags, images, section_id, difficulty)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ''', (
                        asm_id,
                        q.get("question_text"),
                        q.get("question_type"),
                        json.dumps(q.get("options", [])),
                        q.get("correct_answer"),
                        q.get("model_answer"),
                        q.get("starter_code"),
                        json.dumps(q.get("test_cases", [])),
                        q.get("programming_language"),
                        q.get("accepted_file_types"),
                        q.get("skill_id"),
                        q.get("marks", 1.0),
                        q.get("order_index", 0),
                        json.dumps(q.get("tags", [])),
                        json.dumps(q.get("images", [])),
                        q.get("section_id"),
                        q.get("difficulty", "medium"),
                    ))
                
                conn.commit()
                return asm_id
        finally:
            conn.close()

    def get_assessment_by_id(self, asm_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute("SELECT * FROM assessments WHERE id = %s AND is_deleted = FALSE", (asm_id,))
                row = cur.fetchone()
                if not row:
                    return None
                
                result = dict(row)
                for k, v in list(result.items()):
                    if isinstance(v, decimal.Decimal):
                        result[k] = int(v) if v % 1 == 0 else float(v)

                if isinstance(result.get("sections"), str):
                    try:
                        result["sections"] = json.loads(result["sections"])
                    except Exception:
                        result["sections"] = []
                elif result.get("sections") is None:
                    result["sections"] = []

                cur.execute("SELECT * FROM assessment_questions WHERE assessment_id = %s ORDER BY order_index", (asm_id,))
                raw_qs = cur.fetchall()
                questions = []
                for r in raw_qs:
                    qd = dict(r)
                    for k, v in list(qd.items()):
                        if isinstance(v, decimal.Decimal):
                            qd[k] = int(v) if v % 1 == 0 else float(v)
                    for col in ("options", "test_cases", "tags", "images"):
                        if isinstance(qd.get(col), str):
                            try:
                                qd[col] = json.loads(qd[col])
                            except Exception:
                                qd[col] = []
                        elif qd.get(col) is None:
                            qd[col] = []
                    questions.append(qd)
                result['questions'] = questions
                return result
        finally:
            conn.close()

    def get_all_assessments(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute('''
                    SELECT a.*, COUNT(q.id) AS question_count
                    FROM assessments a
                    LEFT JOIN assessment_questions q ON q.assessment_id = a.id
                    WHERE a.is_deleted = FALSE
                    GROUP BY a.id
                    ORDER BY a.created_at DESC
                ''')
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def update_assessment(self, asm_id: int, updates: Dict[str, Any], questions: Optional[List[Dict[str, Any]]] = None) -> bool:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                if updates:
                    set_clauses = ", ".join(f"{k} = %s" for k in updates)
                    values = list(updates.values()) + [asm_id]
                    cur.execute(
                        f"UPDATE assessments SET {set_clauses}, updated_at = CURRENT_TIMESTAMP WHERE id = %s AND is_deleted = FALSE",
                        values,
                    )
                    if cur.rowcount == 0:
                        conn.rollback()
                        return False
                else:
                    cur.execute("SELECT 1 FROM assessments WHERE id = %s AND is_deleted = FALSE", (asm_id,))
                    if not cur.fetchone():
                        return False

                if questions is not None:
                    cur.execute("DELETE FROM assessment_questions WHERE assessment_id = %s", (asm_id,))
                    for idx, qd in enumerate(questions):
                        cur.execute('''
                            INSERT INTO assessment_questions
                            (assessment_id, question_text, question_type, options, correct_answer,
                             model_answer, starter_code, test_cases, programming_language,
                             accepted_file_types, skill_id, marks, order_index, tags, images,
                             section_id, difficulty)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ''', (
                            asm_id,
                            qd.get("question_text"),
                            qd.get("question_type"),
                            json.dumps(qd.get("options", [])),
                            qd.get("correct_answer"),
                            qd.get("model_answer"),
                            qd.get("starter_code"),
                            json.dumps(qd.get("test_cases", [])),
                            qd.get("programming_language"),
                            qd.get("accepted_file_types"),
                            qd.get("skill_id"),
                            qd.get("marks", 1.0),
                            qd.get("order_index", idx),
                            json.dumps(qd.get("tags", [])),
                            json.dumps(qd.get("images", [])),
                            qd.get("section_id"),
                            qd.get("difficulty", "medium"),
                        ))

                conn.commit()
                return True
        finally:
            conn.close()

    def delete_assessment(self, asm_id: int) -> bool:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute(
                    "UPDATE assessments SET is_deleted = TRUE, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                    (asm_id,),
                )
                conn.commit()
                return cur.rowcount > 0
        finally:
            conn.close()

    def update_assessment_status(self, asm_id: int, status: str) -> bool:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._set_search_path(cur)
                cur.execute("UPDATE assessments SET status = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s AND is_deleted = FALSE", (status, asm_id))
                conn.commit()
                return cur.rowcount > 0
        finally:
            conn.close()

    def get_candidate_assignment_state(self, asm_id: int, user_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute(
                    """
                    SELECT aa.id AS assignment_id, aa.strike_count, aa.terminated_by_proctor,
                           aa.proctoring_config, aa.started_at, aa.status, aa.deadline,
                           COALESCE(aa.extra_time_seconds, 0) AS extra_time_seconds,
                           aa.custom_questions
                    FROM assessment_assignments aa
                    WHERE aa.assessment_id = %s AND aa.user_id = %s
                    LIMIT 1
                    """,
                    (asm_id, user_id),
                )
                row = cur.fetchone()
                return dict(row) if row else None
        finally:
            conn.close()

    def get_proctoring_defaults(self) -> Dict[str, Any]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT settings FROM public.tenants WHERE id = %s", (self.tenant_id,))
                row = cur.fetchone()
                settings = dict(row["settings"]) if row and row.get("settings") else {}
                return settings.get("proctoring_defaults", {})
        finally:
            conn.close()

    def save_proctoring_defaults(self, proctoring_defaults: Dict[str, Any]) -> None:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT settings FROM public.tenants WHERE id = %s", (self.tenant_id,))
                row = cur.fetchone()
                settings = dict(row["settings"]) if row and row.get("settings") else {}
                settings["proctoring_defaults"] = proctoring_defaults
                cur.execute(
                    "UPDATE public.tenants SET settings = %s WHERE id = %s",
                    (json.dumps(settings), self.tenant_id),
                )
                conn.commit()
        finally:
            conn.close()

    def get_user_assignments(self, user_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute('''
                    SELECT a.*, asm.title, asm.type, asm.time_limit_minutes, asm.pass_score
                    FROM assessment_assignments a
                    JOIN assessments asm ON a.assessment_id = asm.id
                    WHERE a.user_id = %s
                    ORDER BY a.created_at DESC
                ''', (user_id,))
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def get_results_by_assessment(self, asm_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute('''
                    SELECT r.*, u.username as user_name
                    FROM assessment_results r
                    JOIN users u ON r.user_id = u.id
                    WHERE r.assessment_id = %s
                    ORDER BY r.score DESC
                ''', (asm_id,))
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def get_result_by_id(self, result_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                self._set_search_path(cur)
                cur.execute("SELECT * FROM assessment_results WHERE id = %s", (result_id,))
                row = cur.fetchone()
                if not row: return None
                result = dict(row)
                
                cur.execute("SELECT * FROM proctoring_flags WHERE assessment_result_id = %s", (result_id,))
                result['flags'] = [dict(r) for r in cur.fetchall()]
                return result
        finally:
            conn.close()
