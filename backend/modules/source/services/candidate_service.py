import os
import re
import time
import asyncio
import uuid
import math
import logging
import json
import mimetypes
from typing import List, Dict, Any, Optional, Union
from datetime import datetime
import threading
from backend.modules.source.repositories.candidate_repo import CandidateRepository
from backend.modules.source.repositories.skill_repo import SkillRepository
from backend.modules.source.repositories.ai_score_repo import AIScoreRepository
from backend.modules.source.services.ats_engine import calculate_role_fit, compute_resume_ats_score, normalise_required_skills
from backend.common.services.ai.agents import AIAgents
from backend.common.utils.name_utils import split_full_name, join_name_parts

logger = logging.getLogger(__name__)

# Global registry of paused/cancelled jobs to immediately halt running worker threads
_INACTIVE_JOB_IDS = set()
_INACTIVE_JOBS_LOCK = threading.Lock()

# In-memory TTL cache for folder summaries and tag aggregate counts (tenant-scoped)
_CACHE_TTL = 30.0  # 30 seconds TTL
_folders_cache: Dict[str, Any] = {}
_tags_cache: Dict[str, Any] = {}

def invalidate_candidate_caches(tenant_id: Optional[str] = None):
    if tenant_id:
        _folders_cache.pop(tenant_id, None)
        _tags_cache.pop(tenant_id, None)
    else:
        _folders_cache.clear()
        _tags_cache.clear()

def is_job_active(job_id: int) -> bool:
    with _INACTIVE_JOBS_LOCK:
        return job_id not in _INACTIVE_JOB_IDS

class CandidateSearchResult(tuple):
    def __new__(cls, candidates, total_count, query_breakdown=None):
        return super(CandidateSearchResult, cls).__new__(cls, (candidates, total_count))
    def __init__(self, candidates, total_count, query_breakdown=None):
        self.candidates = candidates
        self.total_count = total_count
        self.query_breakdown = query_breakdown or {}

