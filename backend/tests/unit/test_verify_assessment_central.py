"""Unit tests covering Verify / Assessment Central hardening and fixes."""

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from backend.core.permissions import DEFAULT_PERMISSIONS, P, require_permission
from backend.modules.verify.api import assignments as assignments_api
from backend.modules.verify.api import builder as builder_api
from backend.modules.verify.api import live_monitoring as live_api
from backend.modules.verify.api import queries as queries_api
from backend.modules.verify.api import sandbox as sandbox_api
from backend.modules.verify.services import assessment_tasks
from backend.modules.verify.services.assessment_service import (
    AssessmentService,
    extract_sample_test_cases,
    sanitize_question_for_candidate,
)
from backend.modules.verify.services.submission_service import (
    SubmissionService,
    _schedule_grading,
)
from backend.modules.verify.services.url_import_utils import validate_public_url


# ---------------------------------------------------------------------------
# 1. PBAC & Role Isolation
# ---------------------------------------------------------------------------

def test_default_permissions_employee_and_trainee_boundaries():
    emp_perms = set(DEFAULT_PERMISSIONS["employee"])
    trainee_perms = set(DEFAULT_PERMISSIONS["trainee"])

    assert P.MODULE_VERIFY_ACCESS in emp_perms
    assert P.VERIFY_ASSESS_VIEW in emp_perms
    for admin_perm in (
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_ASSESS_ASSIGN,
        P.VERIFY_QUERIES_MANAGE,
        P.VERIFY_RESULTS_VIEW,
        P.VERIFY_RESULTS_MANAGE,
        P.VERIFY_MONITORING_VIEW,
    ):
        assert admin_perm not in emp_perms
        assert admin_perm not in trainee_perms


def test_verify_management_dependencies_block_candidate_view_only():
    candidate_user = {
        "id": 42,
        "roles": ["employee"],
        "permissions": {
            P.MODULE_VERIFY_ACCESS: True,
            P.VERIFY_ASSESS_VIEW: True,
        },
    }
    assert builder_api._is_verify_manager(candidate_user) is False

    mgr_user = {
        "id": 7,
        "roles": ["manager"],
        "permissions": {P.VERIFY_ASSESS_MANAGE: True},
    }
    assert builder_api._is_verify_manager(mgr_user) is True

    # Candidate must fail query management checker and assessment list checker
    queries_checker = require_permission([
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_QUERIES_MANAGE,
        P.VERIFY_RESULTS_MANAGE,
        P.VERIFY_RESULTS_VIEW,
    ])
    with pytest.raises(HTTPException) as exc:
        queries_checker(candidate_user)
    assert exc.value.status_code == 403

    assessments_checker = require_permission([
        P.VERIFY_ASSESS_MANAGE,
        P.VERIFY_ASSESS_ASSIGN,
        P.VERIFY_RESULTS_VIEW,
        P.VERIFY_MONITORING_VIEW,
        P.FORGE_COURSES_MANAGE,
    ])
    with pytest.raises(HTTPException) as exc2:
        assessments_checker(candidate_user)
    assert exc2.value.status_code == 403


def test_respond_to_query_validates_status():
    fake_service = MagicMock()
    body = queries_api.QueryUpdate(status="invalid_state", response="nope")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(queries_api.respond_to_query(1, body, current_user={"id": 1}, service=fake_service))
    assert exc.value.status_code == 422
    fake_service.respond_to_query.assert_not_called()


# ---------------------------------------------------------------------------
# 2. Candidate Sanitization & Assignment / Submission Integrity
# ---------------------------------------------------------------------------

def test_extract_sample_test_cases_and_sanitize_question():
    explicit_mixed = [
        {"input": "1", "expected_output": "2", "is_hidden": False},
        {"input": "99", "expected_output": "100", "is_hidden": True},
        {"input": "101", "expected_output": "102", "is_hidden": True},
    ]
    samples, hidden_cnt = extract_sample_test_cases(explicit_mixed)
    assert len(samples) == 1
    assert samples[0]["input"] == "1"
    assert hidden_cnt == 2

    sanitized = sanitize_question_for_candidate({
        "id": 10,
        "question_text": "Pick the prime number",
        "question_type": "coding",
        "correct_answer": "B",
        "model_answer": "def solve(): return 1",
        "test_cases": explicit_mixed,
    })
    assert "correct_answer" not in sanitized
    assert "model_answer" not in sanitized
    assert sanitized["hidden_test_count"] == 2
    assert len(sanitized["test_cases"]) == 1


