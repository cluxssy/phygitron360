"""
Verify Module — AI Copilot & Evaluation Services
=================================================
Provides:
  1. Assessment Blueprint Generator (Role / Skill-Gap -> Full Exam, reusing Question Bank)
  2. AI Code Quality & Complexity Review
  3. Manual Grading Copilot (written & file_upload content extraction + suggested rubric scores)
  4. Query / Dispute Reply Drafter
  5. Proctoring Risk Triage Summary
  6. Hiring Manager Candidate Readiness Summary
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from typing import Any, Dict, List, Optional

from backend.common.services.ai.agents import AIAgents
from backend.core.database import DATA_DIR, get_db_connection, validate_schema_name
from backend.modules.verify.repositories.question_bank_repo import QuestionBankRepository
from psycopg2.extras import RealDictCursor

logger = logging.getLogger(__name__)

_FRAMEWORK_CODING_KEYWORDS = (
    "fastapi", "django", "flask", "express", "react", "angular", "vue",
    "middleware", "startup event", "websocket", "http endpoint", "rest api",
    "sqlalchemy", "dockerfile", "kubernetes", "celery", "redis",
)


def _is_framework_coding_prompt(question_text: str, starter_code: str = "") -> bool:
    """Return True when a prompt targets web/framework/infra code rather than standalone stdin/function execution."""
    haystack = f"{question_text or ''} {starter_code or ''}".lower()
    return any(kw in haystack for kw in _FRAMEWORK_CODING_KEYWORDS)


def _safe_extract_upload_preview(file_url: str, max_chars: int = 8000) -> str:
    """Read text from a local submission upload under DATA_DIR/uploads/submissions safely."""
    if not file_url or not isinstance(file_url, str):
        return ""
    if not file_url.startswith("/uploads/submissions/"):
        return ""

    rel = file_url.lstrip("/")
    base_dir = os.path.realpath(os.path.join(DATA_DIR, "uploads", "submissions"))
    target_path = os.path.realpath(os.path.join(DATA_DIR, rel))
    if not target_path.startswith(base_dir + os.sep) or not os.path.isfile(target_path):
        return ""

    ext = os.path.splitext(target_path)[1].lower()
    try:
        if ext in (".txt", ".md", ".py", ".js", ".json", ".csv"):
            with open(target_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read(max_chars)
        if ext == ".pdf":
            try:
                try:
                    from pypdf import PdfReader
                except ImportError:
                    from PyPDF2 import PdfReader
                reader = PdfReader(target_path)
                chunks = [page.extract_text() or "" for page in reader.pages[:8]]
                return "\n".join(chunks)[:max_chars]
            except Exception:
                return ""
        if ext == ".docx":
            try:
                import docx
                doc = docx.Document(target_path)
                return "\n".join(p.text for p in doc.paragraphs)[:max_chars]
            except Exception:
                return ""
    except Exception as exc:
        logger.warning("Failed to extract upload preview from %s: %s", target_path, exc)
    return ""


class VerifyAIService:
    def __init__(self, tenant_id: str = "public"):
        self.tenant_id = tenant_id
        self.ai_agents = AIAgents()

    def _load_job_role_context(self, job_role_id: int) -> Optional[Dict[str, Any]]:
        schema = validate_schema_name(self.tenant_id or "public")
        conn = get_db_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(f'SET search_path TO "{schema}", public')
                cur.execute(
                    "SELECT id, title, description, required_skills FROM job_roles WHERE id = %s",
                    (job_role_id,),
                )
                row = cur.fetchone()
                return dict(row) if row else None
        except Exception as exc:
            logger.warning("Could not load job_role %s: %s", job_role_id, exc)
            return None
        finally:
            conn.close()

    async def generate_assessment_blueprint(
        self,
        title: Optional[str] = None,
        topic: Optional[str] = None,
        job_role_id: Optional[int] = None,
        target_skills: Optional[List[str]] = None,
        question_types: Optional[List[str]] = None,
        total_questions: int = 8,
        difficulty: str = "medium",
    ) -> Dict[str, Any]:
        """Generate a structured multi-section assessment, reusing matching Question Bank items first."""
        total_questions = max(2, min(int(total_questions or 8), 25))
        allowed_types = [t for t in (question_types or ["mcq", "written", "coding"]) if t in {
            "mcq", "mcq_multi", "written", "fill_in", "coding", "file_upload"
        }] or ["mcq", "written"]

        role_ctx = self._load_job_role_context(job_role_id) if job_role_id else None
        skills = [str(s).strip() for s in (target_skills or []) if str(s).strip()]
        if role_ctx and isinstance(role_ctx.get("required_skills"), list):
            for rs in role_ctx["required_skills"]:
                name = rs.get("name") if isinstance(rs, dict) else str(rs)
                if name and name not in skills:
                    skills.append(name)

        effective_topic = (topic or (role_ctx["title"] if role_ctx else "") or ", ".join(skills[:3]) or "General Technical Skills").strip()
        effective_title = (title or f"{effective_topic} Assessment").strip()

        # Reuse matching questions from Question Bank first
        reused: List[Dict[str, Any]] = []
        try:
            bank_repo = QuestionBankRepository(tenant_id=self.tenant_id)
            search_terms = [effective_topic] + skills[:4]
            seen_ids = set()
            for term in search_terms:
                if not term:
                    continue
                rows = bank_repo.list_questions(search=term)[:total_questions]
                for row in rows:
                    if row["id"] in seen_ids:
                        continue
                    if row.get("question_type") not in allowed_types:
                        continue
                    seen_ids.add(row["id"])
                    reused.append({
                        "question_text": row["question_text"],
                        "question_type": row["question_type"],
                        "options": row.get("options") or [],
                        "correct_answer": row.get("correct_answer") or "",
                        "model_answer": row.get("model_answer") or "",
                        "starter_code": row.get("starter_code") or "",
                        "test_cases": row.get("test_cases") or [],
                        "programming_language": row.get("programming_language") or ("python" if row["question_type"] == "coding" else None),
                        "marks": float(row.get("marks") or 1.0),
                        "difficulty": difficulty,
                        "tags": row.get("tags") or [],
                        "from_bank": True,
                    })
                    if len(reused) >= total_questions // 2:
                        break
                if len(reused) >= total_questions // 2:
                    break
        except Exception as exc:
            logger.warning("Question bank lookup during blueprint generation failed: %s", exc)

        needed = max(1, total_questions - len(reused))
        system_prompt = """You are an expert technical & aptitude assessment architect.
