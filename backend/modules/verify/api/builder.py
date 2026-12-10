"""
Verify Module — Assessment Builder API
========================================
Handles creation, editing, and management of assessment templates.
Prefix: /api/verify/builder
"""

import json
import logging
import os
import uuid
import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, Body
from pydantic import BaseModel, ConfigDict, field_validator

from backend.core.database import DATA_DIR
from backend.core.dependencies import get_current_user, require_permission
from backend.core.permissions import P, _get_user_roles, _is_platform_admin
from backend.common.services.ai.agents import AIAgents
from backend.modules.verify.services.assessment_service import AssessmentService
from backend.modules.verify.services.submission_service import SubmissionService
from backend.modules.verify.services.url_import_utils import (
    extract_leetcode_slug,
    extract_plain_text_from_html,
    fetch_leetcode_question_data,
    leetcode_payload_to_question,
    safe_fetch_html,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/verify/builder", tags=["Verify - Builder"])

def get_submission_service(current_user: dict = Depends(get_current_user)) -> SubmissionService:
    return SubmissionService(tenant_id=current_user.get("tenant_id", "public"))

# ---------------------------------------------------------------------------
# Optional S3 support
# ---------------------------------------------------------------------------
try:
    from backend.common.utils.s3_utils import upload_to_s3
    _HAS_S3 = True
except ImportError:
    _HAS_S3 = False

def get_assessment_service(current_user: dict = Depends(get_current_user)) -> AssessmentService:
    return AssessmentService(tenant_id=current_user.get("tenant_id", "public"))

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    question_text: str
    question_type: str = "mcq"  # mcq | mcq_multi | coding | written | file_upload | fill_in
    options: List[Any] = []
    correct_answer: Optional[str] = None
    model_answer: Optional[str] = None
    starter_code: Optional[str] = None
    test_cases: List[Dict[str, Any]] = []
    programming_language: Optional[str] = None
    accepted_file_types: Optional[str] = None
    skill_id: Optional[int] = None
    marks: float = 1.0
    order_index: int = 0
    images: List[str] = []
    tags: List[str] = []
    section_id: Optional[str] = None
    difficulty: Optional[str] = "medium"

    @field_validator("options", "test_cases", "tags", "images", mode="before")
    def parse_json_lists(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return []
        if v is None:
            return []
        return v

    @field_validator("skill_id", mode="before")
    def parse_skill_id(cls, v):
        if v == "" or v is None:
            return None
        return int(v)

    @field_validator("marks", mode="before")
    def parse_marks(cls, v):
        if v == "" or v is None:
            return 1.0
        return float(v)


class SectionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str           # client-generated e.g. "sec_1"
    title: str
    instructions: Optional[str] = None
    time_limit_minutes: Optional[int] = None

    @field_validator("time_limit_minutes", mode="before")
    def parse_section_time_limit(cls, v):
        if v == "" or v is None:
            return None
        return int(v)


class AssessmentCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str
    description: Optional[str] = None
    type: str = "mcq"  # mcq | coding | written | mixed
    time_limit_minutes: Optional[int] = None
    pass_score: float = 70.0
    shuffle_questions: bool = False
    show_result_immediately: bool = True
    is_adaptive: bool = False
    questions: List[QuestionIn] = []
    sections: List[SectionIn] = []

    @field_validator("time_limit_minutes", mode="before")
    def parse_time_limit(cls, v):
        if v == "" or v is None:
            return None
        return int(v)

    @field_validator("pass_score", mode="before")
    def parse_pass_score(cls, v):
        if v == "" or v is None:
            return 70.0
        return float(v)


class AssessmentUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: Optional[str] = None
    description: Optional[str] = None
    type: Optional[str] = None
    time_limit_minutes: Optional[int] = None
    pass_score: Optional[float] = None
    shuffle_questions: Optional[bool] = None
    show_result_immediately: Optional[bool] = None
    is_adaptive: Optional[bool] = None
    sections: Optional[List[SectionIn]] = None
    questions: Optional[List[QuestionIn]] = None

    @field_validator("time_limit_minutes", mode="before")
    def parse_time_limit(cls, v):
        if v == "" or v is None:
            return None
        return int(v)

    @field_validator("pass_score", mode="before")
    def parse_pass_score(cls, v):
        if v == "" or v is None:
            return None
        return float(v)


class StatusUpdate(BaseModel):
    status: str  # draft | active | inactive | closed


class ImportURLBody(BaseModel):
    url: str


class AIGenerateCodeBody(BaseModel):
    question_text: str
    difficulty: str = "medium"  # easy | medium | hard


class RandomizeBody(BaseModel):
    questions: List[Dict[str, Any]]

# ---------------------------------------------------------------------------
# 1. POST /assessments — create assessment + questions
# ---------------------------------------------------------------------------

def _validate_questions_payload(questions: List[QuestionIn]) -> None:
    for q in questions:
        if q.question_type == "coding":
            valid_tc = [tc for tc in q.test_cases if str(tc.get("expected_output") or "").strip()]
            if len(valid_tc) < 1:
                raise HTTPException(
                    status_code=422,
                    detail=f"Coding question '{q.question_text[:60]}' requires at least 1 test case with expected_output.",
                )


@router.post("/assessments")
async def create_assessment(
    body: AssessmentCreate,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    service: AssessmentService = Depends(get_assessment_service)
):
    """Create a new assessment template with questions."""
    _validate_questions_payload(body.questions)

    data = body.dict()
    data["created_by"] = current_user["id"]
    data["org_id"] = current_user.get("org_id")
    
    try:
        asm_id = service.create_assessment(data)
        return {"success": True, "data": {"id": asm_id}, "message": "Assessment created successfully"}
    except Exception as e:
        logger.exception("Failed to create assessment: %s", e)
        raise HTTPException(status_code=500, detail="Something went wrong while creating the assessment. Please try again.")

@router.get("/assessments/{asm_id}/stats")
def get_assessment_stats(
    asm_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    sub_service: SubmissionService = Depends(get_submission_service)
):
    """Get analytics for a specific assessment."""
    stats = sub_service.get_assessment_analytics(asm_id)
    return {"success": True, "data": stats}

# ---------------------------------------------------------------------------
# Proctoring Settings — GET and PUT global defaults stored in tenants.settings
# ---------------------------------------------------------------------------

class ProctoringDefaultsBody(BaseModel):
    proctoring_defaults: Dict[str, Any]

@router.get("/proctoring-settings")
def get_proctoring_settings(
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    service: AssessmentService = Depends(get_assessment_service),
):
    """Return the tenant's global proctoring defaults."""
    return {"success": True, "data": {"proctoring_defaults": service.get_proctoring_defaults()}}

@router.put("/proctoring-settings")
def update_proctoring_settings(
    body: ProctoringDefaultsBody,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    service: AssessmentService = Depends(get_assessment_service),
):
    """Persist the tenant's global proctoring defaults."""
    service.save_proctoring_defaults(body.proctoring_defaults)
    return {"success": True, "message": "Proctoring settings saved."}



@router.get("/assessments")
def list_assessments(
    current_user: dict = Depends(require_permission([
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_ASSESS_ASSIGN,
        P.VERIFY_RESULTS_VIEW,
        P.VERIFY_MONITORING_VIEW,
        P.FORGE_COURSES_MANAGE,
    ])),
    service: AssessmentService = Depends(get_assessment_service),
):
    """List all active assessments for this tenant with question counts."""
    rows = service.get_all_assessments()
    return {"success": True, "data": rows}

# ---------------------------------------------------------------------------
# 3. GET /assessments/{asm_id} — full assessment with questions
# ---------------------------------------------------------------------------

def _is_verify_manager(current_user: dict) -> bool:
    if _is_platform_admin(_get_user_roles(current_user)):
        return True
    perms = current_user.get("permissions", {})
    mgmt_keys = (
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_ASSESS_ASSIGN,
        P.VERIFY_RESULTS_VIEW,
        P.VERIFY_RESULTS_MANAGE,
        P.VERIFY_MONITORING_VIEW,
    )
    if isinstance(perms, list):
        return any(k in perms for k in mgmt_keys)
    if isinstance(perms, dict):
        return any(bool(perms.get(k, False)) for k in mgmt_keys)
    return False


@router.get("/assessments/{asm_id}")
def get_assessment(
    asm_id: int,
    current_user: dict = Depends(get_current_user),
    service: AssessmentService = Depends(get_assessment_service),
):
    is_manager = _is_verify_manager(current_user)
    try:
        asm = service.get_assessment_for_user(asm_id, current_user["id"], is_manager=is_manager)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    if not asm:
        raise HTTPException(status_code=404, detail="Assessment not found")

    return {"success": True, "data": asm}

# ---------------------------------------------------------------------------
# 4. PUT /assessments/{asm_id} — update metadata & questions
# ---------------------------------------------------------------------------

@router.put("/assessments/{asm_id}")
def update_assessment(
    asm_id: int,
    body: AssessmentUpdate,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    service: AssessmentService = Depends(get_assessment_service),
):
    import json as _json

    if body.questions is not None:
        _validate_questions_payload(body.questions)

    SCALAR_FIELDS = {"title", "description", "type", "time_limit_minutes", "pass_score",
                     "shuffle_questions", "show_result_immediately", "is_adaptive"}

    updates: Dict[str, Any] = {}
    body_data = body.dict(exclude_unset=True)

    for k, v in body_data.items():
        if k in SCALAR_FIELDS and v is not None:
            updates[k] = v

    if "sections" in body_data and body_data["sections"] is not None:
        updates["sections"] = _json.dumps([s if isinstance(s, dict) else s.dict() for s in body_data["sections"]])

    questions_payload = None
    if "questions" in body_data and body_data["questions"] is not None:
        questions_payload = [q if isinstance(q, dict) else q.dict() for q in body_data["questions"]]

    try:
        updated = service.update_assessment(asm_id, updates, questions=questions_payload)
        if not updated:
            raise HTTPException(status_code=404, detail="Assessment not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to update assessment %s: %s", asm_id, e)
        raise HTTPException(status_code=500, detail="Something went wrong while updating the assessment.")

    return {"success": True, "message": "Assessment updated"}



# ---------------------------------------------------------------------------
# 5. DELETE /assessments/{asm_id} — soft delete
# ---------------------------------------------------------------------------

@router.delete("/assessments/{asm_id}")
def delete_assessment(
    asm_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    service: AssessmentService = Depends(get_assessment_service),
):
    try:
        success = service.delete_assessment(asm_id)
        if not success:
            raise HTTPException(status_code=404, detail="Assessment not found")
        return {"success": True, "message": "Assessment deleted"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to delete assessment %s: %s", asm_id, e)
        raise HTTPException(status_code=500, detail="Something went wrong while deleting the assessment. Please try again.")

# ---------------------------------------------------------------------------
# 6. PATCH /assessments/{asm_id}/status — update status
# ---------------------------------------------------------------------------

@router.patch("/assessments/{asm_id}/status")
def update_status(
    asm_id: int,
    body: StatusUpdate,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    service: AssessmentService = Depends(get_assessment_service),
):
    allowed = {"draft", "active", "inactive", "closed"}
    if body.status not in allowed:
        raise HTTPException(status_code=422, detail=f"Status must be one of {allowed}")

    try:
        success = service.update_status(asm_id, body.status)
        if not success:
            raise HTTPException(status_code=404, detail="Assessment not found")
        return {"success": True, "message": f"Status set to {body.status}"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to update status for assessment %s: %s", asm_id, e)
        raise HTTPException(status_code=500, detail="Something went wrong while updating the assessment status. Please try again.")

# ---------------------------------------------------------------------------
# 7. POST /assessments/{asm_id}/publish — set status=active
# ---------------------------------------------------------------------------

@router.post("/assessments/{asm_id}/publish")
def publish_assessment(
    asm_id: int,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
    service: AssessmentService = Depends(get_assessment_service),
):
    try:
        success = service.publish_assessment(asm_id)
        if not success:
            raise HTTPException(status_code=404, detail="Assessment not found")
        return {"success": True, "message": "Assessment published"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to publish assessment %s: %s", asm_id, e)
        raise HTTPException(status_code=500, detail="Something went wrong while publishing the assessment. Please try again.")

# ---------------------------------------------------------------------------
# 8. POST /import-questions — upload PDF/DOCX/TXT, AI-parse questions
# ---------------------------------------------------------------------------

@router.post("/import-questions")
async def import_questions(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_permission(P.VERIFY_QUESTIONS_MANAGE)),
):
    """Upload a file (PDF/DOCX/TXT) and AI-parse into structured questions."""
    content_type = file.content_type or ""
    filename = file.filename or ""
    raw_bytes = await file.read()

    text = ""
    try:
        if filename.lower().endswith(".pdf") or "pdf" in content_type:
            import fitz  # PyMuPDF
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
            text = "\n".join(page.get_text() for page in doc)
        else:
            # DOCX or plain text — try utf-8, fall back to latin-1
            try:
                text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text = raw_bytes.decode("latin-1")
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Could not extract text from file: {e}")

    if not text.strip():
        raise HTTPException(status_code=422, detail="No readable text found in the uploaded file.")

    # AI parse
    ai = AIAgents()
    system_prompt = """You are a question-extraction AI. Parse the text and return a list of structured questions.
Respond ONLY with valid JSON: {"questions": [{"question_text": "", "question_type": "mcq|written|coding", "options": [], "correct_answer": "", "marks": 1}]}"""
    prompt = f"Extract all questions from the following text:\n\n{text[:12000]}"
    result = await ai.ai.generate_json(prompt, system_prompt)
    questions = result.get("questions", [])

    return {"success": True, "data": questions, "message": f"{len(questions)} question(s) parsed"}

# ---------------------------------------------------------------------------
# 9. POST /import-url — import from URL (LeetCode or generic)
# ---------------------------------------------------------------------------

@router.post("/import-url")
async def import_from_url(
    body: ImportURLBody,
    current_user: dict = Depends(require_permission(P.VERIFY_QUESTIONS_MANAGE)),
):
    """Import question(s) from a URL. Supports LeetCode and general web pages (SSRF-guarded)."""
    url = body.url.strip()
    questions: List[Dict[str, Any]] = []

    title_slug = extract_leetcode_slug(url)
    if title_slug:
        qdata = await fetch_leetcode_question_data(title_slug)
        if not qdata:
            raise HTTPException(status_code=502, detail="Could not fetch problem from LeetCode")
        q = leetcode_payload_to_question(qdata, title_slug)
        while len(q["test_cases"]) < 1:
            q["test_cases"].append({"input": "", "expected_output": ""})
        questions.append(q)
    else:
        try:
            html = await safe_fetch_html(url)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Could not fetch URL: {e}")

        page_text = extract_plain_text_from_html(html, max_chars=10000)

        ai = AIAgents()
        system_prompt = """You are a question-extraction AI. Parse text scraped from a web page and extract assessment questions.
Respond ONLY with valid JSON: {"questions": [{"question_text": "", "question_type": "mcq|written|coding", "options": [], "correct_answer": "", "marks": 1}]}"""
        prompt = f"Extract questions from this webpage content:\n\n{page_text}"
        result = await ai.ai.generate_json(prompt, system_prompt)
        questions = result.get("questions", [])

    return {"success": True, "data": questions, "message": f"{len(questions)} question(s) imported"}

# ---------------------------------------------------------------------------
# 10. POST /questions/upload-image — upload question image
# ---------------------------------------------------------------------------

@router.post("/questions/upload-image")
async def upload_question_image(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_permission(P.VERIFY_QUESTIONS_MANAGE)),
):
    """Upload an image for a question. Tries S3 first, falls back to local."""
    raw = await file.read()
    ext = os.path.splitext(file.filename or "image.png")[1] or ".png"
    filename = f"{uuid.uuid4().hex}{ext}"

    if _HAS_S3:
        try:
            image_url = upload_to_s3(raw, f"uploads/questions/{filename}", content_type=file.content_type)
            return {"success": True, "data": {"image_url": image_url}}
        except Exception as e:
            logger.warning(f"S3 upload failed, falling back to local: {e}")

    # Local fallback
    save_dir = os.path.join(DATA_DIR, "uploads", "questions")
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, filename)
    with open(save_path, "wb") as f:
        f.write(raw)

    image_url = f"/uploads/questions/{filename}"
    return {"success": True, "data": {"image_url": image_url}}

# ---------------------------------------------------------------------------
# 11. POST /ai-generate-code — AI-generate coding question metadata
# ---------------------------------------------------------------------------

@router.post("/ai-generate-code")
async def ai_generate_code(
    body: AIGenerateCodeBody,
    current_user: dict = Depends(require_permission(P.VERIFY_QUESTIONS_MANAGE)),
):
    """Use AI to generate starter code, test cases, and language for a coding question."""
    ai = AIAgents()
    system_prompt = """You are an expert technical interviewer. Generate coding question metadata.
Respond ONLY with valid JSON matching this exact structure:
{
  "starter_code": "def solution():\\n    pass",
  "test_cases": [
    {"input": "...", "expected_output": "..."},
    {"input": "...", "expected_output": "..."},
    {"input": "...", "expected_output": "..."}
  ],
  "programming_language": "python"
}"""
    prompt = f"Generate {body.difficulty} coding question metadata for: {body.question_text}"
    result = await ai.ai.generate_json(prompt, system_prompt)

    # Ensure at least 3 test cases
    tcs = result.get("test_cases", [])
    while len(tcs) < 3:
        tcs.append({"input": "", "expected_output": ""})
    result["test_cases"] = tcs

    return {"success": True, "data": result}

# ---------------------------------------------------------------------------
# 12. POST /randomize-assessment — AI-randomize questions to prevent cheating
# ---------------------------------------------------------------------------

@router.post("/randomize-assessment")
async def randomize_assessment(
    body: RandomizeBody,
    current_user: dict = Depends(require_permission(P.VERIFY_QUESTIONS_MANAGE)),
):
    """Use AI to reword questions and shuffle MCQ options to prevent cheating."""
    if not body.questions:
        return {"success": True, "data": [], "message": "No questions to randomize"}

    ai = AIAgents()
    system_prompt = """You are an assessment anti-cheating AI. Rewrite each question with different wording (same concept and difficulty).
For MCQ questions, also shuffle the options (keep correct_answer pointing to the correct content, not index).
Respond ONLY with valid JSON: {"questions": [ ...same structure but reworded... ]}"""
    prompt = f"Randomize these assessment questions:\n\n{json.dumps(body.questions, default=str)}"
    result = await ai.ai.generate_json(prompt, system_prompt)

    randomized = result.get("questions", body.questions)
    return {"success": True, "data": randomized, "message": f"{len(randomized)} question(s) randomized"}


class BlueprintRequest(BaseModel):
    title: Optional[str] = None
    topic: Optional[str] = None
    job_role_id: Optional[int] = None
    target_skills: List[str] = []
    question_types: List[str] = ["mcq", "written", "coding"]
    total_questions: int = 8
    difficulty: str = "medium"


@router.post("/generate-blueprint")
async def generate_assessment_blueprint(
    body: BlueprintRequest,
    current_user: dict = Depends(require_permission(P.VERIFY_ASSESS_MANAGE)),
):
    """AI-generate a multi-section assessment blueprint from a role/topic/skills, reusing Question Bank items first."""
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    svc = VerifyAIService(tenant_id=current_user.get("tenant_id", "public"))
    try:
        blueprint = await svc.generate_assessment_blueprint(
            title=body.title,
            topic=body.topic,
            job_role_id=body.job_role_id,
            target_skills=body.target_skills,
            question_types=body.question_types,
            total_questions=body.total_questions,
            difficulty=body.difficulty,
        )
        return {"success": True, "data": blueprint}
    except Exception as exc:
        logger.exception("Blueprint generation failed: %s", exc)
        raise HTTPException(status_code=500, detail="AI blueprint generation failed. Please try again.")