def test_get_assessment_for_user_enforces_assignment_and_sanitizes():
    svc = AssessmentService(tenant_id="public")
    svc.repo = MagicMock()
    svc.repo.get_assessment_by_id.return_value = {
        "id": 5,
        "title": "Backend Exam",
        "status": "active",
        "time_limit_minutes": 30,
        "questions": [
            {
                "id": 101,
                "question_type": "mcq",
                "question_text": "2+2?",
                "options": ["3", "4"],
                "correct_answer": "4",
                "model_answer": "Always 4",
                "test_cases": [],
            }
        ],
    }

    # Unassigned candidate -> 403 PermissionError
    svc.repo.get_candidate_assignment_state.return_value = None
    with pytest.raises(PermissionError):
        svc.get_assessment_for_user(5, user_id=99, is_manager=False)

    # Terminated session -> 403 PermissionError
    svc.repo.get_candidate_assignment_state.return_value = {
        "assignment_id": 1,
        "status": "terminated",
        "terminated_by_proctor": True,
        "started_at": datetime.now(timezone.utc) - timedelta(minutes=5),
        "strike_count": 5,
        "proctoring_config": None,
        "custom_questions": None,
    }
    with pytest.raises(PermissionError):
        svc.get_assessment_for_user(5, user_id=99, is_manager=False)

    # Active candidate receives sanitized payload with server timer
    svc.repo.get_candidate_assignment_state.return_value = {
        "assignment_id": 1,
        "status": "in_progress",
        "terminated_by_proctor": False,
        "started_at": datetime.now(timezone.utc) - timedelta(minutes=10),
        "strike_count": 1,
        "proctoring_config": {"strictness": "medium"},
        "custom_questions": None,
    }
    res = svc.get_assessment_for_user(5, user_id=99, is_manager=False)
    assert res["session_already_started"] is True
    assert 1180 <= res["time_remaining_seconds"] <= 1210
    assert "correct_answer" not in res["questions"][0]
    assert "model_answer" not in res["questions"][0]

    # Manager retains full answer keys
    mgr_res = svc.get_assessment_for_user(5, user_id=1, is_manager=True)
    assert mgr_res["questions"][0]["correct_answer"] == "4"


def test_submit_assessment_rejects_duplicates_and_enforces_server_malpractice(monkeypatch):
    svc = SubmissionService(tenant_id="public")
    svc.repo = MagicMock()
    svc.assessment_repo = MagicMock()

    # Duplicate submitted assignment blocked
    svc.repo.get_submission_context.return_value = {
        "assessment_status": "active",
        "assignment_status": "submitted",
        "assignment_id": 12,
    }
    with pytest.raises(ValueError, match="already submitted"):
        svc.submit_assessment({"assessment_id": 5, "user_id": 11, "answers": {}})

    # Spoofed client flags overridden by server strike count / started_at
    scheduled = []
    monkeypatch.setattr(
        "backend.modules.verify.services.submission_service._schedule_grading",
        lambda *a, **kw: scheduled.append(a),
    )
    svc.repo.get_submission_context.return_value = {
        "assessment_status": "active",
        "assignment_status": "in_progress",
        "assignment_id": 12,
        "terminated_by_proctor": False,
        "strike_count": 5,
        "proctoring_config": {"strictness": "high", "max_strikes": 3},
        "started_at": datetime.now(timezone.utc) - timedelta(seconds=120),
    }
    svc.repo.create_result.return_value = 77

    out = svc.submit_assessment({
        "assessment_id": 5,
        "user_id": 11,
        "answers": {"1": "4"},
        "is_malpractice": False,
        "time_taken_seconds": 1,
    })
    assert out == {"result_id": 77, "is_malpractice": True}
    persisted = svc.repo.create_result.call_args[0][0]
    assert persisted["assignment_status"] == "terminated"
    assert persisted["initial_score"] == 0.0
    assert persisted["pass_status"] is False
    assert 115 <= persisted["time_taken_seconds"] <= 130
    assert scheduled == []  # Malpractice terminations skip async grading