class CandidateService:
    def __init__(self, tenant_id: str = 'public'):
        self.tenant_id = tenant_id
        self.repo = CandidateRepository(tenant_id=tenant_id)
        self.skill_repo = SkillRepository(tenant_id=tenant_id)
        self.ai_score_repo = AIScoreRepository(tenant_id=tenant_id)
        self.ai_agents = AIAgents(tenant_id=self.tenant_id)
        
        # Define upload directory
        self.BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
        self.UPLOAD_DIR = os.path.join(self.BASE_DIR, "data", self.tenant_id, "source", "resumes")
        os.makedirs(self.UPLOAD_DIR, exist_ok=True)

    def get_repository_folders(self) -> List[Dict[str, Any]]:
        now = time.time()
        cached = _folders_cache.get(self.tenant_id)
        if cached and (now - cached[0]) < _CACHE_TTL:
            return cached[1]
        data = self.repo.get_repository_folders()
        _folders_cache[self.tenant_id] = (now, data)
        return data

    def create_subfolder(self, name: str, month_year: str, job_role_id: Optional[int] = None) -> Dict[str, Any]:
        result = self.repo.create_subfolder(name, month_year, job_role_id)
        invalidate_candidate_caches(self.tenant_id)
        return result

    def get_subfolders_for_month(self, month_year: str) -> List[Dict[str, Any]]:
        return self.repo.get_subfolders_for_month(month_year)

    def get_all_subfolders(self) -> List[Dict[str, Any]]:
        return self.repo.get_all_subfolders()

    def delete_subfolder(self, folder_id: int) -> bool:
        result = self.repo.delete_subfolder(folder_id)
        invalidate_candidate_caches(self.tenant_id)
        return result

    def bulk_tag_candidates(self, candidate_ids: List[int], tags: Optional[List[str]] = None, action: str = "add", manual_tags: Optional[List[str]] = None) -> int:
        invalidate_candidate_caches(self.tenant_id)
        if action == "clear":
            count = 0
            for cid in candidate_ids:
                self.repo.set_candidate_tags(cid, tags=[], manual_tags=[])
                count += 1
            return count

        count = 0
        if tags is not None and len(tags) > 0:
            if action == "add":
                count = max(count, self.repo.add_candidate_tags(candidate_ids, tags, tag_column='tags'))
            elif action == "remove":
                count = max(count, self.repo.remove_candidate_tags(candidate_ids, tags, tag_column='tags'))
            elif action == "set":
                for cid in candidate_ids:
                    self.repo.set_candidate_tags(cid, tags=tags)
                    count += 1
        if manual_tags is not None and len(manual_tags) > 0:
            if action == "add":
                count = max(count, self.repo.add_candidate_tags(candidate_ids, manual_tags, tag_column='manual_tags'))
            elif action == "remove":
                count = max(count, self.repo.remove_candidate_tags(candidate_ids, manual_tags, tag_column='manual_tags'))
            elif action == "set":
                for cid in candidate_ids:
                    self.repo.set_candidate_tags(cid, manual_tags=manual_tags)
                    count += 1
        return count

    def update_candidate_tags(self, candidate_id: int, tags: Optional[List[str]] = None, manual_tags: Optional[List[str]] = None) -> Dict[str, Any]:
        invalidate_candidate_caches(self.tenant_id)
        return self.repo.set_candidate_tags(candidate_id, tags=tags, manual_tags=manual_tags)

    def get_all_tags(self) -> Dict[str, Any]:
        now = time.time()
        cached = _tags_cache.get(self.tenant_id)
        if cached and (now - cached[0]) < _CACHE_TTL:
            return cached[1]
        data = self.repo.get_all_tags()
        _tags_cache[self.tenant_id] = (now, data)
        return data

    def move_candidates(self, candidate_ids: List[int], target_month: Optional[str] = None, target_folder_id: Optional[int] = None) -> int:
        result = self.repo.move_candidates(candidate_ids, target_month, target_folder_id)
        invalidate_candidate_caches(self.tenant_id)
        return result

    @staticmethod
    def _normalize_and_merge_skills(ai_skills: Any, pre_skills: Optional[List[str]] = None) -> List[str]:
        """
        Merge AI extracted skills with deterministic pre-extracted skills.
        Splits slashes (e.g., 'Agile/Scrum' -> 'Agile', 'Scrum', 'Agile/Scrum'),
        normalizes whitespace, strips noise/conjunctions/prose fragments,
        and deduplicates case-insensitively while preserving original casing.
        """
        from backend.common.services.ai.base import _clean_and_validate_skill

        extracted = []
        if isinstance(ai_skills, list):
            for s in ai_skills:
                if isinstance(s, dict):
                    name = s.get("n") or s.get("name") or s.get("skill")
                    if name:
                        extracted.append(str(name).strip())
                elif isinstance(s, str) and s.strip():
                    extracted.append(s.strip())
        elif isinstance(ai_skills, str):
            extracted.extend([p.strip() for p in ai_skills.split(",") if p.strip()])

        if pre_skills and isinstance(pre_skills, list):
            for ps in pre_skills:
                if isinstance(ps, str) and ps.strip():
                    extracted.append(ps.strip())

        seen_lower = set()
        final_skills = []

        for item in extracted:
            candidates_to_add = [item]
            if "/" in item and not item.lower().startswith("http"):
                slash_parts = [p.strip() for p in item.split("/") if len(p.strip()) >= 2]
                if len(slash_parts) >= 2 and all(len(p.split()) == 1 for p in slash_parts):
                    candidates_to_add.extend(slash_parts)

            for cand in candidates_to_add:
                cleaned = _clean_and_validate_skill(cand)
                if not cleaned:
                    continue
                k = cleaned.lower()
                if k not in seen_lower:
                    seen_lower.add(k)
                    final_skills.append(cleaned)

        return final_skills

    async def process_and_save_resume(self, file_content: bytes, filename: str, override_date: Optional[str] = None, folder_id: Optional[int] = None, tags: Optional[List[str]] = None, manual_tags: Optional[List[str]] = None, careers_form=None) -> Dict[str, Any]:
        """
        Orchestrates resume upload, text extraction, AI parsing, and database saving.
        """
        import tempfile
        import asyncio
        import os
        from backend.common.services.storage_service import save_file_content
        import mimetypes

        # 1. Save to Temporary File for Text Extraction
        ext = os.path.splitext(filename)[1].lower()
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(file_content)
            tmp_path = tmp.name

        try:
            # 2. Extract Text
            extracted_text = await asyncio.to_thread(self._extract_text, tmp_path, ext)
            if not extracted_text.strip():
                raise ValueError("Could not extract any text from the file.")
        finally:
            import os
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        # 3. Save File Permanently (S3 or Local)
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        orig_base = os.path.splitext(os.path.basename(filename or "resume"))[0]
        safe_orig = re.sub(r'[^\w\s-]', '', orig_base).strip() or "resume"
        safe_orig = re.sub(r'\s+', '_', safe_orig)[:60]
        file_id = uuid.uuid4().hex[:8]
        save_filename = f"{file_id}_{safe_orig}{ext}"
        
        final_file_path = await asyncio.to_thread(save_file_content,
            content=file_content,
            filename=save_filename,
            content_type=content_type,
            tenant_id=self.tenant_id,
            module_name="source",
            data_type="resumes"
        ) or tmp_path

        # 4. Pre-extract fields deterministically (email, phone, urls, experience, skills)
        pre = self.ai_agents.ai.pre_extract_resume(extracted_text)

        # 5. Parse with AI Engine (Using advanced AIAgents)
        ai_result = await self.ai_agents.parse_resume(extracted_text[:50000]) or {}
        name = ai_result.get("n") or ai_result.get("name")
        
        # MODIFIED: Use fallback instead of raising error if AI can't parse
        if not ai_result or not name:
            # Use filename to infer name as fallback
            inferred_name = self._extract_name_from_filename(filename)
            name = inferred_name or "Unknown Candidate"
            # Ensure ai_result is at least an empty dict for later processing
            if not ai_result:
                ai_result = {}
            # Set the name in ai_result to prevent further issues
            ai_result["n"] = name
            ai_result["name"] = name
            logger.warning(f"AI could not parse useful data from resume, using fallback name: {name}")

        # Post-inject pre-extracted fields if the LLM skipped them
        for field, value in pre.items():
            if value:
                mapping = {"email": "e", "phone": "p", "linkedin_url": "ln", "portfolio_url": "pt", "experience_years_total": "x"}
                short_key = mapping.get(field)
                if short_key and not ai_result.get(short_key):
                    ai_result[short_key] = value

        # 6. Create or Update Candidate Record
        email = ai_result.get("e") or ai_result.get("email")
        if not email:
            email = f"unknown_{uuid.uuid4().hex[:8]}@phygitron.local"
            
        # Extract ALL skills from AI result into primary_skills, merged with pre-extracted skills
        raw_sk = ai_result.get("sk") or ai_result.get("skills") or ai_result.get("p_sk") or ai_result.get("primary_skills", [])
        primary_skills = self._normalize_and_merge_skills(raw_sk, pre.get("skills", []))
        secondary_skills = []

        # Map experience from restructured format
        raw_experience = ai_result.get("exp") or ai_result.get("experience", [])
        experience = []
        for exp in raw_experience:
            if isinstance(exp, dict):
                experience.append({
                    "company": exp.get("c") or exp.get("company", ""),
                    "designation": exp.get("r") or exp.get("designation") or exp.get("role", ""),
                    "start_date": exp.get("s") or exp.get("start_date", ""),
                    "end_date": exp.get("e") or exp.get("end_date", ""),
                    "is_current": exp.get("is_current") or (exp.get("e") == "Present" or exp.get("end_date") == "Present"),
                    "description": exp.get("d") or exp.get("description", "")
                })
            else:
                experience.append(exp)

        # Map education from restructured format, with deterministic local degree fallback
        raw_education = ai_result.get("edu") or ai_result.get("education", [])
        education = []
        for edu in raw_education:
            if isinstance(edu, dict):
                education.append({
                    "degree": edu.get("d") or edu.get("degree", ""),
                    "institution": edu.get("c") or edu.get("institution") or edu.get("college", ""),
                    "start_date": edu.get("s") or edu.get("start_date", ""),
                    "end_date": edu.get("e") or edu.get("end_date", ""),
                    "field_of_study": edu.get("field_of_study", "")
                })
            else:
                education.append(edu)
        if not education and extracted_text:
            from backend.modules.source.services.education_filters import extract_education_from_text
            education = extract_education_from_text(extracted_text)

        # Map certifications from restructured format
        raw_certifications = ai_result.get("cert") or ai_result.get("certifications", [])
        certifications = []
        for cert in raw_certifications:
            if isinstance(cert, dict):
                certifications.append({
                    "name": cert.get("n") or cert.get("name", ""),
                    "issuer": cert.get("i") or cert.get("issuer", ""),
                    "year": int(cert.get("y") or cert.get("year") or 0)
                })
            else:
                certifications.append(cert)

        first_name, middle_name, last_name = split_full_name(name or "Unknown Candidate")
        
        parsed_override_date = None
        if override_date:
            try:
                # expecting YYYY-MM
                if len(override_date) == 7 and '-' in override_date:
                    y, m = override_date.split('-')
                    parsed_override_date = f"{y}-{m}-01 12:00:00"
            except Exception:
                pass

        candidate_data = {
            "full_name": name or "Unknown Candidate",
            "first_name": first_name,
            "middle_name": middle_name or None,
            "last_name": last_name,
            "email": email,
            "phone": ai_result.get("p") or ai_result.get("phone"),
            "location": ai_result.get("l") or ai_result.get("location"),
            "total_experience_years": ai_result.get("x") or ai_result.get("experience_years_total") or 0,
            "current_designation": ai_result.get("d") or ai_result.get("current_designation"),
            "linkedin_url": ai_result.get("ln") or ai_result.get("linkedin_url"),
            "portfolio_url": ai_result.get("pt") or ai_result.get("portfolio_url"),
            "ai_summary": ai_result.get("s") or ai_result.get("ai_summary"),
            "certifications": certifications,
            "resume_path": final_file_path,
            "source": "AI Resume Parse",
            "status": "New",
            "primary_skills": primary_skills,
            "secondary_skills": secondary_skills,
            "tags": tags or [],
            "manual_tags": manual_tags or [],
            "experience": experience,
            "education": education,
            "folder_id": folder_id,
            "created_at": parsed_override_date
        }
        
        if careers_form:
            candidate_data.update(careers_form)
            candidate_data["intake_source"] = "Careers"
        # We only try to upsert if we actually had a valid email from the AI.
        # If it's a generated unknown email, we force a new record so we don't accidentally overwrite.
        existing = None
        if "unknown_" not in candidate_data["email"]:
            existing = await asyncio.to_thread(self.repo.get_candidate_by_email, candidate_data["email"])
            
        if existing and careers_form:
            raise ValueError("An application with this email already exists. Contact recruitment to update your details.")
        if existing:
            # Update existing candidate with freshly parsed data instead of failing
            candidate_id = existing["id"]
            existing_tags = existing.get("tags") or []
            new_tags = tags or []
            seen_lower = set()
            merged_tags = []
            for t in existing_tags + new_tags:
                if t and t.strip() and t.strip().lower() not in seen_lower:
                    seen_lower.add(t.strip().lower())
                    merged_tags.append(t.strip())
            candidate_data["tags"] = merged_tags

            existing_man = existing.get("manual_tags") or []
            new_man = manual_tags or []
            seen_m_lower = set()
            merged_man = []
            for t in existing_man + new_man:
                if t and t.strip() and t.strip().lower() not in seen_m_lower:
                    seen_m_lower.add(t.strip().lower())
                    merged_man.append(t.strip())
            candidate_data["manual_tags"] = merged_man
            await asyncio.to_thread(self.repo.update_candidate, candidate_id, candidate_data)
            await asyncio.to_thread(self.repo.log_activity, candidate_id, 'System', 'profile_updated', 'Profile updated via resume re-upload')
        else:
            candidate_id = await asyncio.to_thread(self.repo.create_candidate, candidate_data)
            await asyncio.to_thread(self.repo.log_activity, candidate_id, 'System', 'profile_created', 'Profile created and parsed via AI')

        # Generate True Semantic Search vector embedding (non-blocking / safe)
        try:
            from backend.modules.source.services.candidate_embedding_service import embed_and_save_candidate
            await asyncio.to_thread(embed_and_save_candidate, candidate_id, self.tenant_id)
        except Exception as _emb_err:
            logger.warning(f"Semantic embedding generation failed for candidate {candidate_id}: {_emb_err}")

        # 6. Process Confidence Signals
        confidence_signals = ai_result.get("cs") or ai_result.get("confidence_signals", [])
        if confidence_signals:
            import json
            await asyncio.to_thread(self.ai_score_repo.create_ai_score, {
                "entity_type": "candidate",
                "entity_id": candidate_id,
                "job_role_id": None,
                "score_type": "confidence_signals",
                "score": 0,
                "reasoning": json.dumps(confidence_signals)
            })

        return {
            "candidate_id": candidate_id,
            "parsed_data": ai_result
        }


    @staticmethod
    def _is_legible_text(text: str) -> bool:
        """Check if extracted text contains real readable content vs. corrupted font glyphs/binary noise."""
        if not text or len(text.strip()) < 20:
            return False
        clean = text.strip()
        alnum_count = sum(1 for c in clean if c.isalnum())
        total_len = len(clean)
        # Readable resumes have a high ratio of alphanumeric characters. If < 25%, it's garbled glyphs.
        if alnum_count / total_len < 0.25:
            return False
        # Check for excessive unmapped Windows-1252 glyphs or control characters
        garbled_glyphs = sum(1 for c in clean if '\x80' <= c <= '\x9f' or c in '€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ\x00\x0c\xad\xa0')
        if garbled_glyphs / max(alnum_count, 1) > 0.4:
            return False
        return True

    def _extract_text_via_gemini_vision(self, file_path: str) -> str:
        """Fallback OCR using Gemini Vision when local PDF font encodings are garbled/missing or document is scanned."""
        try:
            with open(file_path, "rb") as f:
                pdf_bytes = f.read()
            if not pdf_bytes:
                return ""

            from google.genai import types
            ai_service = self.ai_agents.ai
            key = ai_service.gemini_api_key or ai_service._gemini_pool.current()
            client = ai_service._get_gemini_client(key) if key else None
            if not client:
                return ""

            prompt = (
                "You are an expert OCR and document transcription system. "
                "Transcribe all text from this resume document verbatim. "
                "Preserve all names, contact info, headings, sections, job titles, companies, dates, education, and skills. "
                "Output plain readable text only."
            )
            response = client.models.generate_content(
                model=ai_service.gemini_model,
                contents=[
                    types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
                    prompt
                ]
            )
            return (response.text or "").strip()
        except Exception as e:
            logger.warning(f"Gemini vision OCR extraction failed for {file_path}: {e}")
            return ""

    def _extract_text(self, file_path: str, ext: str) -> str:
        """Extract plain text from a resume file. Always returns a clean string safe for DB storage."""
        extracted_text = ""
        try:
            if ext == ".pdf":
                import fitz
                try:
                    fitz.TOOLS.mupdf_display_errors(False)
                    fitz.TOOLS.mupdf_display_warnings(False)
                except Exception:
                    pass
                try:
                    with fitz.open(file_path) as pdf:
                        for page in pdf:
                            extracted_text += page.get_text() + "\n"
                except Exception as pdf_err:
                    logger.warning(f"PyMuPDF failed to parse {file_path}: {pdf_err}. Trying pdfplumber...")
                    extracted_text = ""
                
                # Check if extracted text is legible; if not, try pdfplumber
                if not self._is_legible_text(extracted_text):
                    try:
                        import pdfplumber
                        with pdfplumber.open(file_path) as pdf:
                            pl_text = ""
                            for page in pdf.pages:
                                pl_text += (page.extract_text() or "") + "\n"
                            if self._is_legible_text(pl_text):
                                extracted_text = pl_text
                    except Exception as pl_err:
                        logger.warning(f"pdfplumber fallback failed for {file_path}: {pl_err}")

                # If text is STILL not legible or empty (e.g. Canva/Illustrator custom fonts, broken ToUnicode CMap, or scanned PDF),
                # use Gemini Vision OCR to transcribe the visual document.
                if not self._is_legible_text(extracted_text):
                    print(f"[TextExtract] PDF {os.path.basename(file_path)} has unreadable/corrupted font encoding or is scanned. Transcribing with Gemini Vision OCR...", flush=True)
                    ocr_text = self._extract_text_via_gemini_vision(file_path)
                    if self._is_legible_text(ocr_text):
                        extracted_text = ocr_text
            elif ext == ".txt":
                try:
                    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                        extracted_text = f.read()
                except Exception as e:
                    logger.warning(f"TXT read failed for {file_path}: {e}")
            elif ext in (".docx", ".doc"):
                try:
                    extracted_text = self._extract_docx_data(file_path)
                except Exception as e:
                    # Common case: Naukri exports HTML files but names them .doc
                    try:
                        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        
                        # Binary .doc files contain random bytes that can accidentally match "<html" or "<table"
                        # in OLE metadata/headers. We check only the first 1024 characters to be safe.
                        content_lower_prefix = content[:1024].lower()
                        if "<html" in content_lower_prefix or "<table" in content_lower_prefix:
                            from bs4 import BeautifulSoup
                            soup = BeautifulSoup(content, "html.parser")
                            # Strip scripts and styles to avoid code extraction
                            for s in soup(["script", "style"]):
                                s.decompose()
                            extracted_text = soup.get_text(separator="\n", strip=True)
                        else:
                            # If it's a binary .doc and not HTML, try using system tools
                            import subprocess
                            import shutil
                            
                            cmd = None
                            if shutil.which("antiword"):
                                cmd = ["antiword", file_path]
                            elif shutil.which("catdoc"):
                                cmd = ["catdoc", file_path]
                            elif shutil.which("textutil"):
                                cmd = ["textutil", "-convert", "txt", "-stdout", file_path]
                                
                            if cmd:
                                result = subprocess.run(
                                    cmd, 
                                    capture_output=True, 
                                    timeout=20,
                                    text=True
                                )
                                if result.returncode == 0 and result.stdout.strip():
                                    extracted_text = result.stdout
                                else:
                                    logger.warning(f"System extraction tool failed for {file_path}")
                                    extracted_text = ""
                            else:
                                logger.warning(f"DOC extraction failed. Please install 'antiword' or 'catdoc' on your production server to parse legacy .doc files: {file_path}")
                                extracted_text = ""
                    except Exception as fallback_err:
                        logger.warning(f"DOCX/HTML extraction failed for {file_path}: {fallback_err} (Original error: {e})")
                        extracted_text = ""
        except Exception as e:
            logger.error(f"Text extraction failed for {file_path}: {e}")
            extracted_text = ""

        # Sanitize: strip NUL bytes and other control chars PostgreSQL rejects
        return self._sanitize_text(extracted_text)

    def _extract_docx_data(self, file_path: str) -> str:
        """Extracts text from paragraphs, tables, headers, footers, and textboxes inside a DOCX file."""
        from docx import Document
        doc = Document(file_path)
        full_text = []

        def extract_from_block(block):
            if not block: return
            
            # Paragraphs
            for p in getattr(block, 'paragraphs', []):
                if p.text.strip():
                    full_text.append(p.text.strip())
                    
            # Tables
            for t in getattr(block, 'tables', []):
                for row in t.rows:
                    row_text = []
                    for cell in row.cells:
                        cell_paragraphs = [p.text.strip() for p in cell.paragraphs if p.text.strip()]
                        if cell_paragraphs:
                            row_text.append(" | ".join(cell_paragraphs))
                    if row_text:
                        full_text.append(" | ".join(row_text))
                        
            # Textboxes (often used in fancy resume headers/footers)
            try:
                if hasattr(block, 'element') and block.element is not None:
                    for txbx in block.element.xpath('.//w:txbxContent'):
                        for p_elem in txbx.xpath('.//w:p'):
                            p_text = p_elem.text
                            if not p_text:
                                p_text = "".join([t.text for t in p_elem.xpath('.//w:t') if t.text])
                            if p_text.strip():
                                full_text.append(p_text.strip())
            except Exception as e:
                pass

        # 1. Extract from headers
        try:
            for section in doc.sections:
                extract_from_block(getattr(section, 'header', None))
                extract_from_block(getattr(section, 'first_page_header', None))
                extract_from_block(getattr(section, 'even_page_header', None))
        except Exception as e:
            logger.debug(f"Header extraction skipped: {e}")

        # 2 & 3 & 4. Extract from main body paragraphs, tables, and text boxes
        extract_from_block(doc)

        # 5. Extract from footers
        try:
            for section in doc.sections:
                extract_from_block(getattr(section, 'footer', None))
                extract_from_block(getattr(section, 'first_page_footer', None))
                extract_from_block(getattr(section, 'even_page_footer', None))
        except Exception as e:
            logger.debug(f"Footer extraction skipped: {e}")

        return "\n".join(full_text)

    @staticmethod
    def _sanitize_text(text: str) -> str:
        """Remove NUL bytes and non-UTF8-safe characters before storing in PostgreSQL."""
        if not text:
            return ""
        # Remove NUL bytes (PostgreSQL TEXT columns reject \x00 entirely)
        text = text.replace('\x00', '')
        # Replace other non-printable control chars (except tab, newline, carriage return)
        import re
        text = re.sub(r'[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)
        
        # Compress whitespace to save LLM tokens and improve parsing
        # 1. Replace multiple spaces/tabs with a single space
        text = re.sub(r'[ \t]+', ' ', text)
        # 2. Replace multiple newlines (with optional spaces between) with a single newline
        text = re.sub(r'\n\s*\n', '\n', text)
        
        return text.strip()

    def _extract_name_from_filename(self, filename: str) -> str:
        """Fallback to extract candidate name from file name if LLM couldn't find it."""
        import re
        if not filename:
            return ""
        # Remove extension
        name = os.path.splitext(filename)[0]
        # Remove Naukri_ prefix (case insensitive)
        name = re.sub(r'^naukri_', '', name, flags=re.I)
        # Remove bracketed experience e.g. [3y_8m]
        name = re.sub(r'\[.*?\]', '', name)
        # Remove common trailing terms like _SOC, _Resume, _CV, etc.
        name = re.sub(r'[-_](?:soc|resume|cv|new|latest|updated|profile|docs?)\b', '', name, flags=re.I)
        name = re.sub(r'\b(?:soc|resume|cv|new|latest|updated|profile|docs?)\b', '', name, flags=re.I)
        # Replace punctuation/spacing characters with spaces
        name = re.sub(r'[-_\.]', ' ', name)
        # Clean double spaces
        name = re.sub(r'\s+', ' ', name).strip()
        # Handle CamelCase: split words
        name = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', name)
        name = re.sub(r'\s+', ' ', name).strip()
        # Title case capitalization
        return name.title()

    def get_all_candidates(self, page: int = 1, page_size: int = 20) -> Dict[str, Any]:
        candidates = self.repo.get_all_candidates(page=page, page_size=page_size)
        total = self.repo.get_candidates_count()
        return {
            "candidates": candidates,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": math.ceil(total / page_size) if page_size > 0 else 0
        }

    def get_candidate(self, candidate_id: int) -> Optional[Dict[str, Any]]:
        return self.repo.get_candidate_by_id(candidate_id)

    def update_status(self, candidate_id: int, new_status: str, role_id: Optional[int] = None) -> bool:
        return self.repo.update_candidate_status(candidate_id, new_status, role_id=role_id)

    def add_note(self, candidate_id: int, author_name: str, content: str) -> Dict[str, Any]:
        return self.repo.add_candidate_note(candidate_id, author_name, content)

    def create_manual_candidate(self, data: Dict[str, Any], actor_name: str) -> int:
        data['full_name'] = join_name_parts(data.get('first_name'), data.get('middle_name'), data.get('last_name'))
        candidate_id = self.repo.create_candidate(data)
        self.repo.log_activity(candidate_id, actor_name, "profile_created", "Manual candidate entry")
        try:
            from backend.modules.source.services.candidate_embedding_service import embed_and_save_candidate
            embed_and_save_candidate(candidate_id, self.tenant_id)
        except Exception as _emb_err:
            logger.warning(f"Semantic embedding generation failed for manual candidate {candidate_id}: {_emb_err}")
        invalidate_candidate_caches(self.tenant_id)
        return candidate_id

    def delete_candidate(self, candidate_id: int) -> bool:
        result = self.repo.delete_candidate(candidate_id)
        invalidate_candidate_caches(self.tenant_id)
        return result

    def bulk_delete_candidates(self, candidate_ids: List[int]) -> int:
        count = self.repo.bulk_delete_candidates(candidate_ids)
        invalidate_candidate_caches(self.tenant_id)
        return count

    def revert_employee(self, employee_id: int) -> bool:
        return self.repo.revert_employee(employee_id)

    @staticmethod
    def _parse_skill_list(skills: Any) -> List[str]:
        if not skills:
            return []
        import json
        if isinstance(skills, str):
            try:
                parsed = json.loads(skills)
                if isinstance(parsed, list):
                    return [str(s) for s in parsed]
                return [skills]
            except Exception:
                if "," in skills:
                    return [s.strip() for s in skills.split(",") if s.strip()]
                return [skills]
        if isinstance(skills, list):
            return [str(s) for s in skills]
        return []


    # ── New Business Logic ───────────────────────────────────────────────────

    def search_candidates(
        self,
        pool: Optional[str] = None,
        location: Optional[str] = None,
        min_exp: Optional[float] = None,
        exp_range: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: str = "newest",
        role_id: Optional[int] = None,
        upload_time: Optional[Union[str, List[str]]] = None,
        folder_id: Optional[Union[int, str, List[Union[int, str]]]] = None,
        tag: Optional[str] = None,
        tags: Optional[List[str]] = None,
        manual_tag: Optional[str] = None,
        manual_tags: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0, education=None, exp_ranges=None, uploaded_from=None, uploaded_until=None, intake_sources=None,
        upload_years=None, upload_months=None, upload_days=None
    ) -> tuple[List[Dict[str, Any]], int]:
        parsed_query = None
        if search and search.strip():
            from backend.modules.source.services.candidate_search_parser import parse_search_query_rule_based
            parsed_query = parse_search_query_rule_based(search.strip())

        candidates, total_count = self.repo.search_candidates(
            pool=pool, location=location, min_exp=min_exp, exp_range=exp_range,
            search=search, sort_by=sort_by, limit=limit, offset=offset, role_id=role_id, upload_time=upload_time,
            folder_id=folder_id, tag=tag, tags=tags, manual_tag=manual_tag, manual_tags=manual_tags, parsed_query=parsed_query, education=education, exp_ranges=exp_ranges, uploaded_from=uploaded_from, uploaded_until=uploaded_until, intake_sources=intake_sources,
            upload_years=upload_years, upload_months=upload_months, upload_days=upload_days
        )

        req_skills = []
        role_min_exp = 0
        role = None
        if role_id:
            from backend.modules.source.repositories.job_role_repo import JobRoleRepository
            role_repo = JobRoleRepository(tenant_id=self.tenant_id)
            role = role_repo.get_job_role_by_id(role_id)
            if role:
                req_skills = normalise_required_skills(
                    role.get("required_skills"),
                    title=role.get("title") or "",
                    description=role.get("description") or ""
                )
                role_min_exp = role.get("min_experience") or 0

        scoring_config = None
        expected_sig = None
        if role_id is not None:
            from backend.modules.source.services.source_settings_service import SourceSettingsService, scoring_signature
            scoring_config = SourceSettingsService(self.tenant_id).get_scoring_config()
            expected_sig = scoring_signature(scoring_config)

        for cand in candidates:
            cand["primary_skills"] = self._parse_skill_list(cand.get("primary_skills"))
            cand["secondary_skills"] = self._parse_skill_list(cand.get("secondary_skills"))
            cand["structured_skills"] = [{"name": s, "level": "expert"} for s in cand["primary_skills"]] + [{"name": s, "level": "intermediate"} for s in cand["secondary_skills"]]
            cand["skills"] = cand["primary_skills"] + cand["secondary_skills"]
            
            if role_id is not None:
                if cand.get("fit_score") is not None and cand.get("ats_detail_json"):
                    import json
                    try:
                        cand["ats_detail"] = json.loads(cand["ats_detail_json"])
                    except Exception:
                        cand["ats_detail"] = {}

                if (
                    not cand.get("ats_detail")
                    or cand["ats_detail"].get("score_version") != 4
                    or cand["ats_detail"].get("config_sig") != expected_sig
                ):
                    flat_skills = cand["structured_skills"]
                    fit = calculate_role_fit(
                        flat_skills,
                        req_skills,
                        exp_years=float(cand.get("total_experience_years") or 0),
                        min_exp=role_min_exp,
                        education_requirements=(role or {}).get("education_requirements"),
                        candidate_education=cand.get("education"),
                        scoring_config=scoring_config,
                    )
                    cand["fit_score"] = fit["score"]
                    cand["ats_detail"] = fit

                if cand.get("ats_detail"):
                    crit_tot = cand["ats_detail"].get("critical_total") or 0
                    crit_mat = cand["ats_detail"].get("critical_matched", 0)
                    if crit_tot > 0:
                        cand["ats_detail"]["critical_score"] = round((crit_mat / crit_tot) * 100.0, 1)

                    req_tot = cand["ats_detail"].get("required_total") or 0
                    req_mat = cand["ats_detail"].get("required_matched", 0)
                    if req_tot > 0:
                        cand["ats_detail"]["required_score"] = round((req_mat / req_tot) * 100.0, 1)

                    pref_tot = cand["ats_detail"].get("preferred_total") or 0
                    pref_mat = cand["ats_detail"].get("preferred_matched", 0)
                    if pref_tot > 0:
                        cand["ats_detail"]["preferred_score"] = round((pref_mat / pref_tot) * 100.0, 1)

                cand["critical_score"] = cand["ats_detail"].get("critical_score")
                cand["required_score"] = cand["ats_detail"].get("required_score")
                cand["preferred_score"] = cand["ats_detail"].get("preferred_score")
                cand["education_score"] = cand["ats_detail"].get("education_score")
                cand["experience_score"] = cand["ats_detail"].get("experience_score")
                cand["critical_matched"] = cand["ats_detail"].get("critical_matched", 0)
                cand["critical_total"] = cand["ats_detail"].get("critical_total", 0)
                cand["required_matched"] = cand["ats_detail"].get("required_matched", 0)
                cand["required_total"] = cand["ats_detail"].get("required_total", 0)
                cand["preferred_matched"] = cand["ats_detail"].get("preferred_matched", 0)
                cand["preferred_total"] = cand["ats_detail"].get("preferred_total", 0)
                # Hoist matched/missing skills — stored as "matched"/"missing" in reasoning JSON
                # or "matched_skills"/"missing_skills" when computed live
                cand["matched_skills"] = (
                    cand["ats_detail"].get("matched_skills")
                    or cand["ats_detail"].get("matched")
                    or []
                )
                cand["missing_skills"] = (
                    cand["ats_detail"].get("missing_skills")
                    or cand["ats_detail"].get("missing")
                    or []
                )
            else:
                cand["fit_score"] = compute_resume_ats_score(cand)
                cand["critical_score"] = None
                cand["required_score"] = None
                cand["preferred_score"] = None
                cand["education_score"] = None
                cand["experience_score"] = None

        # Only re-sort by ATS scores if the user explicitly chose an ATS score sort mode,
        # and not when performing an active semantic search.
        is_semantic_active = bool(search and search.strip() and sort_by in ("newest", "semantic", "relevance", None))
        if not is_semantic_active:
            if sort_by == "fit_score":
                candidates.sort(key=lambda c: c.get("fit_score") or 0, reverse=True)
            elif sort_by == "critical_score":
                candidates.sort(key=lambda c: c.get("critical_score") or 0, reverse=True)
            elif sort_by == "required_score":
                candidates.sort(key=lambda c: c.get("required_score") or 0, reverse=True)
            elif sort_by == "preferred_score":
                candidates.sort(key=lambda c: c.get("preferred_score") or 0, reverse=True)

        return CandidateSearchResult(candidates, total_count, query_breakdown=parsed_query)

    def get_active_candidates(self) -> List[Dict[str, Any]]:
        rows = self.repo.get_active_candidates()
        
        # Dynamically calculate fit score if missing or 0, just like directory search does
        for row in rows:
            role_id = row.get("job_role_id")
            if role_id and (not row.get("insights") or not row["insights"].get("final_score")):
                try:
                    primary = self._parse_skill_list(row.get("primary_skills"))
                    secondary = self._parse_skill_list(row.get("secondary_skills"))
                    flat_skills = [{"name": s, "level": "expert"} for s in primary] + [{"name": s, "level": "intermediate"} for s in secondary]
                    
                    from backend.modules.source.repositories.job_role_repo import JobRoleRepository
                    from backend.modules.source.services.ats_engine import normalise_required_skills, calculate_role_fit
                    
                    role_repo = JobRoleRepository(tenant_id=self.tenant_id)
                    role = role_repo.get_job_role_by_id(role_id)
                    
                    if role:
                        req_skills = normalise_required_skills(
                            role.get("required_skills"),
                            title=role.get("title") or "",
                            description=role.get("description") or ""
                        )
                        role_min_exp = role.get("min_experience") or 0
                        
                        fit = calculate_role_fit(
                            flat_skills,
                            req_skills,
                            exp_years=float(row.get("total_experience_years") or 0),
                            min_exp=role_min_exp, education_requirements=role.get("education_requirements"), candidate_education=(self.repo.get_candidate_by_id(row["id"]) or {}).get("education")
                        )
                        if "insights" not in row:
                            row["insights"] = {}
                        row["insights"]["final_score"] = fit["score"]
                except Exception as e:
                    logger.error(f"Failed to dynamically calculate fit score for candidate {row['id']}: {e}")
                    
        return rows

    def get_full_candidate_profile(self, candidate_id: int, role_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        cand = self.repo.get_candidate_by_id(candidate_id, role_id=role_id)
        if not cand:
            return None
            
        cand["primary_skills"] = self._parse_skill_list(cand.get("primary_skills"))
        cand["secondary_skills"] = self._parse_skill_list(cand.get("secondary_skills"))
        cand["structured_skills"] = [{"name": s, "level": "expert"} for s in cand["primary_skills"]] + [{"name": s, "level": "intermediate"} for s in cand["secondary_skills"]]
        cand["skills"] = cand["primary_skills"] + cand["secondary_skills"]
        cand["latest_offer"] = self.repo.get_candidate_latest_offer(candidate_id)
        cand["resume_ats_score"] = compute_resume_ats_score(cand)

        if role_id:
            from backend.modules.source.repositories.job_role_repo import JobRoleRepository
            role_repo = JobRoleRepository(tenant_id=self.tenant_id)
            role = role_repo.get_job_role_by_id(role_id)
            if role:
                req_skills = normalise_required_skills(
                    role.get("required_skills"),
                    title=role.get("title") or "",
                    description=role.get("description") or ""
                )
                flat_skills = cand["structured_skills"]
                cand["role_fit"] = calculate_role_fit(
                    flat_skills,
                    req_skills,
                    exp_years=float(cand.get("total_experience_years") or 0),
                    min_exp=role.get("min_experience") or 0, education_requirements=role.get("education_requirements"), candidate_education=cand.get("education")
                )
        return cand

    def update_candidate(self, candidate_id: int, data: Dict[str, Any], actor_name: str = "System") -> bool:
        # If any name part changed, recompute full_name using existing values for the rest
        if any(k in data for k in ('first_name', 'middle_name', 'last_name')):
            existing = self.repo.get_candidate_by_id(candidate_id) or {}
            first_name = data.get('first_name', existing.get('first_name'))
            middle_name = data.get('middle_name', existing.get('middle_name'))
            last_name = data.get('last_name', existing.get('last_name'))
            data['full_name'] = join_name_parts(first_name, middle_name, last_name)

        # 1. Update candidate record in DB
        success = self.repo.update_candidate(candidate_id, data)
        if not success:
            return False

        self.repo.log_activity(candidate_id, actor_name, 'profile_updated', 'Profile details manually updated')
        return True

    @staticmethod
    def _extract_folder_tags_from_path(path_str: str, common_root: Optional[str] = None) -> List[str]:
        parts = [p.strip() for p in path_str.replace("\\", "/").split("/") if p.strip()]
        if len(parts) <= 1:
            return []
        folder_parts = parts[:-1]
        if common_root and folder_parts and folder_parts[0] == common_root and len(folder_parts) > 1:
            folder_parts = folder_parts[1:]

        GENERIC_NAMES = {"resume", "resumes", "cv", "cvs", "candidate", "candidates", "files", "documents", "archive", "drive", "my drive", "export"}
        tags = []
        for f in folder_parts:
            clean = re.sub(r'[_]+', ' ', f).strip()
            if not clean:
                continue
            if clean.lower() in GENERIC_NAMES and len(folder_parts) > 1:
                continue
            if len(clean) > 80:
                clean = clean[:80].strip()
            if clean and clean.lower() not in {t.lower() for t in tags}:
                tags.append(clean)
        return tags

    def _ensure_job_roles_exist(self, tag_names: set):
        if not tag_names:
            return
        try:
            from backend.modules.source.repositories.job_role_repo import JobRoleRepository
            job_repo = JobRoleRepository(tenant_id=self.tenant_id)
            existing_roles = job_repo.get_all_job_roles()
            existing_titles_lower = {r["title"].strip().lower() for r in existing_roles if r.get("title")}

            created_any = False
            for tag_name in tag_names:
                if tag_name.lower() not in existing_titles_lower:
                    job_repo.create_job_role({
                        "title": tag_name,
                        "description": f"Role auto-created from folder '{tag_name}' during resume upload."
                    })
                    existing_titles_lower.add(tag_name.lower())
                    created_any = True
                    logger.info(f"[BulkUpload] Auto-created Job Role '{tag_name}' for tenant {self.tenant_id}")
            if created_any:
                invalidate_candidate_caches(self.tenant_id)
        except Exception as e:
            logger.error(f"[BulkUpload] Failed to auto-create job roles from folder tags: {e}")

    def _sync_process_files(self, job_id: int, files_data: List[tuple], job_dir: str, temp_dir: str = None):
        """Heavy I/O and CPU bound file extraction and hashing runs synchronously in a background thread."""
        allowed_exts = (".pdf", ".docx", ".doc", ".txt")
        import zipfile
        import shutil
        import hashlib
        import os
        import uuid
        import logging
        logger = logging.getLogger(__name__)

        self.repo.update_bulk_upload_job(job_id, 0, "[]", "extracting")

        # Check if job was configured for tag_from_folders
        tag_from_folders = False
        folder_tag_mode = "manual"
        from backend.core.database import get_db_connection
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self.repo._set_search_path(cur)
                cur.execute("SELECT tag_from_folders, folder_tag_mode FROM bulk_upload_jobs WHERE id = %s", (job_id,))
                job_cfg = cur.fetchone()
                if job_cfg:
                    tag_from_folders = bool(job_cfg[0])
                    folder_tag_mode = (job_cfg[1] or "manual").lower()
        except Exception as e:
            logger.warning(f"[BulkUpload] Failed to read job folder tag settings: {e}")
        finally:
            conn.close()

        queue_items = []
        total_files = 0
        BATCH_SIZE = 50
        has_flushed_once = False

        def flush_batch():
            nonlocal queue_items, has_flushed_once, total_files
            if not queue_items and has_flushed_once:
                return

            if queue_items:
                self.repo.create_bulk_upload_job_items(job_id, queue_items)
            
            status_to_set = "processing" if not has_flushed_once else None
            has_flushed_once = True

            from backend.core.database import get_db_connection
            conn = get_db_connection()
            try:
                with conn.cursor() as cur:
                    self.repo._set_search_path(cur)
                    cur.execute("SELECT COUNT(*) FROM bulk_upload_job_items WHERE job_id = %s", (job_id,))
                    actual_total = cur.fetchone()[0]
                    if status_to_set:
                        cur.execute("UPDATE bulk_upload_jobs SET total_files = %s, status = %s WHERE id = %s", (actual_total, status_to_set, job_id))
                    else:
                        cur.execute("UPDATE bulk_upload_jobs SET total_files = %s WHERE id = %s", (actual_total, job_id))
                    conn.commit()
            finally:
                conn.close()
            
            queue_items.clear()
            
            # Yield the GIL so the FastAPI event loop thread has a chance to send the HTTP response
            # to the frontend. Without this, a tight unzipping loop can starve the event loop.
            import time
            time.sleep(0.01)

        for fn, file_path_source in files_data:
            if fn.lower().endswith(".zip"):
                try:
                    with zipfile.ZipFile(file_path_source) as z:
                        valid_entries = []
                        for name in z.namelist():
                            if name.endswith("/") or name.split("/")[-1].startswith(".") or "__MACOSX" in name:
                                continue
                            if not name.lower().endswith(allowed_exts):
                                continue
                            valid_entries.append(name)

                        # Determine if all valid entries share a common root directory
                        common_root = None
                        if len(valid_entries) > 1:
                            all_splits = [n.replace("\\", "/").split("/") for n in valid_entries]
                            first_root = all_splits[0][0]
                            if all(len(p) > 1 and p[0] == first_root for p in all_splits):
                                if any(len(p) > 2 for p in all_splits):
                                    common_root = first_root

                        if tag_from_folders:
                            all_discovered_tags = set()
                            for name in valid_entries:
                                f_tags = self._extract_folder_tags_from_path(name, common_root=common_root)
                                for t in f_tags:
                                    all_discovered_tags.add(t)

                            if folder_tag_mode == 'job' and all_discovered_tags:
                                self._ensure_job_roles_exist(all_discovered_tags)

                        for name in valid_entries:
                            clean_fn = name.split("/")[-1]
                            file_path = os.path.join(job_dir, f"{uuid.uuid4()}_{clean_fn}")
                            
                            # Stream from zip to disk AND calculate hash simultaneously to avoid reading back from EFS
                            hasher = hashlib.sha256()
                            with z.open(name) as source, open(file_path, "wb") as target:
                                while True:
                                    chunk = source.read(8192)
                                    if not chunk:
                                        break
                                    target.write(chunk)
                                    hasher.update(chunk)
                            file_hash = hasher.hexdigest()

                            item_folder_tags = self._extract_folder_tags_from_path(name, common_root=common_root) if tag_from_folders else None

                            queue_items.append({
                                "filename": clean_fn,
                                "file_path": file_path,
                                "file_hash": file_hash,
                                "extracted_text": "", # Deferred to parallel workers
                                "tags": item_folder_tags if folder_tag_mode == 'job' else None,
                                "manual_tags": item_folder_tags if folder_tag_mode == 'manual' else None
                            })
                            total_files += 1

                            if len(queue_items) >= BATCH_SIZE:
                                flush_batch()

                except Exception as zip_err:
                    import logging
                    logger = logging.getLogger(__name__)
                    logger.error(f"Failed to extract zip file {fn}: {zip_err}")
            else:
                if not fn.lower().endswith(allowed_exts):
                    continue
                clean_fn = fn.split("/")[-1]
                file_path = os.path.join(job_dir, f"{uuid.uuid4()}_{clean_fn}")
                
                hasher = hashlib.sha256()
                with open(file_path_source, "rb") as source, open(file_path, "wb") as target:
                    while True:
                        chunk = source.read(8192)
                        if not chunk:
                            break
                        target.write(chunk)
                        hasher.update(chunk)
                file_hash = hasher.hexdigest()

                queue_items.append({
                    "filename": clean_fn,
                    "file_path": file_path,
                    "file_hash": file_hash,
                    "extracted_text": "", # Deferred to parallel workers
                    "tags": None,
                    "manual_tags": None
                })
                total_files += 1

                if len(queue_items) >= BATCH_SIZE:
                    flush_batch()
                
        # Flush any remaining items at the end
        flush_batch()

        # Cleanup temporary directory created by API endpoint
        if temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)

        # Safety catch-all to ensure job is marked processing with accurate count
        from backend.core.database import get_db_connection
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self.repo._set_search_path(cur)
                cur.execute("SELECT COUNT(*) FROM bulk_upload_job_items WHERE job_id = %s", (job_id,))
                cnt = cur.fetchone()[0]
                cur.execute("UPDATE bulk_upload_jobs SET total_files = %s, status = 'processing' WHERE id = %s AND status = 'extracting'", (cnt, job_id))
                conn.commit()
        finally:
            conn.close()

    async def bulk_upload_resumes(
        self,
        files: List[tuple],
        user_id: int,
        temp_dir: str = None,
        override_date: Optional[str] = None,
        folder_id: Optional[int] = None,
        tags: Optional[List[str]] = None,
        manual_tags: Optional[List[str]] = None,
        tag_from_folders: bool = False,
        folder_tag_mode: str = "manual",
        job_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """files is a list of tuples: (filename, file_path_source).
        Supports creating a new job or appending files to an existing job_id (chunked batching).
        """
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        if not job_id:
            job_id = self.repo.create_bulk_upload_job(
                user_id, 0, override_date, folder_id, tags,
                manual_tags=manual_tags,
                tag_from_folders=tag_from_folders,
                folder_tag_mode=folder_tag_mode
            )
        
        job_dir = os.path.join(self.UPLOAD_DIR, f"job_{job_id}")
        os.makedirs(job_dir, exist_ok=True)

        loop = asyncio.get_running_loop()
        # Use a dedicated 1-thread executor so extraction is NEVER blocked by AI workers
        extraction_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"extraction_job_{job_id}")
        loop.run_in_executor(
            extraction_executor,
            self._sync_process_files,
            job_id,
            files,
            job_dir,
            temp_dir
        )
        extraction_executor.shutdown(wait=False)

        return {
            "job_id": job_id,
            "status": "processing",
            "message": "Upload accepted. Files are being unpacked and queued."
        }

    def prepare_presigned_archive_upload(
        self,
        user_id: int,
        filename: str,
        filesize: int,
        override_date: Optional[str] = None,
        folder_id: Optional[int] = None,
        tags: Optional[List[str]] = None,
        manual_tags: Optional[List[str]] = None,
        tag_from_folders: bool = False,
        folder_tag_mode: str = "manual"
    ) -> Dict[str, Any]:
        """Generate a presigned PUT URL directly to DO Spaces/S3 to bypass 100MB proxy limits."""
        import re
        from backend.common.services.storage_service import generate_presigned_upload_url, _USE_S3
        if not _USE_S3:
            return {"direct_upload": False}

        active_job = self.repo.get_active_bulk_upload_job()
        if active_job:
            raise ValueError("Another bulk upload is currently in progress. Please wait for it to finish or cancel it before starting a new one.")

        # Create job
        job_id = self.repo.create_bulk_upload_job(
            user_id, 0, override_date, folder_id, tags,
            manual_tags=manual_tags,
            tag_from_folders=tag_from_folders,
            folder_tag_mode=folder_tag_mode
        )
        
        # Clean filename
        clean_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', filename)
        s3_key = f"{self.tenant_id}/bulk_uploads/job_{job_id}_{uuid.uuid4().hex[:8]}_{clean_name}"
        
        upload_url = generate_presigned_upload_url(s3_key, expiry_seconds=3600)
        if not upload_url:
            return {"direct_upload": False}

        return {
            "direct_upload": True,
            "job_id": job_id,
            "upload_url": upload_url,
            "s3_key": s3_key
        }

    async def process_s3_archive(self, job_id: int, s3_key: str, user_id: int = 1) -> Dict[str, Any]:
        """Trigger background worker to stream and unpack a direct-to-S3 uploaded archive."""
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        job_dir = os.path.join(self.UPLOAD_DIR, f"job_{job_id}")
        os.makedirs(job_dir, exist_ok=True)

        loop = asyncio.get_running_loop()
        asyncio.create_task(
            asyncio.to_thread(
                self._sync_process_s3_archive,
                job_id,
                s3_key,
                job_dir
            )
        )
        return {
            "job_id": job_id,
            "status": "extracting",
            "message": "Archive received and unpacking started."
        }

    def get_pending_s3_archives(self) -> List[Dict[str, Any]]:
        """List any archive files sitting in Spaces under this tenant's bulk_uploads prefix."""
        import re
        from backend.common.services.storage_service import list_s3_objects_in_prefix, _USE_S3
        if not _USE_S3:
            return []

        prefix = f"{self.tenant_id}/bulk_uploads/"
        objects = list_s3_objects_in_prefix(prefix)
        archives = []
        for obj in objects:
            key = obj["key"]
            if not key.lower().endswith(".zip"):
                continue
            base = os.path.basename(key)
            match = re.match(r"^job_(\d+)_[a-zA-Z0-9]+_(.+)$", base)
            job_id = int(match.group(1)) if match else None
            clean_name = match.group(2) if match else base
            archives.append({
                "key": key,
                "job_id": job_id,
                "filename": clean_name,
                "size_bytes": obj["size"],
                "size_mb": round(obj["size"] / (1024 * 1024), 2),
                "last_modified": obj["last_modified"]
            })
        archives.sort(key=lambda a: a["last_modified"], reverse=True)
        return archives

    async def recover_and_process_s3_archive(self, s3_key: Optional[str] = None) -> Dict[str, Any]:
        """Trigger background unpacking for a pending archive sitting in Spaces."""
        archives = self.get_pending_s3_archives()
        if not archives:
            raise ValueError("No pending archives found in cloud storage.")

        target = None
        if s3_key:
            target = next((a for a in archives if a["key"] == s3_key), None)
            if not target:
                raise ValueError(f"Archive key {s3_key} not found in cloud storage.")
        else:
            target = archives[0]

        job_id = target["job_id"]
        key = target["key"]

        from backend.core.database import get_db_connection
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self.repo._set_search_path(cur)
                if job_id:
                    cur.execute("SELECT id FROM bulk_upload_jobs WHERE id = %s", (job_id,))
                    row = cur.fetchone()
                    if row:
                        cur.execute("UPDATE bulk_upload_jobs SET status = 'extracting', error_message = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = %s", (job_id,))
                    else:
                        cur.execute("INSERT INTO bulk_upload_jobs (id, created_by, total_files, status) VALUES (%s, 1, 0, 'extracting')", (job_id,))
                else:
                    cur.execute("INSERT INTO bulk_upload_jobs (created_by, total_files, status) VALUES (1, 0, 'extracting') RETURNING id")
                    job_id = cur.fetchone()[0]
                conn.commit()
        finally:
            conn.close()

        # Clean up older duplicate archives for the exact same file
        from backend.common.services.storage_service import delete_s3_file
        for a in archives:
            if a["key"] != key and a["filename"] == target["filename"]:
                try:
                    delete_s3_file(a["key"])
                    logger.info(f"[BulkUpload] Cleaned up duplicate archive {a['key']}")
                except Exception:
                    pass

        return await self.process_s3_archive(job_id=job_id, s3_key=key)

    def delete_pending_s3_archive(self, s3_key: str) -> Dict[str, Any]:
        """Delete an orphaned archive from Spaces."""
        from backend.common.services.storage_service import delete_s3_file
        import re
        success = delete_s3_file(s3_key)
        base = os.path.basename(s3_key)
        match = re.match(r"^job_(\d+)_", base)
        if match:
            job_id = int(match.group(1))
            self.cancel_bulk_upload_job(job_id)
        return {"success": success, "message": "Archive removed from cloud storage."}

    def _sync_process_s3_archive(self, job_id: int, s3_key: str, job_dir: str):
        """Worker thread task: download archive from S3, extract via _sync_process_files, then clean up."""
        from backend.common.services.storage_service import download_s3_file, delete_s3_file
        import tempfile
        import shutil

        temp_dir = tempfile.mkdtemp(prefix="s3_bulk_upload_")
        clean_fn = os.path.basename(s3_key)
        temp_zip_path = os.path.join(temp_dir, clean_fn)
        try:
            logger.info(f"[BulkUpload] Downloading archive {s3_key} for job {job_id}...")
            self.repo.update_bulk_upload_job(job_id, 0, "[]", "extracting")
            success = download_s3_file(s3_key, temp_zip_path)
            if not success:
                logger.error(f"[BulkUpload] Failed to download {s3_key} for job {job_id}")
                self.repo.update_bulk_upload_job(job_id, 0, json.dumps([{"error": "Failed to download archive from cloud storage"}]), "failed")
                return

            logger.info(f"[BulkUpload] Archive downloaded. Unpacking files for job {job_id}...")
            self._sync_process_files(job_id, [(clean_fn, temp_zip_path)], job_dir, temp_dir)
            
            # Clean up the S3 uploaded ZIP once extracted
            delete_s3_file(s3_key)
        except Exception as e:
            logger.exception(f"[BulkUpload] Error processing S3 archive for job {job_id}: {e}")
            self.repo.update_bulk_upload_job(job_id, 0, json.dumps([{"error": str(e)}]), "failed")
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    async def process_bulk_upload_queue(self):
        """
        Parallel worker pool for AI resume parsing.

        - Spawns BULK_PARSE_WORKERS (default 8) independent async workers.
        - Each worker fetches ONE item at a time via SKIP LOCKED (no contention).
        - AI call runs in a thread executor (sync Groq/Gemini SDK, never blocks event loop).
        - 429 / 503 errors pause only that single worker; others keep running.
        - Cancel events per job allow instant stop without DB polling overhead.
        """
        import asyncio
        import re

        num_workers = int(os.getenv("BULK_PARSE_WORKERS", "1"))
        logger.info(f"[BulkWorker] Starting {num_workers} parallel AI parse workers for tenant {self.tenant_id}")

        # Shared tenant-wide backoff timestamp across all workers
        shared_backoff_until = [0.0]
        last_auto_heal = [0.0]

        # Per-job cancel registry: job_id -> asyncio.Event
        cancel_events: Dict[int, asyncio.Event] = {}

        def _get_cancel_event(job_id: int) -> asyncio.Event:
            if job_id not in cancel_events:
                cancel_events[job_id] = asyncio.Event()
            return cancel_events[job_id]

        async def _single_worker(worker_id: int):
            """One independent worker loop — fetches and processes items in batches of 50."""
            backoff = 0  # seconds to sleep before next attempt (per-worker)
            loop = asyncio.get_event_loop()
            from backend.core.database import get_db_connection

            while True:
                try:
                    now = time.monotonic()
                    if now < shared_backoff_until[0]:
                        sleep_needed = shared_backoff_until[0] - now
                        await asyncio.sleep(min(sleep_needed, 5))
                        continue

                    if backoff > 0:
                        logger.info(f"[Worker-{worker_id}] API backoff: sleeping {backoff}s")
                        await asyncio.sleep(backoff)
                        backoff = 0

                    # Fetch up to 50 pending items (SKIP LOCKED)
                    items = self.repo.get_pending_bulk_upload_job_items(limit=50)
                    if not items:
                        # Auto-heal: Only run periodically (every 180s) and ONLY by worker 0
                        # Prevents idle workers from hammering the DB with lock/update queries
                        now = time.monotonic()
                        if worker_id == 0 and (now - last_auto_heal[0] > 180):
                            last_auto_heal[0] = now
                            try:
                                self.repo.reset_stuck_processing_items(older_than_seconds=300)
                                self.repo.cleanup_stale_processing_jobs()
                            except Exception as heal_err:
                                logger.error(f"[Worker-{worker_id}][{self.tenant_id}] Auto-heal error: {heal_err}")
                        await asyncio.sleep(8 + worker_id * 2)
                        continue

                    print(f"[Worker-{worker_id}][{self.tenant_id}] Picked up batch of {len(items)} items", flush=True)

                    # Get a connection and cursor for this batch to execute everything in one transaction
                    conn = get_db_connection()
                    try:
                        with conn.cursor() as cur:
                            # Chunk items into sub-batches of 5 for AI prompting to prevent API timeouts and response token limits
                            # (Fetches 50 from queue, sends to AI in fast chunks of 5)
                            for i in range(0, len(items), 5):
                                await asyncio.sleep(0.01) # Yield to event loop
                                sub_batch = items[i:i+5]
                                
                                # Check if job is paused or cancelled (so we don't keep parsing in-memory items)
                                if sub_batch and sub_batch[0].get("job_id"):
                                    cur.execute("SELECT status FROM bulk_upload_jobs WHERE id = %s", (sub_batch[0]["job_id"],))
                                    job_row = cur.fetchone()
                                    if job_row and job_row[0] in ('paused', 'cancelled'):
                                        status_to_set = 'pending' if job_row[0] == 'paused' else 'cancelled'
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] Job {job_row[0]}. Returning {len(items)-i} items to {status_to_set}.", flush=True)
                                        for item in items[i:]:
                                            self.repo.update_bulk_upload_job_item(item["id"], status=status_to_set, error_message=None, conn=conn, cur=cur)
                                        conn.commit()
                                        break
                                
                                # Prepare batched items
                                batched_payloads = []
                                valid_items = []
                                
                                for item in sub_batch:
                                    await asyncio.sleep(0.01) # Yield to event loop
                                    job_id = item.get("job_id")
                                    
                                    # Check for job cancellation
                                    if job_id and _get_cancel_event(job_id).is_set():
                                        self.repo.update_bulk_upload_job_item(
                                            item["id"], status="cancelled", error_message="Job was cancelled.", conn=conn, cur=cur
                                        )
                                        conn.commit()
                                        continue

                                    # 1. Duplicate hash check (only for brand-new uploads, skip for reprocessing)
                                    existing_cand_id = None
                                    if not item.get("candidate_id") and item.get("file_hash"):
                                        existing_cand_id = self.repo.get_candidate_id_by_file_hash(item["file_hash"], conn=conn, cur=cur)

                                    if existing_cand_id:
                                        # Merge tags onto existing candidate if upload specified any
                                        upload_tags = item.get("tags") or []
                                        upload_manual_tags = item.get("manual_tags") or []
                                        if upload_tags:
                                            self.repo.add_candidate_tags([existing_cand_id], upload_tags, tag_column='tags', conn=conn, cur=cur)
                                        if upload_manual_tags:
                                            self.repo.add_candidate_tags([existing_cand_id], upload_manual_tags, tag_column='manual_tags', conn=conn, cur=cur)
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] Item {item['id']} ({item['filename']}) duplicate file hash → merged tags {upload_tags} / manual {upload_manual_tags} to candidate #{existing_cand_id}", flush=True)

                                        self.repo.update_bulk_upload_job_item(
                                            item["id"], status="duplicate", candidate_id=existing_cand_id, error_message="Exact file already uploaded before (tags merged).", conn=conn, cur=cur
                                        )
                                        conn.commit()
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] SKIPPED item {item['id']} ({item['filename']}): Duplicate file hash.", flush=True)
                                        
                                        # Cleanup duplicated file
                                        if item.get("file_path") and os.path.exists(item["file_path"]):
                                            try: os.remove(item["file_path"])
                                            except Exception: pass
                                        continue
                                    
                                    # 2. Extract text
                                    extracted_text = item.get("extracted_text") or ""
                                    file_p = item.get("file_path") or ""
                                    if not extracted_text and file_p:
                                        try:
                                            if file_p.startswith("http://") or file_p.startswith("https://"):
                                                import urllib.request, tempfile
                                                from backend.common.services.storage_service import generate_presigned_url as _presign
                                                # Generate a presigned URL so private S3/Spaces buckets don't 403
                                                fetch_url = _presign(file_p, expiry_seconds=300)
                                                req = urllib.request.Request(fetch_url, headers={'User-Agent': 'Phygitron/1.0'})
                                                with urllib.request.urlopen(req, timeout=60) as resp:
                                                    remote_bytes = resp.read()
                                                ext = os.path.splitext(file_p.split("?")[0])[1].lower() or ".pdf"
                                                with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                                                    tmp.write(remote_bytes)
                                                    tmp_p = tmp.name
                                                try:
                                                    extracted_text = await loop.run_in_executor(None, self._extract_text, tmp_p, ext)
                                                finally:
                                                    if os.path.exists(tmp_p): os.remove(tmp_p)
                                            elif os.path.exists(file_p):
                                                ext = os.path.splitext(file_p)[1].lower() or os.path.splitext(item["filename"])[1].lower()
                                                extracted_text = await loop.run_in_executor(
                                                    None, self._extract_text, file_p, ext
                                                )
                                        except Exception as e:
                                            print(f"[Worker-{worker_id}][{self.tenant_id}] ERROR extracting text for {item.get('filename')}: {e}", flush=True)
                                            self.repo.update_bulk_upload_job_item(
                                                item["id"], status="failed", error_message=str(e)[:500], conn=conn, cur=cur
                                            )
                                            conn.commit()
                                            continue

                                    if not extracted_text.strip():
                                        self.repo.update_bulk_upload_job_item(
                                            item["id"], status="failed", error_message="Could not extract text from file.", conn=conn, cur=cur
                                        )
                                        conn.commit()
                                        continue
                                        
                                    from backend.common.services.ai.agents import PARSE_RESUME_SYSTEM
                                    ai_service = self.ai_agents.ai
                                    pre = ai_service.pre_extract_resume(extracted_text)
                                    
                                    # Use a clear prefix "item_" to ensure valid JSON keys and easier LLM parsing
                                    item_id_str = f"item_{item['id']}"
                                    
                                    batched_payloads.append({
                                        "id": item_id_str,
                                        "text": extracted_text,
                                        "pre": pre
                                    })
                                    valid_items.append((item, pre, item_id_str))
                                    
                                if not batched_payloads:
                                    conn.commit()
                                    continue
                                    
                                # 3. Call AI with batched prompt
                                cur.execute("SELECT status FROM bulk_upload_jobs WHERE id = %s", (sub_batch[0]["job_id"],))
                                j_row = cur.fetchone()
                                if j_row and j_row[0] in ('cancelled', 'paused'):
                                    print(f"[Worker-{worker_id}][{self.tenant_id}] Job {sub_batch[0]['job_id']} is {j_row[0]}. Aborting AI call.", flush=True)
                                    break

                                try:
                                    print(f"[Worker-{worker_id}][{self.tenant_id}] Sending {len(batched_payloads)} resume(s) to AI ({ai_service.provider})...", flush=True)
                                    prompt = ai_service.build_batched_prompt(batched_payloads)
                                    
                                    start_t = time.monotonic()
                                    current_job_id = sub_batch[0]["job_id"]
                                    ai_result_map = await asyncio.wait_for(
                                        loop.run_in_executor(
                                            None,
                                            lambda p=prompt, jid=current_job_id: ai_service.generate_json_sync(
                                                p, PARSE_RESUME_SYSTEM, is_active_fn=lambda: is_job_active(jid)
                                            )
                                        ),
                                        timeout=900.0
                                    )
                                    duration = round(time.monotonic() - start_t, 1)
                                    print(f"[Worker-{worker_id}][{self.tenant_id}] AI response received in {duration}s. Parsing items...", flush=True)
                                    
                                    if not isinstance(ai_result_map, dict):
                                        raise ValueError(f"AI did not return a valid dictionary. Got type {type(ai_result_map)}")
                                        
                                except Exception as e:
                                    err_str = str(e) or e.__class__.__name__
                                    if isinstance(e, InterruptedError) or 'Job paused or cancelled' in err_str:
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] Batch interrupted (job paused/cancelled). Returning items to pending.", flush=True)
                                        for v_item, _, _ in valid_items:
                                            self.repo.update_bulk_upload_job_item(v_item["id"], status="pending", error_message=None, conn=conn, cur=cur)
                                        for item in items[i + len(sub_batch):]:
                                            self.repo.update_bulk_upload_job_item(item["id"], status="pending", error_message=None, conn=conn, cur=cur)
                                        conn.commit()
                                        break

                                    # Handle Rate limit & temporary AI service unavailability
                                    if any(err in err_str for err in [
                                        '413', '429', 'RESOURCE_EXHAUSTED', '503', 'UNAVAILABLE', 
                                        'rate_limit', 'timed out', 'nodename nor servname', 
                                        'ConnectionError', 'Timeout', 'TimeoutError', 
                                        'RemoteDisconnected', 'aborted', 'closed connection',
                                        'exhausted', 'All Gemini keys', 'All Groq keys', 'busy', 'high demand'
                                    ]):
                                        match = re.search(r'(?:retry in|try again in) (\d+\.?\d*)', err_str)
                                        wait = int(float(match.group(1))) + 2 if match else 20
                                        shared_backoff_until[0] = max(shared_backoff_until[0], time.monotonic() + wait)
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] API busy/exhausted ({err_str[:120]}), pausing all tenant workers for {wait}s...", flush=True)
                                        backoff = wait
                                        # Return uncompleted items back to pending so they aren't stuck in processing!
                                        for v_item, _, _ in valid_items:
                                            self.repo.update_bulk_upload_job_item(v_item["id"], status="pending", error_message=None, conn=conn, cur=cur)
                                        for item in items[i + len(sub_batch):]:
                                            self.repo.update_bulk_upload_job_item(item["id"], status="pending", error_message=None, conn=conn, cur=cur)
                                        conn.commit()
                                        break  # Break out of the batch loop entirely
                                    else:
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] ERROR on AI batch prompt: {err_str[:300]}", flush=True)
                                        for item, _, _ in valid_items:
                                            self.repo.update_bulk_upload_job_item(item["id"], status="failed", error_message=err_str[:500], conn=conn, cur=cur)
                                        conn.commit()
                                        continue # move to next sub-batch

                                # 4. Process each returned item in the batch
                                for v_idx, (item, pre, item_id_str) in enumerate(valid_items):
                                    await asyncio.sleep(0.01) # Yield to event loop

                                    # Multi-pattern lookup: the LLM may key by "item_3166", "3166", 3166, or "resume_3166"
                                    ai_result = (
                                        ai_result_map.get(item_id_str)
                                        or ai_result_map.get(str(item["id"]))
                                        or ai_result_map.get(item["id"])
                                        or ai_result_map.get(f"resume_{item['id']}")
                                        or ai_result_map.get(f"candidate_{item['id']}")
                                    )

                                    # Single-item batch handling: LLMs often return the candidate object unwrapped,
                                    # or key it as "1", "item_1", "0", etc.
                                    if not ai_result and len(valid_items) == 1:
                                        if any(k in ai_result_map for k in ("n", "sk", "exp", "e", "p", "d", "x", "skills", "name")):
                                            ai_result = ai_result_map
                                        else:
                                            for fallback_k in ("1", 1, "item_1", "0", 0, "item_0", "resume_1", "resume_0"):
                                                if fallback_k in ai_result_map and isinstance(ai_result_map[fallback_k], dict):
                                                    ai_result = ai_result_map[fallback_k]
                                                    break
                                            if not ai_result and len(ai_result_map) == 1:
                                                first_val = next(iter(ai_result_map.values()))
                                                if isinstance(first_val, dict):
                                                    ai_result = first_val
                                    elif not ai_result:
                                        # Multi-item batch index fallback (1-based or 0-based)
                                        for idx_k in (str(v_idx + 1), v_idx + 1, f"item_{v_idx + 1}", f"resume_{v_idx + 1}", str(v_idx), v_idx):
                                            if idx_k in ai_result_map and isinstance(ai_result_map[idx_k], dict):
                                                ai_result = ai_result_map[idx_k]
                                                break

                                    cur.execute("SAVEPOINT item_insert")
                                    try:
                                        # Validate that the AI result has actual parsed content
                                        has_valid_content = (
                                            isinstance(ai_result, dict) and (
                                                bool(ai_result.get("n"))
                                                or bool(ai_result.get("name"))
                                                or bool(ai_result.get("exp"))
                                                or bool(ai_result.get("experience"))
                                                or bool(ai_result.get("sk"))
                                                or bool(ai_result.get("skills"))
                                                or bool(ai_result.get("p_sk"))
                                                or bool(ai_result.get("primary_skills"))
                                                or bool(ai_result.get("d"))
                                                or bool(ai_result.get("current_designation"))
                                            )
                                        )
                                        if not has_valid_content:
                                            print(f"[Worker-{worker_id}][{self.tenant_id}] WARNING: AI omitted or returned empty parse result for item {item['id']}. Using fallback.", flush=True)
                                            # Create minimal ai_result with filename-based name
                                            inferred_name = self._extract_name_from_filename(item.get("filename", ""))
                                            ai_result = {
                                                "n": inferred_name or "Unknown Candidate",
                                                "name": inferred_name or "Unknown Candidate"
                                            }
                                            
                                        # Post-inject pre-extracted fields if the LLM skipped them
                                        for field, value in pre.items():
                                            if value:
                                                mapping = {"email": "e", "phone": "p", "linkedin_url": "ln", "portfolio_url": "pt", "experience_years_total": "x"}
                                                short_key = mapping.get(field)
                                                if short_key and not ai_result.get(short_key):
                                                    ai_result[short_key] = value

                                        # Fallback name
                                        if not ai_result.get("n") and item.get("filename"):
                                            inferred_name = self._extract_name_from_filename(item["filename"])
                                            if inferred_name:
                                                ai_result["n"] = inferred_name

                                        file_content = b""
                                        if item.get("file_path") and os.path.exists(item["file_path"]):
                                            with open(item["file_path"], "rb") as f:
                                                file_content = f.read()

                                        result = await self._save_ai_parsed_candidate(
                                            ai_result,
                                            item["file_path"],
                                            file_content,
                                            conn=conn,
                                            cur=cur,
                                            override_date=item.get("override_date"),
                                            folder_id=item.get("folder_id"),
                                            tags=item.get("tags"),
                                            manual_tags=item.get("manual_tags"),
                                            pre=pre,
                                            candidate_id_to_update=item.get("candidate_id")
                                        )
                                        self.repo.update_bulk_upload_job_item(
                                            item["id"], status="success", candidate_id=result["candidate_id"], conn=conn, cur=cur
                                        )
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] SUCCESS item {item['id']} → candidate {result['candidate_id']}", flush=True)
                                        cur.execute("RELEASE SAVEPOINT item_insert")
                                        
                                        # Cleanup successfully processed file (only for temp staging files, never for candidate files)
                                        if not item.get("candidate_id") and item.get("file_path") and os.path.exists(item["file_path"]):
                                            try: os.remove(item["file_path"])
                                            except Exception: pass
                                            
                                    except Exception as e:
                                        cur.execute("ROLLBACK TO SAVEPOINT item_insert")
                                        err_str = str(e) or e.__class__.__name__
                                        print(f"[Worker-{worker_id}][{self.tenant_id}] ERROR saving item {item['id']}: {err_str[:300]}", flush=True)
                                        self.repo.update_bulk_upload_job_item(
                                            item["id"], status="failed", error_message=err_str[:500], conn=conn, cur=cur
                                        )
                                        
                                        # Cleanup failed file to save disk space (only for temp staging files, never for candidate files)
                                        if not item.get("candidate_id") and item.get("file_path") and os.path.exists(item["file_path"]):
                                            try: os.remove(item["file_path"])
                                            except Exception: pass

                                # Commit all processed items in this sub-batch instantly so the frontend UI can see them!
                                conn.commit()

                                # Check if this job is now fully done (all items in terminal states)
                                if sub_batch and sub_batch[0].get("job_id"):
                                    try:
                                        self.repo.complete_job_if_done(sub_batch[0]["job_id"], conn=conn, cur=cur)
                                        conn.commit()
                                    except Exception:
                                        pass  # Non-critical — self-healing query will catch it later
                    finally:
                        conn.close()

                except Exception as outer_e:
                    outer_err_str = str(outer_e) or outer_e.__class__.__name__
                    ai_service = getattr(self.ai_agents, 'ai', None)
                    if ai_service:
                        for key in [getattr(ai_service, 'openai_api_key', None), getattr(ai_service, 'gemini_api_key', None), getattr(ai_service, 'groq_api_key', None)]:
                            if key and len(key) > 5 and key in outer_err_str:
                                outer_err_str = outer_err_str.replace(key, "******")
                    print(f"[Worker-{worker_id}][{self.tenant_id}] Outer loop error: {outer_err_str}", flush=True)
                    await asyncio.sleep(15)
        # Reset any stuck processing items on startup
        try:
            self.repo.reset_stuck_processing_items()
            self.repo.reset_stuck_extracting_jobs()
            self.repo.cleanup_stale_processing_jobs()
            logger.info(f"[BulkWorker][{self.tenant_id}] Cleaned up and reset stuck processing items, extracting jobs, and stale processing jobs.")
        except Exception as e:
            logger.error(f"[BulkWorker][{self.tenant_id}] Error resetting stuck jobs: {e}")

        # Launch all workers as concurrent tasks
        await asyncio.gather(*[_single_worker(i) for i in range(num_workers)])

    async def _save_ai_parsed_candidate(
        self,
        ai_result: Dict[str, Any],
        file_path: str,
        file_content: bytes,
        conn=None,
        cur=None,
        override_date: Optional[str] = None,
        folder_id: Optional[int] = None,
        tags: Optional[List[str]] = None,
        manual_tags: Optional[List[str]] = None,
        pre: Optional[Dict[str, Any]] = None,
        candidate_id_to_update: Optional[int] = None
    ) -> Dict[str, Any]:
        """Save AI-parsed resume data to the database. Extracted from process_and_save_resume for reuse by bulk workers."""
        import uuid
        email = ai_result.get("e") or ai_result.get("email")
        if not email:
            email = f"unknown_{uuid.uuid4().hex[:8]}@phygitron.local"

        name = ai_result.get("n") or ai_result.get("name")

        # Extract ALL skills from AI result into primary_skills, merged with pre-extracted skills
        raw_sk = ai_result.get("sk") or ai_result.get("skills") or ai_result.get("p_sk") or ai_result.get("primary_skills") or []
        pre_skills = (pre.get("skills") if pre else None) or []
        primary_skills = self._normalize_and_merge_skills(raw_sk, pre_skills)
        secondary_skills = []

        # Map experience from restructured format
        raw_experience = ai_result.get("exp") or ai_result.get("experience") or []
        if not isinstance(raw_experience, list):
            raw_experience = []
            
        experience = []
        for exp in raw_experience:
            if isinstance(exp, dict):
                experience.append({
                    "company": exp.get("c") or exp.get("company", ""),
                    "designation": exp.get("r") or exp.get("designation") or exp.get("role", ""),
                    "start_date": exp.get("s") or exp.get("start_date", ""),
                    "end_date": exp.get("e") or exp.get("end_date", ""),
                    "is_current": exp.get("is_current") or (exp.get("e") == "Present" or exp.get("end_date") == "Present"),
                    "description": exp.get("d") or exp.get("description", "")
                })
            else:
                experience.append(exp)

        # Map education from restructured format
        raw_education = ai_result.get("edu") or ai_result.get("education") or []
        if not isinstance(raw_education, list):
            raw_education = []
            
        education = []
        for edu in raw_education:
            if isinstance(edu, dict):
                education.append({
                    "degree": edu.get("d") or edu.get("degree", ""),
                    "institution": edu.get("c") or edu.get("institution") or edu.get("college", ""),
                    "start_date": edu.get("s") or edu.get("start_date", ""),
                    "end_date": edu.get("e") or edu.get("end_date", ""),
                    "field_of_study": edu.get("field_of_study", "")
                })
            else:
                education.append(edu)

        # Map certifications from restructured format
        raw_certifications = ai_result.get("cert") or ai_result.get("certifications") or []
        if not isinstance(raw_certifications, list):
            raw_certifications = []
            
        certifications = []
        for cert in raw_certifications:
            if isinstance(cert, dict):
                certifications.append({
                    "name": cert.get("n") or cert.get("name", ""),
                    "issuer": cert.get("i") or cert.get("issuer", ""),
                    "year": int(cert.get("y") or cert.get("year") or 0)
                })
            else:
                certifications.append(cert)

        from backend.common.services.storage_service import save_file_content
        import os
        
        # We need the file content to save it
        actual_content = file_content
        if not actual_content and file_path and os.path.exists(file_path):
            with open(file_path, "rb") as f:
                actual_content = f.read()
                
        existing = None
        if candidate_id_to_update:
            existing = self.repo.get_candidate_by_id(candidate_id_to_update)
        if not existing and "unknown_" not in email:
            existing = self.repo.get_candidate_by_email(email, conn=conn, cur=cur)

        final_path = file_path
        if actual_content:
            # If candidate already exists with a resume_path and we're reprocessing (no new file bytes passed), keep existing path
            if existing and existing.get("resume_path") and (not file_content or len(file_content) == 0):
                final_path = existing["resume_path"]
            else:
                ext = os.path.splitext(file_path)[1].lower() if file_path else ".bin"
                orig_base = os.path.splitext(os.path.basename(file_path or (name or "resume")))[0]
                safe_orig = re.sub(r'[^\w\s-]', '', orig_base).strip() or (name or "resume").replace(" ", "_")
                safe_orig = re.sub(r'\s+', '_', safe_orig)[:60]
                file_id = uuid.uuid4().hex[:8]
                filename = f"{file_id}_{safe_orig}{ext}"
                saved_path = save_file_content(
                    content=actual_content,
                    filename=filename,
                    content_type="application/octet-stream",
                    tenant_id=self.tenant_id,
                    module_name="source",
                    data_type="resumes"
                )
                if not saved_path:
                    raise Exception("Failed to write resume file to persistent storage (Local or S3)")
                final_path = saved_path
        elif existing and existing.get("resume_path"):
            final_path = existing["resume_path"]

        parsed_override_date = None
        if override_date:
            try:
                if len(override_date) == 7 and '-' in override_date:
                    y, m = override_date.split('-')
                    parsed_override_date = f"{y}-{m}-01 12:00:00"
            except Exception:
                pass

        first_name, middle_name, last_name = split_full_name(name or "Unknown Candidate")
        candidate_data = {
            "full_name": name or "Unknown Candidate",
            "first_name": first_name,
            "middle_name": middle_name or None,
            "last_name": last_name,
            "email": email,
            "phone": ai_result.get("p") or ai_result.get("phone"),
            "location": ai_result.get("l") or ai_result.get("location"),
            "total_experience_years": ai_result.get("x") or ai_result.get("experience_years_total") or 0,
            "current_designation": ai_result.get("d") or ai_result.get("current_designation"),
            "linkedin_url": ai_result.get("ln") or ai_result.get("linkedin_url"),
            "portfolio_url": ai_result.get("pt") or ai_result.get("portfolio_url"),
            "ai_summary": ai_result.get("s") or ai_result.get("ai_summary"),
            "certifications": certifications,
            "resume_path": final_path,
            "source": "AI Resume Parse",
            "status": "New",
            "primary_skills": primary_skills,
            "secondary_skills": secondary_skills,
            "tags": tags or [],
            "manual_tags": manual_tags or [],
            "experience": experience,
            "education": education,
            "folder_id": folder_id,
            "created_at": parsed_override_date
        }

        if existing:
            candidate_id = existing["id"]
            if folder_id is None and existing.get("folder_id"):
                candidate_data["folder_id"] = existing["folder_id"]
            # Merge existing tags with newly passed tags (case-preserving, no duplicates)
            existing_tags = existing.get("tags") or []
            new_tags = tags or []
            seen_lower = set()
            merged_tags = []
            for t in existing_tags + new_tags:
                if t and t.strip() and t.strip().lower() not in seen_lower:
                    seen_lower.add(t.strip().lower())
                    merged_tags.append(t.strip())
            candidate_data["tags"] = merged_tags

            # Merge manual tags
            existing_manual = existing.get("manual_tags") or []
            new_manual = manual_tags or []
            seen_m_lower = set()
            merged_manual = []
            for t in existing_manual + new_manual:
                if t and t.strip() and t.strip().lower() not in seen_m_lower:
                    seen_m_lower.add(t.strip().lower())
                    merged_manual.append(t.strip())
            candidate_data["manual_tags"] = merged_manual
            # Preserve existing status — don't reset to "New" on re-extract
            candidate_data["status"] = existing.get("status") or "New"
            self.repo.update_candidate(candidate_id, candidate_data, conn=conn, cur=cur)
            self.repo.log_activity(candidate_id, 'System', 'profile_updated', 'Profile updated via resume re-extract & ATS re-score', conn=conn, cur=cur)
        else:
            candidate_id = self.repo.create_candidate(candidate_data, conn=conn, cur=cur)
            self.repo.log_activity(candidate_id, 'System', 'profile_created', 'Profile created and parsed via AI', conn=conn, cur=cur)

        # Trigger ATS role fit scoring for all active job roles (for BOTH new and updated candidates)
        try:
            import os
            from backend.modules.source.services.ats_tasks import score_new_candidate_for_all_roles, _run_score_new_candidate_for_all_roles
            
            redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
            if "localhost" in redis_url:
                import asyncio
                import threading
                try:
                    asyncio.get_running_loop().run_in_executor(
                        None, _run_score_new_candidate_for_all_roles, candidate_id, self.tenant_id
                    )
                except RuntimeError:
                    threading.Thread(target=_run_score_new_candidate_for_all_roles, args=(candidate_id, self.tenant_id), daemon=True).start()
            else:
                score_new_candidate_for_all_roles.delay(candidate_id, self.tenant_id)
        except Exception as _ats_err:
            logger.warning(f"[ATS] Failed to queue scoring for candidate {candidate_id}: {_ats_err}")

        # Store confidence signals
        confidence_signals = ai_result.get("cs") or ai_result.get("confidence_signals", [])
        if confidence_signals:
            self.ai_score_repo.create_ai_score({
                "entity_type": "candidate",
                "entity_id": candidate_id,
                "job_role_id": None,
                "score_type": "confidence_signals",
                "score": 0,
                "reasoning": json.dumps(confidence_signals),
            }, conn=conn, cur=cur)

        invalidate_candidate_caches(self.tenant_id)
        return {"candidate_id": candidate_id, "parsed_data": ai_result}

    async def reprocess_candidates(
        self,
        folder_id: Optional[int] = None,
        month_year: Optional[str] = None,
        candidate_ids: Optional[List[int]] = None,
        reprocess_all: bool = False,
        user_id: int = 1
    ) -> Dict[str, Any]:
        """
        Create a bulk reprocessing job to re-extract skills using deterministic + AI engine
        and recalculate ATS scores for the selected candidates, folder, or repository.
        """
        candidates = self.repo.get_candidates_for_reprocessing(
            folder_id=folder_id,
            month_year=month_year,
            candidate_ids=candidate_ids,
            reprocess_all=reprocess_all
        )
        if not candidates:
            return {"success": False, "message": "No candidates found to reprocess."}

        job_id = self.repo.create_bulk_upload_job(
            user_id=user_id,
            total_files=len(candidates),
            override_date=month_year,
            folder_id=folder_id
        )

        import uuid
        items = []
        for c in candidates:
            filename = os.path.basename(c.get("resume_path") or f"{c['full_name']}.pdf")
            items.append({
                "job_id": job_id,
                "filename": filename,
                "file_path": c.get("resume_path") or "",
                "file_hash": f"reprocess_{c['id']}_{uuid.uuid4().hex[:8]}",
                "extracted_text": c.get("extracted_text") or "",
                "candidate_id": c["id"]
            })

        self.repo.create_bulk_upload_job_items(job_id, items)
        logger.info(f"[Reprocess] Queued {len(items)} candidates for job {job_id} in tenant {self.tenant_id}")
        return {
            "success": True,
            "job_id": job_id,
            "total_items": len(items),
            "message": f"Successfully queued {len(items)} candidate(s) for re-extraction and ATS scoring."
        }




    async def generate_offer_preview(self, candidate_id: int, details: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cand = self.repo.get_candidate_by_id(candidate_id)
        if not cand:
            return None
            
        try:
            content = await self.ai_agents.generate_offer_letter(cand["full_name"], details)
            return content
        except Exception as e:
            logger.error(f"AI offer letter generation failed: {e}")
            return {
                "subject": f"Offer for {details.get('role_title')}",
                "salutation": f"Dear {cand['full_name']},",
                "body_paragraphs": [
                    f"We are pleased to offer you the position of {details.get('role_title')}.",
                    f"Offered salary: {details.get('salary')}."
                ],
                "closing": "Sincerely,",
                "signatory_name": "HR Operations Team",
                "signatory_title": "Manager - Talent Acquisition"
            }

    async def convert_to_offer(self, candidate_id: int, details: Dict[str, Any], offer_content: Optional[Dict[str, Any]] = None) -> bool:
        cand = self.repo.get_candidate_by_id(candidate_id)
        if not cand:
            raise ValueError("Candidate not found")
            
        if not offer_content:
            try:
                offer_content = await self.ai_agents.generate_offer_letter(cand["full_name"], details)
            except Exception as e:
                logger.error(f"AI offer generation failed (using fallback): {e}")
                offer_content = {}
                
        # This will be handled properly by OfferService, but for now we put it in CandidateRepo
        self.repo.create_offer(candidate_id, details, offer_content)
        self.repo.update_candidate_status(candidate_id, "Offered")
        return True

    def get_bulk_upload_job_progress(self, job_id: int) -> Dict[str, Any]:
        return self.repo.get_bulk_upload_job_progress(job_id)

    def cancel_bulk_upload_job(self, job_id: int) -> bool:
        with _INACTIVE_JOBS_LOCK:
            _INACTIVE_JOB_IDS.add(job_id)
        self.repo.cancel_bulk_upload_job(job_id)
        import shutil
        import os
        job_dir = os.path.join(self.UPLOAD_DIR, f"job_{job_id}")
        if os.path.exists(job_dir):
            shutil.rmtree(job_dir, ignore_errors=True)
        return True

    def pause_bulk_upload_job(self, job_id: int) -> bool:
        with _INACTIVE_JOBS_LOCK:
            _INACTIVE_JOB_IDS.add(job_id)
        self.repo.pause_bulk_upload_job(job_id)
        return True

    def resume_bulk_upload_job(self, job_id: int) -> bool:
        with _INACTIVE_JOBS_LOCK:
            _INACTIVE_JOB_IDS.discard(job_id)
        return self.repo.resume_bulk_upload_job(job_id)

    def retry_failed_bulk_upload_job(self, job_id: int) -> bool:
        return self.repo.retry_failed_bulk_upload_items(job_id)

    def get_global_activity(self, limit: int = 10) -> List[Dict[str, Any]]:
        return self.repo.get_global_activity(limit=limit)