Analyze the requested role, topic, and target skills, and organize the exam into logical subject/skill sections (for example, if asked for Python, English, JavaScript, Maths, and React, create domain sections like "Mathematics", "English & Communication", "Frontend (JavaScript & React)", and "Python", distributing questions evenly across all sections).
Respond ONLY with valid JSON matching this schema:
{
  "title": "Assessment Title",
  "description": "Short description for candidates",
  "time_limit_minutes": 45,
  "pass_score": 70,
  "sections": [
    {
      "title": "Section Title (e.g. Mathematics, English, Frontend (JavaScript & React), Python)",
      "instructions": "Short guidance for this section",
      "time_limit_minutes": 15
    }
  ],
  "questions": [
    {
      "question_text": "...",
      "question_type": "mcq | mcq_multi | written | fill_in | coding",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_answer": "For mcq: exact option string. For mcq_multi: JSON array string e.g. [\"Option A\",\"Option B\"]. For fill_in: exact answer",
      "model_answer": "Grading rubric for written/coding (working solution for coding)",
      "starter_code": "For coding only: self-contained Python function signature e.g. def solve(items):\\n    pass",
      "test_cases": [{"input": "[1, 2, 3]", "expected_output": "6", "is_hidden": false}, {"input": "[4, 5]", "expected_output": "9", "is_hidden": true}],
      "programming_language": "python",
      "marks": 1,
      "difficulty": "easy | medium | hard",
      "section_title": "Exact title matching one of the entries in sections[]"
    }
  ]
}
CRITICAL RULES FOR CODING QUESTIONS:
- Every "coding" question MUST be a self-contained algorithmic/data-processing problem runnable in standard Python (NO frameworks like FastAPI, Flask, Django, or external DB/network calls).
- Every "coding" question MUST include at least 2 valid "test_cases" with non-empty "input" (one argument per line, JSON-formatted for lists/dicts) and non-empty "expected_output"."""
        prompt = json.dumps({
            "title": effective_title,
            "topic": effective_topic,
            "job_description": (role_ctx or {}).get("description", ""),
            "target_skills": skills,
            "allowed_question_types": allowed_types,
            "questions_to_generate": needed,
            "difficulty": difficulty,
        }, default=str)

        ai_res = await self.ai_agents.ai.generate_json(prompt=prompt, system_prompt=system_prompt)
        generated_qs = ai_res.get("questions") if isinstance(ai_res, dict) else []
        if not isinstance(generated_qs, list):
            generated_qs = []

        # Build dynamic topic/skill sections from AI response (falling back cleanly if omitted)
        raw_sections = ai_res.get("sections") if isinstance(ai_res, dict) and isinstance(ai_res.get("sections"), list) else []
        section_defs: List[Dict[str, Any]] = []
        seen_sec_titles = set()
        for rs in raw_sections:
            if not isinstance(rs, dict):
                continue
            st = str(rs.get("title") or "").strip()
            if st and st.lower() not in seen_sec_titles:
                seen_sec_titles.add(st.lower())
                section_defs.append({
                    "id": f"sec_{uuid.uuid4().hex[:6]}",
                    "title": st,
                    "instructions": str(rs.get("instructions") or "Answer all questions in this section carefully."),
                    "time_limit_minutes": int(rs.get("time_limit_minutes") or 15),
                    "questions": [],
                })

        # Also inspect section_title / section_hint on generated questions if sections[] was omitted
        if not section_defs:
            for gq in generated_qs:
                if not isinstance(gq, dict):
                    continue
                st = str(gq.get("section_title") or gq.get("section_hint") or "").strip()
                if st and st.lower() not in seen_sec_titles:
                    seen_sec_titles.add(st.lower())
                    section_defs.append({
                        "id": f"sec_{uuid.uuid4().hex[:6]}",
                        "title": st,
                        "instructions": "Answer all questions in this section carefully.",
                        "time_limit_minutes": 15,
                        "questions": [],
                    })

        if not section_defs:
            section_defs = [{
                "id": f"sec_{uuid.uuid4().hex[:6]}",
                "title": effective_topic or "Assessment",
                "instructions": "Answer all questions carefully.",
                "time_limit_minutes": int((ai_res.get("time_limit_minutes") if isinstance(ai_res, dict) else None) or 45),
                "questions": [],
            }]

        def _match_section(raw_q: Dict[str, Any]) -> Dict[str, Any]:
            hint = str(raw_q.get("section_title") or raw_q.get("section_hint") or "").strip().lower()
            if hint:
                for sd in section_defs:
                    if sd["title"].lower() == hint or hint in sd["title"].lower() or sd["title"].lower() in hint:
                        return sd
            # Keyword match for reused Question Bank items or untagged items
            q_haystack = " ".join([
                str(raw_q.get("question_text") or ""),
                str(raw_q.get("topic") or ""),
                " ".join(str(t) for t in (raw_q.get("tags") or [])),
            ]).lower()
            best_sd = None
            best_hits = 0
            for sd in section_defs:
                words = [w.strip("()&,") for w in sd["title"].lower().split() if len(w.strip("()&,")) >= 3]
                hits = sum(1 for w in words if w in q_haystack)
                if hits > best_hits:
                    best_hits = hits
                    best_sd = sd
            return best_sd or section_defs[0]

        all_qs = reused + generated_qs[:needed]
        for idx, q in enumerate(all_qs):
            qt = (q.get("question_type") or "mcq").lower()
            raw_tcs = q.get("test_cases") if isinstance(q.get("test_cases"), list) else []
            valid_tcs = [
                tc for tc in raw_tcs
                if isinstance(tc, dict) and str(tc.get("expected_output") or "").strip() != ""
            ]

            # Framework/infra prompts without runnable test cases cannot be sandboxed via stdin -> classify as written (AI-graded)
            if qt == "coding" and len(valid_tcs) == 0 and _is_framework_coding_prompt(
                q.get("question_text", ""), q.get("starter_code", "")
            ):
                qt = "written"
                if not q.get("model_answer") and q.get("starter_code"):
                    q["model_answer"] = q["starter_code"]

            # Ensure standalone coding questions always have runnable starter_code + test_cases
            if qt == "coding" and len(valid_tcs) == 0:
                try:
                    fix_res = await self.ai_agents.ai.generate_json(
                        prompt=(
                            f"Convert or complete this coding question so it is a self-contained Python function "
                            f"with runnable starter_code, model_answer, and 2-3 test_cases (each having non-empty "
                            f"input and expected_output).\nQuestion: {q.get('question_text', '')}"
                        ),
                        system_prompt=(
                            'Respond ONLY with JSON: {"starter_code":"def solve(x):\\n    pass","model_answer":"...","test_cases":[{"input":"...","expected_output":"...","is_hidden":false},{"input":"...","expected_output":"...","is_hidden":true}]}'
                        ),
                    )
                    if isinstance(fix_res, dict):
                        cand_tcs = [
                            tc for tc in (fix_res.get("test_cases") or [])
                            if isinstance(tc, dict) and str(tc.get("expected_output", "")).strip() != ""
                        ]
                        if cand_tcs:
                            valid_tcs = cand_tcs
                            if fix_res.get("starter_code"):
                                q["starter_code"] = fix_res["starter_code"]
                            if fix_res.get("model_answer"):
                                q["model_answer"] = fix_res["model_answer"]
                except Exception as exc:
                    logger.warning("Coding test_cases backfill failed: %s", exc)

            # Fallback to written if still no runnable test cases exist
            if qt == "coding" and len(valid_tcs) == 0:
                qt = "written"

            target_sec = _match_section(q)
            q_clean = {
                "question_text": q.get("question_text") or "Question",
                "question_type": qt,
                "options": q.get("options") if isinstance(q.get("options"), list) else [],
                "correct_answer": q.get("correct_answer") if not isinstance(q.get("correct_answer"), list) else json.dumps(q["correct_answer"]),
                "model_answer": q.get("model_answer") or "",
                "starter_code": q.get("starter_code") or "",
                "test_cases": valid_tcs if qt == "coding" else [],
                "programming_language": q.get("programming_language") or ("python" if qt == "coding" else None),
                "marks": float(q.get("marks") or (5.0 if qt == "coding" else 2.0 if qt == "written" else 1.0)),
                "difficulty": q.get("difficulty") or difficulty,
                "section_id": target_sec["id"],
                "order_index": idx,
            }
            target_sec["questions"].append(q_clean)

        sections = []
        final_qs = []
        for sd in section_defs:
            if not sd["questions"]:
                continue
            sections.append({
                "id": sd["id"],
                "title": sd["title"],
                "instructions": sd["instructions"],
                "time_limit_minutes": sd["time_limit_minutes"],
            })
            final_qs.extend(sd["questions"])

        for i, q in enumerate(final_qs):
            q["order_index"] = i

        return {
            "title": (ai_res.get("title") if isinstance(ai_res, dict) else None) or effective_title,
            "description": (ai_res.get("description") if isinstance(ai_res, dict) else None) or f"AI-structured assessment covering {effective_topic}.",
            "type": "Mixed" if len(set(q["question_type"] for q in final_qs)) > 1 else (final_qs[0]["question_type"] if final_qs else "Mixed"),
            "time_limit_minutes": int((ai_res.get("time_limit_minutes") if isinstance(ai_res, dict) else None) or 45),
            "pass_score": float((ai_res.get("pass_score") if isinstance(ai_res, dict) else None) or 70),
            "sections": sections,
            "questions": final_qs,
            "reused_from_bank_count": len(reused),
        }

    async def review_code_quality(
        self,
        question_text: str,
        language: str,
        code: str,
        test_results: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Analyze candidate code quality, Big-O complexity, and boilerplate risk."""
        if not (code or "").strip():
            return None
        try:
            passed_cnt = sum(1 for t in test_results if t.get("passed"))
            prompt = json.dumps({
                "question": question_text[:1000],
                "language": language,
                "tests_passed": f"{passed_cnt}/{len(test_results)}",
                "code": code[:6000],
            })
            system = (
                "You are a senior software engineer reviewing candidate assessment code.\n"
                "Respond ONLY with valid JSON:\n"
                '{"time_complexity":"O(...)","space_complexity":"O(...)","quality_score":8,"feedback":"concise 1-2 sentence review","boilerplate_risk":"low | medium | high"}'
            )
            res = await self.ai_agents.ai.generate_json(prompt=prompt, system_prompt=system)
            return res if isinstance(res, dict) else None
        except Exception as exc:
            logger.warning("AI code quality review failed (non-blocking): %s", exc)
            return None

    async def suggest_manual_grades(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """Draft suggested scores and feedback for written and file_upload answers."""
        questions = (result.get("assessment") or {}).get("questions") or []
        answers = result.get("answers") or {}
        if isinstance(answers, str):
            try:
                answers = json.loads(answers)
            except Exception:
                answers = {}

        review_items = []
        for idx, q in enumerate(questions):
            qt = (q.get("question_type") or "").lower()
            if qt not in ("written", "file_upload"):
                continue
            qid = str(q.get("id") if q.get("id") is not None else idx)
            ans = answers.get(qid) or answers.get(q.get("id")) or answers.get(str(idx)) or ""
            extracted = ""
            if qt == "file_upload" and isinstance(ans, dict):
                extracted = _safe_extract_upload_preview(ans.get("file_url", ""))
            elif qt == "file_upload" and isinstance(ans, str):
                extracted = _safe_extract_upload_preview(ans)
            review_items.append({
                "question_id": qid,
                "question_type": qt,
                "question_text": q.get("question_text", ""),
                "model_answer": q.get("model_answer", ""),
                "max_marks": float(q.get("marks") or 1.0),
                "candidate_answer": ans if not extracted else f"[Uploaded file text excerpt]:\n{extracted}",
            })

        if not review_items:
            return {"suggested_scores": {}, "summary_note": "No written or file-upload questions require manual review."}

        system = (
            "You are an expert HR/technical assessment grading copilot.\n"
            "Evaluate each subjective/file-upload response against its question and rubric.\n"
            "Respond ONLY with valid JSON:\n"
            '{"suggested_scores":{"<question_id>":{"score":0.0,"feedback":"..."}},"summary_note":"concise reviewer summary"}'
        )
        res = await self.ai_agents.ai.generate_json(
            prompt=json.dumps({"items": review_items}, default=str),
            system_prompt=system,
        )
        return res if isinstance(res, dict) else {"suggested_scores": {}, "summary_note": ""}

    async def draft_query_response(self, query_row: Dict[str, Any], result_row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Draft an evidence-backed HR response to a candidate's query or appeal."""
        payload = {
            "query": {
                "subject": query_row.get("subject"),
                "message": query_row.get("message"),
                "assessment_title": query_row.get("assessment_title"),
                "candidate_name": query_row.get("candidate_name"),
            },
            "result": {
                "score": (result_row or {}).get("score"),
                "pass_status": (result_row or {}).get("pass_status"),
                "is_malpractice": (result_row or {}).get("is_malpractice"),
                "feedback": (result_row or {}).get("feedback"),
                "scores_per_question": (result_row or {}).get("scores_per_question"),
            },
        }
        system = (
            "You are an HR assessment coordinator drafting a fair, transparent, professional reply to a candidate dispute.\n"
            "Base your explanation strictly on the recorded scores and feedback.\n"
            'Respond ONLY with valid JSON: {"draft_response":"...","recommended_status":"resolved | open"}'
        )
        res = await self.ai_agents.ai.generate_json(prompt=json.dumps(payload, default=str), system_prompt=system)
        return res if isinstance(res, dict) else {"draft_response": "", "recommended_status": "open"}

    async def summarize_proctoring_risk(self, result_row: Dict[str, Any]) -> Dict[str, Any]:
        """Summarize proctoring flags and session metadata into a concise integrity risk brief."""
        flags = result_row.get("flags") or []
        compact_events = []
        screenshots_count = 0
        audio_count = 0
        for f in flags:
            ft = f.get("flag_type")
            if ft == "screenshot":
                screenshots_count += 1
                continue
            if ft == "audio_snippet":
                audio_count += 1
                continue
            details = f.get("details")
            if isinstance(details, str) and details.strip().startswith("{"):
                try:
                    details = json.loads(details)
                except Exception:
                    pass
            compact_events.append({
                "type": ft,
                "violation": details.get("violation") if isinstance(details, dict) else details,
                "timestamp": str(f.get("created_at") or ""),
            })

        payload = {
            "is_malpractice": bool(result_row.get("is_malpractice")),
            "time_taken_seconds": result_row.get("time_taken_seconds"),
            "screenshots_captured": screenshots_count,
            "audio_clips_captured": audio_count,
            "violation_events": compact_events[:40],
        }
        system = (
            "You are an online exam proctoring auditor.\n"
            "Summarize the candidate's session integrity concisely.\n"
            'Respond ONLY with valid JSON: {"risk_level":"low | medium | high","summary":"1-2 sentence integrity brief","key_findings":["..."]}'
        )
        res = await self.ai_agents.ai.generate_json(prompt=json.dumps(payload, default=str), system_prompt=system)
        return res if isinstance(res, dict) else {"risk_level": "low", "summary": "No summary available.", "key_findings": []}

    async def summarize_candidate_readiness(self, user_results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Generate a Hiring Manager readiness summary from a candidate's Verify assessment history."""
        compact = [
            {
                "title": r.get("title") or r.get("assessment_title"),
                "score": r.get("score"),
                "pass_status": r.get("pass_status"),
                "is_malpractice": r.get("is_malpractice"),
                "submitted_at": str(r.get("submitted_at") or ""),
            }
            for r in (user_results or [])[:10]
        ]
        if not compact:
            return {
                "readiness_level": "unknown",
                "summary": "No assessment submissions recorded yet.",
                "strengths": [],
                "risk_areas": [],
                "recommended_next_step": "Assign a role-relevant assessment first.",
            }
        system = (
            "You are a hiring intelligence assistant summarizing a candidate's Assessment Central performance for a hiring manager.\n"
            'Respond ONLY with valid JSON: {"readiness_level":"strong | moderate | needs_review","summary":"2-sentence overview","strengths":["..."],"risk_areas":["..."],"recommended_next_step":"..."}'
        )
        res = await self.ai_agents.ai.generate_json(prompt=json.dumps({"results": compact}, default=str), system_prompt=system)
        return res if isinstance(res, dict) else {"readiness_level": "moderate", "summary": "", "strengths": [], "risk_areas": [], "recommended_next_step": ""}