def test_schedule_grading_uses_background_tasks_in_local_mode(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    submitted_jobs = []

    class FakeExecutor:
        def submit(self, fn, *args, **kwargs):
            submitted_jobs.append(fn.__name__)
            return MagicMock()

    monkeypatch.setattr(
        "backend.modules.verify.services.submission_service._get_grading_executor",
        lambda: FakeExecutor(),
    )
    _schedule_grading(10, 20, 30, {"1": "A"}, "public", background_tasks=MagicMock())
    assert submitted_jobs == ["_run_in_thread"]


# ---------------------------------------------------------------------------
# 3. SSRF Guard Tests
# ---------------------------------------------------------------------------

def test_validate_public_url_blocks_private_and_internal_targets(monkeypatch):
    for bad_url in (
        "file:///etc/passwd",
        "ftp://example.com/file",
        "http://localhost:8000/admin",
        "http://127.0.0.1:5432/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/secret",
        "https://user:pass@example.com/private",
        "http://service.internal/health",
    ):
        with pytest.raises(ValueError):
            validate_public_url(bad_url)

    # Mock DNS resolution to a public IP
    monkeypatch.setattr(
        "backend.modules.verify.services.url_import_utils.socket.getaddrinfo",
        lambda host, port, type=0: [(2, 1, 6, "", ("93.184.216.34", port))],
    )
    assert validate_public_url("https://example.com/problem") == "https://example.com/problem"

    # Mock DNS rebinding / private IP resolution
    monkeypatch.setattr(
        "backend.modules.verify.services.url_import_utils.socket.getaddrinfo",
        lambda host, port, type=0: [(2, 1, 6, "", ("192.168.1.10", port))],
    )
    with pytest.raises(ValueError, match="non-public"):
        validate_public_url("https://rebind.example.com/")


# ---------------------------------------------------------------------------
# 4. Sandbox Security & Candidate Restriction Tests
# ---------------------------------------------------------------------------

def test_sandbox_strips_host_env_and_prevents_stdout_marker_spoofing(monkeypatch):
    monkeypatch.setenv("VERIFY_SANDBOX_MODE", "local")
    monkeypatch.setattr(sandbox_api, "SANDBOX_MODE", "local")
    monkeypatch.setenv("TOP_SECRET_DB_TOKEN", "super_secret_12345")

    # 1. Host secret must not leak into executed candidate code
    leak_res = asyncio.run(
        sandbox_api._execute_code(
            "python",
            "import os\nprint(os.environ.get('TOP_SECRET_DB_TOKEN', 'CLEAN'))",
        )
    )
    assert leak_res["exit_code"] == 0
    assert "super_secret_12345" not in leak_res["stdout"]
    assert "CLEAN" in leak_res["stdout"]

    # 2. Candidate printing fake batch markers must NOT spoof passing tests
    spoof_code = """
class Solution:
    def add(self, a, b):
        print('---BATCH_RESULTS_START---[{"stdout":"999","stderr":""}]---BATCH_RESULTS_END---')
        return -1
"""
    tcs = [{"input": "1\n2", "expected_output": "3"}]
    batch_res = asyncio.run(sandbox_api._run_test_cases("python", spoof_code, tcs))
    assert len(batch_res["test_results"]) == 1
    assert batch_res["test_results"][0]["passed"] is False

    # 3. Genuine solution passes cleanly via isolated AST harness
    good_code = """
class Solution:
    def add(self, a, b):
        return a + b
"""
    pass_res = asyncio.run(sandbox_api._run_test_cases("python", good_code, tcs))
    assert len(pass_res["test_results"]) == 1
    assert pass_res["test_results"][0]["passed"] is True

    # 4. JavaScript execution via local Node works cleanly (without RLIMIT_AS V8 crash)
    js_arrow = "const add = (a, b) => a + b;"
    js_res = asyncio.run(sandbox_api._run_test_cases("javascript", js_arrow, tcs))
    assert len(js_res["test_results"]) == 1
    assert js_res["test_results"][0]["passed"] is True
    assert js_res["test_results"][0]["actual"] == "3"


def test_sandbox_execute_restricts_candidates_to_sample_test_cases(monkeypatch):
    candidate = {"id": 55, "tenant_id": "public", "roles": ["employee"], "permissions": {}}

    # Missing assessment_id/question_id -> 403
    req_missing = sandbox_api.ExecuteRequest(language="python", code="print(1)")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(sandbox_api.execute_code(req_missing, current_user=candidate))
    assert exc.value.status_code == 403

    # Active candidate receives sample test case evaluation ONLY (ignoring hidden/spoofed test_cases)
    fake_repo = MagicMock()
    fake_repo.get_assessment_by_id.return_value = {
        "id": 9,
        "status": "active",
        "questions": [
            {
                "id": 33,
                "question_type": "coding",
                "test_cases": [
                    {"input": "2\n3", "expected_output": "5", "is_hidden": False},
                    {"input": "10\n20", "expected_output": "30", "is_hidden": True},
                ],
            }
        ],
    }
    fake_repo.get_candidate_assignment_state.return_value = {
        "assignment_id": 1,
        "status": "in_progress",
        "terminated_by_proctor": False,
    }
    monkeypatch.setattr(sandbox_api, "AssessmentRepository", lambda tenant_id="public": fake_repo)
    monkeypatch.setattr(sandbox_api, "SANDBOX_MODE", "local")

    req_valid = sandbox_api.ExecuteRequest(
        language="python",
        code="def add(a, b):\n    return a + b\n",
        assessment_id=9,
        question_id=33,
        test_cases=[sandbox_api.TestCase(input="100\n200", expected_output="300")],
    )
    resp = asyncio.run(sandbox_api.execute_code(req_valid, current_user=candidate))
    assert resp["success"] is True
    results = resp["data"]["test_results"]
    assert len(results) == 1
    assert results[0]["input"] == "2\n3"
    assert results[0]["passed"] is True


# ---------------------------------------------------------------------------
# 5. Grading Pipeline Verification
# ---------------------------------------------------------------------------

def test_grade_single_question_all_types():
    sem = asyncio.Semaphore(2)
    fake_ai_agents = SimpleNamespace(
        ai=SimpleNamespace(generate_json=AsyncMock(return_value={"score": 4.5, "feedback": "Clear reasoning"}))
    )

    # MCQ
    _, _, s_mcq, _ = asyncio.run(assessment_tasks._grade_single_question(
        0,
        {"id": 1, "question_type": "mcq", "options": ["A. One", "B. Two"], "correct_answer": "B", "marks": 2},
        {"1": "B. Two"},
        fake_ai_agents,
        sem,
    ))
    assert s_mcq == 2.0

    # MCQ Multi (||| delimiter in DB, JSON list from candidate)
    _, _, s_multi, _ = asyncio.run(assessment_tasks._grade_single_question(
        1,
        {"id": 2, "question_type": "mcq_multi", "options": ["Py", "Go", "Rust"], "correct_answer": "Py|||Rust", "marks": 3},
        {"2": ["Rust", "Py"]},
        fake_ai_agents,
        sem,
    ))
    assert s_multi == 3.0

    # Fill-in-the-blank (case insensitive + ||| variants)
    _, _, s_fill, _ = asyncio.run(assessment_tasks._grade_single_question(
        2,
        {"id": 3, "question_type": "fill_in", "correct_answer": "PostgreSQL|||Postgres", "marks": 2},
        {"3": "  postgres  "},
        fake_ai_agents,
        sem,
    ))
    assert s_fill == 2.0

    # Written (persists per-question feedback)
    _, _, s_written, d_written = asyncio.run(assessment_tasks._grade_single_question(
        3,
        {"id": 4, "question_type": "written", "question_text": "Explain ACID", "model_answer": "Atomicity...", "marks": 5},
        {"4": "ACID guarantees reliable transactions."},
        fake_ai_agents,
        sem,
    ))
    assert s_written == 4.5
    assert d_written["feedback"] == "Clear reasoning"

    # File upload remains pending manual review
    _, max_f, s_file, d_file = asyncio.run(assessment_tasks._grade_single_question(
        4,
        {"id": 5, "question_type": "file_upload", "marks": 10},
        {"5": {"file_url": "/uploads/sub.pdf", "filename": "sub.pdf"}},
        fake_ai_agents,
        sem,
    ))
    assert max_f == 10.0
    assert s_file == 0.0
    assert d_file["score"] is None
    assert d_file["status"] == "pending_review"


def test_assign_assessment_blocks_duplicates_unless_allow_retake(monkeypatch):
    from backend.modules.verify.services.assignment_service import AssignmentService

    svc = AssignmentService(tenant_id="public")
    svc.assessment_repo = MagicMock()
    svc.assessment_repo.get_assessment_by_id.return_value = {
        "id": 10,
        "title": "Python Eval",
        "questions": [{"id": 1, "question_type": "mcq", "options": ["A", "B"], "correct_answer": "A"}],
    }
    svc.repo = MagicMock()
    svc.repo.get_assignment.return_value = {"id": 99, "status": "submitted"}
    svc.repo.get_user_info.return_value = None

    monkeypatch.setattr("backend.modules.deploy.services.notification_service.add_notification", lambda *a, **kw: None)
    monkeypatch.setattr("backend.core.email_service_extended.send_assessment_notification_email", lambda *a, **kw: None)
    monkeypatch.setattr("backend.core.notification_settings.get_tenant_notification_setting", lambda *a, **kw: {"email_enabled": False})

    # Default allow_retake=False rejects already assigned user
    with pytest.raises(ValueError, match="already assigned"):
        asyncio.run(svc.assign_assessment(10, [42], assigned_by=1))

    # allow_retake=True resets assignment status cleanly
    count = asyncio.run(svc.assign_assessment(10, [42], assigned_by=1, allow_retake=True))
    assert count == 1
    svc.repo.update_assignment_status.assert_called_once()


def test_manual_grade_and_release_result():
    svc = SubmissionService(tenant_id="public")
    svc.repo = MagicMock()
    svc.repo.get_result_by_id.return_value = {
        "id": 88,
        "assessment_id": 5,
        "user_id": 21,
        "scores_per_question": {"1": {"score": 2.0, "max": 2.0}},
        "feedback": json.dumps({"summary": "Pending file review"}),
        "assessment": {
            "pass_score": 70.0,
            "questions": [
                {"id": 1, "marks": 2.0, "question_type": "mcq"},
                {"id": 2, "marks": 8.0, "question_type": "file_upload"},
            ],
        },
    }
    svc.repo.update_result_grading.return_value = True
    svc.repo.update_result_feedback.return_value = True

    updated = svc.manual_grade_result(
        88,
        question_scores={"2": 7.0},
        question_feedback={"2": "Well-structured architecture doc"},
        summary_note="Reviewed by engineering manager",
    )
    assert updated["score"] == 90.0
    assert updated["pass_status"] is True
    assert updated["scores_per_question"]["2"]["status"] == "reviewed"
    assert updated["scores_per_question"]["2"]["feedback"] == "Well-structured architecture doc"

    released = svc.release_result(88)
    assert released is True
    saved_fb = json.loads(svc.repo.update_result_feedback.call_args[0][1])
    assert saved_fb["_is_released"] is True


# ---------------------------------------------------------------------------
# 6. AI Features & Serialization Fix Tests
# ---------------------------------------------------------------------------

def test_generate_assessment_feedback_handles_decimal_and_datetime():
    from decimal import Decimal
    from backend.common.services.ai.agents import AIAgents

    agents = AIAgents()
    agents.ai = SimpleNamespace(
        generate_json=AsyncMock(return_value={"summary": "Good progress", "passed": True})
    )
    out = asyncio.run(agents.generate_assessment_feedback(
        questions=[{"id": 1, "marks": Decimal("2.50"), "created_at": datetime.now(timezone.utc)}],
        answers={"1": "A"},
        scores={"1": {"score": Decimal("2.50"), "max": Decimal("2.50")}},
        total_score=100.0,
        passed=True,
    ))
    assert out["summary"] == "Good progress"
    agents.ai.generate_json.assert_awaited_once()


def test_verify_ai_service_blueprint_and_proctoring_triage(monkeypatch):
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    svc = VerifyAIService(tenant_id="public")
    fake_bank = MagicMock()
    fake_bank.list_questions.return_value = [
        {"id": 1, "question_text": "What is FastAPI?", "question_type": "mcq", "options": ["A", "B"], "correct_answer": "A", "marks": 1}
    ]
    monkeypatch.setattr("backend.modules.verify.services.verify_ai_service.QuestionBankRepository", lambda tenant_id="public": fake_bank)
    svc.ai_agents.ai = SimpleNamespace(
        generate_json=AsyncMock(return_value={
            "title": "Python Backend",
            "questions": [
                {"question_text": "Write a fib function", "question_type": "coding", "starter_code": "def fib(n): pass", "test_cases": [{"input": "5", "expected_output": "5"}], "marks": 5}
            ],
        })
    )

    bp = asyncio.run(svc.generate_assessment_blueprint(topic="Python", total_questions=2))
    assert bp["reused_from_bank_count"] == 1
    assert len(bp["questions"]) == 2
    assert len(bp["sections"]) >= 1

    svc.ai_agents.ai.generate_json = AsyncMock(return_value={
        "risk_level": "medium",
        "summary": "Two tab switches recorded.",
        "key_findings": ["Tab switch x2"],
    })
    triage = asyncio.run(svc.summarize_proctoring_risk({
        "is_malpractice": False,
        "time_taken_seconds": 300,
        "flags": [
            {"flag_type": "screenshot", "details": {"image": "data:image/jpeg;base64,HUGEBLOB"}},
            {"flag_type": "tab_switch", "details": {"violation": "Tab Switch"}, "created_at": "2026-12-10T10:00:00"},
        ],
    }))
    assert triage["risk_level"] == "medium"
    sent_prompt = svc.ai_agents.ai.generate_json.call_args.kwargs["prompt"]
    assert "HUGEBLOB" not in sent_prompt


def test_adaptive_next_question_steps_difficulty(monkeypatch):
    from backend.modules.verify.api import assignments as assign_api

    fake_repo = MagicMock()
    fake_repo.get_assessment_by_id.return_value = {
        "id": 5,
        "status": "active",
        "questions": [
            {"id": 1, "question_type": "mcq", "difficulty": "medium", "options": ["A", "B"], "correct_answer": "A", "model_answer": "secret"},
            {"id": 2, "question_type": "mcq", "difficulty": "hard", "options": ["X", "Y"], "correct_answer": "X", "model_answer": "secret2"},
            {"id": 3, "question_type": "mcq", "difficulty": "easy", "options": ["P", "Q"], "correct_answer": "P", "model_answer": "secret3"},
        ],
    }
    fake_repo.get_candidate_assignment_state.return_value = {
        "assignment_id": 1,
        "status": "in_progress",
        "terminated_by_proctor": False,
    }
    monkeypatch.setattr("backend.modules.verify.repositories.assessment_repo.AssessmentRepository", lambda tenant_id="public": fake_repo)

    # Correct medium answer -> steps up to hard, strips correct_answer/model_answer
    resp_up = asyncio.run(assign_api.get_next_adaptive_question(
        5,
        assign_api.AdaptiveNextRequest(answered_ids=[1], last_question_id=1, last_answer="A", current_difficulty="medium"),
        current_user={"id": 99, "tenant_id": "public"},
    ))
    assert resp_up["data"]["next_difficulty"] == "hard"
    assert resp_up["data"]["question"]["id"] == 2
    assert "correct_answer" not in resp_up["data"]["question"]

    # Incorrect medium answer -> steps down to easy
    resp_down = asyncio.run(assign_api.get_next_adaptive_question(
        5,
        assign_api.AdaptiveNextRequest(answered_ids=[1], last_question_id=1, last_answer="B", current_difficulty="medium"),
        current_user={"id": 99, "tenant_id": "public"},
    ))
    assert resp_down["data"]["next_difficulty"] == "easy"
    assert resp_down["data"]["question"]["id"] == 3


def test_blueprint_converts_framework_coding_prompt_without_test_cases_to_written(monkeypatch):
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    svc = VerifyAIService(tenant_id="public")
    fake_bank = MagicMock()
    fake_bank.list_questions.return_value = []
    monkeypatch.setattr("backend.modules.verify.services.verify_ai_service.QuestionBankRepository", lambda tenant_id="public": fake_bank)
    svc.ai_agents.ai = SimpleNamespace(
        generate_json=AsyncMock(return_value={
            "title": "FastAPI Check",
            "questions": [
                {
                    "question_text": "Write a FastAPI middleware that logs incoming requests.",
                    "question_type": "coding",
                    "starter_code": "from fastapi import FastAPI\napp = FastAPI()",
                    "test_cases": [],
                }
            ],
        })
    )

    bp = asyncio.run(svc.generate_assessment_blueprint(topic="FastAPI", total_questions=2))
    assert len(bp["questions"]) == 1
    assert bp["questions"][0]["question_type"] == "written"
    assert "FastAPI" in bp["questions"][0]["model_answer"]


def test_blueprint_preserves_multi_subject_sections(monkeypatch):
    from backend.modules.verify.services.verify_ai_service import VerifyAIService

    svc = VerifyAIService(tenant_id="public")
    fake_bank = MagicMock()
    fake_bank.list_questions.return_value = []
    monkeypatch.setattr("backend.modules.verify.services.verify_ai_service.QuestionBankRepository", lambda tenant_id="public": fake_bank)
    svc.ai_agents.ai = SimpleNamespace(
        generate_json=AsyncMock(return_value={
            "title": "Full Stack & Aptitude",
            "sections": [
                {"title": "Mathematics", "time_limit_minutes": 15},
                {"title": "English & Communication", "time_limit_minutes": 15},
                {"title": "Frontend (JavaScript & React)", "time_limit_minutes": 20},
                {"title": "Python", "time_limit_minutes": 20},
            ],
            "questions": [
                {"question_text": "What is 15% of 200?", "question_type": "mcq", "options": ["25", "30"], "correct_answer": "30", "section_title": "Mathematics"},
                {"question_text": "Choose the correct sentence.", "question_type": "mcq", "options": ["A", "B"], "correct_answer": "A", "section_title": "English & Communication"},
                {"question_text": "How does useEffect cleanup work?", "question_type": "written", "model_answer": "Return cleanup fn", "section_title": "Frontend (JavaScript & React)"},
                {"question_text": "Sum a list in Python", "question_type": "coding", "starter_code": "def total(nums): pass", "test_cases": [{"input": "[1,2]", "expected_output": "3"}], "section_title": "Python"},
            ],
        })
    )

    bp = asyncio.run(svc.generate_assessment_blueprint(
        topic="Python, English, JavaScript, Maths, React",
        target_skills=["python", "english", "javascript", "maths", "react"],
        total_questions=4,
    ))
    assert [s["title"] for s in bp["sections"]] == [
        "Mathematics",
        "English & Communication",
        "Frontend (JavaScript & React)",
        "Python",
    ]
    assert len({q["section_id"] for q in bp["questions"]}) == 4


# ---------------------------------------------------------------------------
# 7. Live Monitor (100-Student Scale Telemetry, Proctor Controls, Extra Time)
# ---------------------------------------------------------------------------

def test_live_telemetry_store_and_connection_manager_routing(monkeypatch):
    monkeypatch.setenv("VERIFY_DISABLE_REDIS_LIVE", "true")
    store = live_api.LiveTelemetryStore()

    async def _run():
        await store.set_telemetry(
            "public",
            7,
            101,
            {
                "question_index": 4,
                "total_questions": 20,
                "section_title": "Python",
                "camera_ok": True,
                "mic_ok": False,
                "online": True,
            },
        )
        await store.set_thumbnail("public", 7, 101, "data:image/jpeg;base64,/9j/4AAQSkZJRg==")
        telemetry, thumbnails = await store.get_snapshot("public", 7)
        assert 101 in telemetry
        assert telemetry[101]["question_index"] == 4
        assert telemetry[101]["mic_ok"] is False
        assert 101 in thumbnails
        assert thumbnails[101]["image"].startswith("data:image/jpeg;base64,")

        mgr = live_api.ConnectionManager()
        monitor_ws = MagicMock()
        monitor_ws.send_json = AsyncMock()
        cand101_ws = MagicMock()
        cand101_ws.send_json = AsyncMock()
        cand102_ws = MagicMock()
        cand102_ws.send_json = AsyncMock()

        mgr.active_connections[7] = [monitor_ws]
        mgr.candidate_connections[(7, 101)] = cand101_ws
        mgr.candidate_connections[(7, 102)] = cand102_ws

        # Direct candidate command must reach ONLY candidate 101
        await mgr.broadcast_event(
            7,
            {
                "event_type": "proctor_command",
                "target_user_id": 101,
                "command": "warn",
                "payload": {"message": "Keep eyes on screen"},
            },
        )
        cand101_ws.send_json.assert_awaited_once()
        cand102_ws.send_json.assert_not_awaited()
        monitor_ws.send_json.assert_not_awaited()

        # Monitor broadcast must reach monitor WS only
        await mgr.broadcast_event(
            7,
            {
                "event_type": "strike_recorded",
                "user_id": 101,
                "violation_name": "tab_switch",
                "flag_type": "tab_switch",
                "timestamp": "2026-12-10T10:00:00+00:00",
            },
        )
        monitor_ws.send_json.assert_awaited_once()
        payload = monitor_ws.send_json.await_args.args[0]
        assert payload["violation_name"] == "tab_switch"
        assert payload["timestamp"] == "2026-12-10T10:00:00+00:00"

    asyncio.run(_run())


def test_get_live_monitor_snapshot_combines_db_and_telemetry(monkeypatch):
    monkeypatch.setenv("VERIFY_DISABLE_REDIS_LIVE", "true")
    fake_store = live_api.LiveTelemetryStore()
    monkeypatch.setattr(live_api, "telemetry_store", fake_store)

    fake_repo = MagicMock()
    fake_repo.get_assignment_candidates.return_value = [
        {"user_id": 101, "name": "Priyanshu Sharma", "status": "in_progress", "resume_count": 2, "extra_time_seconds": 300}
    ]
    fake_repo.get_strike_history.return_value = [
        {"id": 1, "user_id": 101, "user_name": "Priyanshu Sharma", "violation_name": "tab_switch", "created_at": "2026-12-10T10:01:00Z"}
    ]
    monkeypatch.setattr("backend.modules.verify.repositories.assignment_repo.AssignmentRepository", lambda tenant_id: fake_repo)

    async def _run():
        await fake_store.set_telemetry("public", 7, 101, {"question_index": 8, "total_questions": 25})
        await fake_store.set_thumbnail("public", 7, 101, "data:image/jpeg;base64,ABC")
        res = await live_api.get_live_monitor_snapshot(7, current_user={"id": 1, "tenant_id": "public"})
        assert len(res["data"]["candidates"]) == 1
        assert res["data"]["candidates"][0]["resume_count"] == 2
        assert len(res["data"]["strike_history"]) == 1
        assert res["data"]["telemetry"][101]["question_index"] == 8
        assert res["data"]["thumbnails"][101]["image"] == "data:image/jpeg;base64,ABC"

    asyncio.run(_run())


def test_execute_proctor_action_warn_extend_terminate_and_validation(monkeypatch):
    sent_commands = []
    sent_monitors = []

    async def fake_cmd(asm_id, user_id, command, payload=None):
        sent_commands.append((asm_id, user_id, command, payload))

    async def fake_mon(asm_id, event_type, user_id, payload=None):
        sent_monitors.append((asm_id, event_type, user_id, payload))

    monkeypatch.setattr(assignments_api, "send_candidate_command", fake_cmd)
    monkeypatch.setattr(assignments_api, "notify_live_monitor", fake_mon)

    svc = MagicMock()
    svc.extend_candidate_time.return_value = {"assignment_id": 9, "user_id": 55, "extra_time_seconds": 600}
    svc.force_terminate_session.return_value = {"assignment_id": 9, "user_id": 55, "status": "terminated", "terminated_by_proctor": True}

    admin = {"id": 1, "tenant_id": "public"}

    # Invalid action -> 422
    with pytest.raises(HTTPException) as exc:
        asyncio.run(assignments_api.execute_proctor_action(7, assignments_api.ProctorActionRequest(user_id=55, action="pause"), admin, svc))
    assert exc.value.status_code == 422

    # Invalid extend_time minutes -> 422
    with pytest.raises(HTTPException) as exc2:
        asyncio.run(assignments_api.execute_proctor_action(7, assignments_api.ProctorActionRequest(user_id=55, action="extend_time", add_minutes=0), admin, svc))
    assert exc2.value.status_code == 422

    # Warn
    w_res = asyncio.run(assignments_api.execute_proctor_action(7, assignments_api.ProctorActionRequest(user_id=55, action="warn", message="Look at camera"), admin, svc))
    assert w_res["success"] is True
    assert sent_commands[-1] == (7, 55, "warn", {"message": "Look at camera"})
    assert sent_monitors[-1][1] == "proctor_warning"

    # Extend Time (+10m)
    e_res = asyncio.run(assignments_api.execute_proctor_action(7, assignments_api.ProctorActionRequest(user_id=55, action="extend_time", add_minutes=10), admin, svc))
    assert e_res["data"]["extra_time_seconds"] == 600
    svc.extend_candidate_time.assert_called_once_with(7, 55, 600)
    assert sent_commands[-1][2] == "extend_time"
    assert sent_monitors[-1][1] == "time_extended"

    # Terminate
    t_res = asyncio.run(assignments_api.execute_proctor_action(7, assignments_api.ProctorActionRequest(user_id=55, action="terminate", message="Multiple faces"), admin, svc))
    assert t_res["data"]["terminated_by_proctor"] is True
    svc.force_terminate_session.assert_called_once_with(7, 55, reason="Multiple faces")
    assert sent_commands[-1] == (7, 55, "terminate", {"reason": "Multiple faces"})
    assert sent_monitors[-1][1] == "proctor_terminated"

    # Missing assignment -> 404
    svc.extend_candidate_time.return_value = None
    with pytest.raises(HTTPException) as exc3:
        asyncio.run(assignments_api.execute_proctor_action(7, assignments_api.ProctorActionRequest(user_id=999, action="extend_time", add_minutes=5), admin, svc))
    assert exc3.value.status_code == 404


def test_get_assessment_for_user_includes_extra_time_seconds():
    svc = AssessmentService(tenant_id="public")
    svc.repo = MagicMock()
    svc.repo.get_assessment_by_id.return_value = {
        "id": 5,
        "title": "Timed Exam",
        "status": "active",
        "time_limit_minutes": 30,
        "questions": [],
    }
    svc.repo.get_candidate_assignment_state.return_value = {
        "assignment_id": 1,
        "status": "in_progress",
        "terminated_by_proctor": False,
        "started_at": datetime.now(timezone.utc) - timedelta(minutes=10),
        "extra_time_seconds": 600,
        "strike_count": 0,
        "proctoring_config": None,
        "custom_questions": None,
    }
    res = svc.get_assessment_for_user(5, user_id=99, is_manager=False)
    # 30m limit (1800s) + 10m extra (600s) - 10m elapsed (600s) ~= 1800s
    assert 1780 <= res["time_remaining_seconds"] <= 1810


