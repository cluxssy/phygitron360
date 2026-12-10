"""
Phygitron 360 — Verify Module: Code Sandbox API
================================================
Code execution engine supporting Python, JavaScript, Java, C++.

Security & Isolation:
  - Production / Judge0 mode routes execution off the application host.
  - Local fallback strips host environment variables (no DB/API secrets exposed),
    enforces concurrency limits and POSIX resource limits, and runs candidate code
    in an isolated runner harness with nonce-authenticated output rather than
    spoofable stdout markers.
  - Candidate callers of /execute must hold an active coding assessment session
    and run only against server-side sample test cases or custom stdin.
"""
import asyncio
import ast
import base64
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.core.dependencies import get_current_user, require_permission
from backend.core.permissions import P, _get_user_roles, _is_platform_admin
from backend.common.services.ai.agents import AIAgents
from backend.modules.verify.repositories.assessment_repo import AssessmentRepository
from backend.modules.verify.services.assessment_service import extract_sample_test_cases

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/verify/sandbox", tags=["Verify - Sandbox"])

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

JUDGE0_URL = os.getenv("JUDGE0_URL", "https://ce.judge0.com").rstrip("/")
SANDBOX_MODE = os.getenv("VERIFY_SANDBOX_MODE", "auto").strip().lower()  # auto | judge0 | local

JUDGE0_LANG = {
    "python": 71,
    "javascript": 63,
    "java": 62,
    "cpp": 54,
    "c": 50,
}

LANGUAGE_ALIASES = {
    "python3": "python",
    "py": "python",
    "js": "javascript",
    "node": "javascript",
    "c++": "cpp",
    "c_cpp": "cpp",
    "golang": "go",
    "go": "go",
}

BATCH_RESULTS_START = "---BATCH_RESULTS_START---"
BATCH_RESULTS_END = "---BATCH_RESULTS_END---"

EXEC_TIMEOUT = 15          # seconds for local execution
MAX_CODE_BYTES = 64_000    # 64 KB code cap
MAX_TEST_CASES = 50
MAX_CONCURRENT_EXECS = int(os.getenv("SANDBOX_MAX_CONCURRENT", "4"))

_EXEC_SEMAPHORE: Optional[asyncio.Semaphore] = None


def _get_exec_semaphore() -> asyncio.Semaphore:
    global _EXEC_SEMAPHORE
    if _EXEC_SEMAPHORE is None:
        _EXEC_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_EXECS)
    return _EXEC_SEMAPHORE


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class TestCase(BaseModel):
    input: str = ""
    expected_output: str = ""


class ExecuteRequest(BaseModel):
    language: str
    code: str
    stdin: Optional[str] = ""
    test_cases: Optional[List[TestCase]] = None
    assessment_id: Optional[int] = None
    question_id: Optional[int] = None


class GenerateCodingMetaRequest(BaseModel):
    question_text: str
    difficulty: Optional[str] = "medium"


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------

def _normalize_language(language: str) -> str:
    lang = (language or "").lower().strip()
    return LANGUAGE_ALIASES.get(lang, lang)


def _prepare_test_cases(test_cases) -> List[Dict]:
    """Ensure list of {input, expected_output} dicts."""
    out = []
    for tc in (test_cases or [])[:MAX_TEST_CASES]:
        if isinstance(tc, dict):
            out.append({
                "input": str(tc.get("input", "")),
                "expected_output": str(tc.get("expected_output", "")),
            })
        elif hasattr(tc, "input"):
            out.append({
                "input": str(tc.input),
                "expected_output": str(tc.expected_output),
            })
    return out


def _compact_json(value) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _normalize_output_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize_compare_value(value: str) -> str:
    """Normalize output for comparison: try JSON parse, then ast.literal_eval, then stripped string."""
    v = _normalize_output_text(value)
    try:
        parsed = json.loads(v)
        return _compact_json(parsed)
    except Exception:
        pass
    try:
        parsed = ast.literal_eval(v)
        return _compact_json(parsed)
    except Exception:
        pass
    return v.lower().strip()


# ---------------------------------------------------------------------------
# Entry-point extraction (AST-based with safe fallback)
# ---------------------------------------------------------------------------

def _extract_python_entry(code: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Return (func_name, class_name) using Python's AST.
    Prefers `class Solution`'s primary public method, otherwise the last top-level public function.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        func_matches = list(re.finditer(r"^\s*def\s+([a-zA-Z0-9_]+)\s*\(", code, re.MULTILINE))
        if not func_matches:
            return None, None
        class_matches = list(re.finditer(r"^\s*class\s+([a-zA-Z0-9_]+)\s*[\(:]", code, re.MULTILINE))
        return func_matches[-1].group(1), (class_matches[-1].group(1) if class_matches else None)

    solution_cls = None
    top_funcs: List[str] = []
    last_cls: Optional[Tuple[str, List[str]]] = None

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [
                n.name for n in node.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")
            ]
            if node.name == "Solution" and methods:
                solution_cls = (node.name, methods)
            elif methods:
                last_cls = (node.name, methods)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            top_funcs.append(node.name)

    if solution_cls:
        return solution_cls[1][0], solution_cls[0]
    if top_funcs:
        return top_funcs[-1], None
    if last_cls:
        return last_cls[1][0], last_cls[0]
    return None, None


def _extract_javascript_entry(code: str) -> Optional[str]:
    """Return the last defined function name in JS code."""
    patterns = [
        r"(?:^|\n)\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([a-zA-Z0-9_]+)\s*\(",
        r"(?:^|\n)\s*(?:export\s+)?(?:const|let|var)\s+([a-zA-Z0-9_]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[a-zA-Z0-9_]+)\s*=>",
        r"(?:^|\n)\s*(?:export\s+)?(?:const|let|var)\s+([a-zA-Z0-9_]+)\s*=\s*(?:async\s*)?function\s*\(",
    ]
    matches = []
    for pattern in patterns:
        matches.extend(re.finditer(pattern, code))
    if not matches:
        return None
    matches.sort(key=lambda m: m.start())
    return matches[-1].group(1)


def _supports_batch_harness(code: str, language: str) -> bool:
    if language == "python":
        return _extract_python_entry(code)[0] is not None
    if language == "javascript":
        return _extract_javascript_entry(code) is not None
    return False


# ---------------------------------------------------------------------------
# Harness builders (base64 payload + nonce markers + stdout capture)
# ---------------------------------------------------------------------------

def wrap_code_for_execution(
    code: str,
    language: str,
    test_cases: list = None,
    nonce: Optional[str] = None,
) -> str:
    """
    Build a combined execution script (primarily for remote Judge0 runs).
    Test cases are base64-encoded so special strings cannot inject syntax, and
    a per-run nonce protects the result delimiters.
    """
    test_cases = test_cases or []
    run_nonce = nonce or secrets.token_hex(12)
    start_marker = f"---BATCH_RESULTS_START_{run_nonce}---"
    end_marker = f"---BATCH_RESULTS_END_{run_nonce}---"
    tests_b64 = base64.b64encode(_compact_json(test_cases).encode("utf-8")).decode("ascii")

    if language == "python":
        func_name, class_name = _extract_python_entry(code)
        if not func_name:
            return code

        wrapper = f"""
import base64 as __b64, contextlib as __ctx, io as __io, json as __json, ast as __ast, re as __re, traceback as __tb

__TEST_CASES = __json.loads(__b64.b64decode("{tests_b64}").decode("utf-8"))
__ENTRY_FUNC = {repr(func_name)}
__ENTRY_CLASS = {repr(class_name)}

def _split_inline_args(raw):
    parts, current, depth, in_string, string_char = [], [], 0, False, ""
    for ch in str(raw):
        if in_string:
            current.append(ch)
            if ch == string_char:
                in_string = False
            continue
        if ch in {{"'", '"'}}:
            in_string = True
            string_char = ch
            current.append(ch)
            continue
        if ch in {{"[", "{{", "("}}:
            depth += 1
        elif ch in {{"]", "}}", ")"}} and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            part = "".join(current).strip()
            if part:
                parts.append(part)
            current = []
            continue
        current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts

def _clean_inline_arg(raw):
    return __re.sub(r"^\\s*([A-Za-z_][A-Za-z0-9_]*)\\s*=\\s*", "", str(raw)).strip()

def __parse_value(raw):
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if not text:
        return None
    for parser in (__json.loads, __ast.literal_eval):
        try:
            return parser(text)
        except Exception:
            continue
    return text

def __parse_args(raw):
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        args = raw.get("args")
        return args if isinstance(args, list) else [raw]
    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) > 1:
        return [__parse_value(line) for line in lines]
    inline_parts = [_clean_inline_arg(part) for part in _split_inline_args(lines[0])]
    if len(inline_parts) > 1:
        return [__parse_value(part) for part in inline_parts]
    value = __parse_value(lines[0])
    if isinstance(value, dict) and isinstance(value.get("args"), list):
        return value["args"]
    return [] if value is None else [value]

def __normalize_output(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return __json.dumps(value, ensure_ascii=False, separators=(",", ":"))

def __resolve_target():
    target = None
    if __ENTRY_CLASS:
        cls = globals().get(__ENTRY_CLASS)
        if cls:
            try:
                target = getattr(cls(), __ENTRY_FUNC, None)
            except Exception:
                target = None
    if target is None:
        target = globals().get(__ENTRY_FUNC)
    return target

def __run_batch_harness():
    results = []
    target = __resolve_target()
    if not callable(target):
        for _ in __TEST_CASES:
            results.append({{"stdout": "", "stderr": f"Entrypoint '{{__ENTRY_FUNC}}' not found in submitted code."}})
    else:
        for tc in __TEST_CASES:
            try:
                args = __parse_args(tc.get("input"))
                buf = __io.StringIO()
                with __ctx.redirect_stdout(buf):
                    res = target(*args)
                results.append({{"stdout": __normalize_output(res), "stderr": ""}})
            except BaseException:
                results.append({{"stdout": "", "stderr": __tb.format_exc()}})
    print("{start_marker}")
    print(__json.dumps(results))
    print("{end_marker}")

__run_batch_harness()
"""
        return "from typing import *\n" + code + "\n" + wrapper

    if language == "javascript":
        func_name = _extract_javascript_entry(code)
        if not func_name:
            return code
        wrapper = f"""
const __TEST_CASES = JSON.parse(Buffer.from("{tests_b64}", "base64").toString("utf8"));
const __ENTRY_FUNC = {json.dumps(func_name)};

function __parseValue(raw) {{
  if (typeof raw !== "string") return raw;
  const text = raw.trim();
  if (!text) return null;
  try {{ return JSON.parse(text); }} catch (e) {{}}
  return text;
}}

function __splitInlineArgs(raw) {{
  const parts = [];
  let current = "", depth = 0, inString = false, stringChar = "";
  for (const ch of String(raw)) {{
    if (inString) {{ current += ch; if (ch === stringChar) inString = false; continue; }}
    if (ch === "'" || ch === '"') {{ inString = true; stringChar = ch; current += ch; continue; }}
    if ("[{{(".includes(ch)) depth += 1;
    else if ("]}})".includes(ch) && depth > 0) depth -= 1;
    if (ch === "," && depth === 0) {{ const part = current.trim(); if (part) parts.push(part); current = ""; continue; }}
    current += ch;
  }}
  const tail = current.trim();
  if (tail) parts.push(tail);
  return parts;
}}

function __parseArgs(raw) {{
  if (Array.isArray(raw)) return raw;
  if (raw && typeof raw === "object") {{ return Array.isArray(raw.args) ? raw.args : [raw]; }}
  if (raw == null) return [];
  const text = String(raw).trim();
  if (!text) return [];
  const lines = text.split("\\n").map(l => l.trim()).filter(Boolean);
  if (lines.length > 1) return lines.map(__parseValue);
  const inlineParts = __splitInlineArgs(lines[0]);
  if (inlineParts.length > 1) return inlineParts.map(__parseValue);
  const value = __parseValue(lines[0]);
  if (value && typeof value === "object" && Array.isArray(value.args)) return value.args;
  return value == null ? [] : [value];
}}

function __normalizeOutput(value) {{
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value.trim();
  return JSON.stringify(value);
}}

async function __runBatchHarness() {{
  const results = [];
  const target = (typeof {func_name} !== "undefined") ? {func_name} : null;
  if (!target || typeof target !== "function") {{
    for (const _ of __TEST_CASES) results.push({{ stdout: "", stderr: `Entrypoint '${{__ENTRY_FUNC}}' not found` }});
  }} else {{
    for (const tc of __TEST_CASES) {{
      try {{
        const args = __parseArgs(tc.input);
        const res = await target(...args);
        results.push({{ stdout: __normalizeOutput(res), stderr: "" }});
      }} catch (e) {{
        results.push({{ stdout: "", stderr: String(e && e.stack ? e.stack : e) }});
      }}
    }}
  }}
  console.log("{start_marker}");
  console.log(JSON.stringify(results));
  console.log("{end_marker}");
}}

__runBatchHarness();
"""
        return code + "\n" + wrapper

    return code


# ---------------------------------------------------------------------------
# Hardened Local Execution (stripped env + resource limits + isolated runner)
# ---------------------------------------------------------------------------

def _get_exec_dir() -> str:
    base = os.path.join(tempfile.gettempdir(), ".verify_exec")
    os.makedirs(base, exist_ok=True)
    return base


def _apply_resource_limits(apply_as_limit: bool = True):
    """Apply best-effort POSIX resource limits inside the child subprocess."""
    try:
        import resource
        for lim, val in (
            (resource.RLIMIT_CPU, EXEC_TIMEOUT),
            (resource.RLIMIT_FSIZE, 10 * 1024 * 1024),
            (resource.RLIMIT_NOFILE, 64),
        ):
            try:
                soft, hard = resource.getrlimit(lim)
                target = val if hard == resource.RLIM_INFINITY else min(val, hard)
                resource.setrlimit(lim, (target, target))
            except (ValueError, OSError):
                pass
        # Memory limit (512 MB) — skipped for V8/JVM runtimes that reserve >1GB virtual address space
        if apply_as_limit:
            try:
                soft, hard = resource.getrlimit(resource.RLIMIT_AS)
                mem_limit = 512 * 1024 * 1024
                target = mem_limit if hard == resource.RLIM_INFINITY else min(mem_limit, hard)
                resource.setrlimit(resource.RLIMIT_AS, (target, target))
            except (ValueError, OSError):
                pass
    except ImportError:
        pass


def _minimal_subprocess_env(work_dir: str, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Return a clean environment containing zero host/DB/API secrets."""
    env = {
        "PATH": os.getenv("SANDBOX_PATH", "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"),
        "HOME": work_dir,
        "TMPDIR": work_dir,
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if extra:
        env.update(extra)
    return env


def _execute_locally(language: str, code: str, stdin: str = "") -> Dict:
    """Run code in an isolated local subprocess with stripped environment and resource limits."""
    exec_dir = _get_exec_dir()
    run_id = uuid.uuid4().hex[:12]
    work_dir = os.path.join(exec_dir, run_id)
    os.makedirs(work_dir, exist_ok=True)

    try:
        env = _minimal_subprocess_env(work_dir)
        use_as_limit = language not in ("javascript", "java")
        preexec = (lambda: _apply_resource_limits(use_as_limit)) if os.name == "posix" else None

        if language == "python":
            code_file = os.path.join(work_dir, "solution.py")
            with open(code_file, "w", encoding="utf-8") as f:
                f.write(code)
            cmd = [sys.executable, "-I", code_file]

        elif language == "javascript":
            code_file = os.path.join(work_dir, "solution.js")
            with open(code_file, "w", encoding="utf-8") as f:
                f.write(code)
            node_bin = shutil.which("node", path=env["PATH"]) or shutil.which("node") or "node"
            cmd = [node_bin, code_file]

        elif language == "java":
            match = re.search(r"public\s+class\s+(\w+)", code)
            class_name = match.group(1) if match else "Main"
            code_file = os.path.join(work_dir, f"{class_name}.java")
            with open(code_file, "w", encoding="utf-8") as f:
                f.write(code)
            javac_bin = shutil.which("javac", path=env["PATH"]) or shutil.which("javac") or "javac"
            java_bin = shutil.which("java", path=env["PATH"]) or shutil.which("java") or "java"
            compile_result = subprocess.run(
                [javac_bin, code_file],
                capture_output=True,
                text=True,
                timeout=15,
                cwd=work_dir,
                env=env,
            )
            if compile_result.returncode != 0:
                return {
                    "stdout": "",
                    "stderr": compile_result.stderr[:16_384],
                    "exit_code": compile_result.returncode,
                }
            cmd = [java_bin, "-Xmx256m", "-cp", work_dir, class_name]

        elif language in ("cpp", "c"):
            code_file = os.path.join(work_dir, "solution.cpp")
            bin_file = os.path.join(work_dir, "solution")
            with open(code_file, "w", encoding="utf-8") as f:
                f.write(code)
            compile_result = subprocess.run(
                ["g++", "-o", bin_file, code_file, "-std=c++17"],
                capture_output=True,
                text=True,
                timeout=15,
                cwd=work_dir,
                env=env,
            )
            if compile_result.returncode != 0:
                return {
                    "stdout": "",
                    "stderr": compile_result.stderr[:16_384],
                    "exit_code": compile_result.returncode,
                }
            cmd = [bin_file]

        else:
            return {"stdout": "", "stderr": f"Unsupported language: {language}", "exit_code": 1}

        result = subprocess.run(
            cmd,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=EXEC_TIMEOUT,
            cwd=work_dir,
            env=env,
            preexec_fn=preexec,
        )
        return {
            "stdout": (result.stdout or "")[:65_536],
            "stderr": (result.stderr or "")[:16_384],
            "exit_code": result.returncode,
        }

    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": "Time limit exceeded (local)", "exit_code": 124}
    except FileNotFoundError as exc:
        return {"stdout": "", "stderr": f"Runtime not found: {exc}", "exit_code": 127}
    except Exception as exc:
        return {"stdout": "", "stderr": str(exc), "exit_code": 1}
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _run_python_batch_isolated(code: str, test_cases: List[Dict]) -> Optional[Dict]:
    """
    Execute Python test cases in an isolated subprocess where the result output file
    and test payload are popped from env BEFORE untrusted code executes (prevents
    stdout spoofing and early sys.exit() bypasses).
    """
    func_name, class_name = _extract_python_entry(code)
    if not func_name:
        return None

    exec_dir = _get_exec_dir()
    run_id = uuid.uuid4().hex[:12]
    work_dir = os.path.join(exec_dir, run_id)
    out_dir = os.path.join(exec_dir, f"{run_id}_out")
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    result_file = os.path.join(out_dir, "results.json")
    tests_b64 = base64.b64encode(_compact_json(test_cases).encode("utf-8")).decode("ascii")

    runner_script = """
import ast, base64, contextlib, io, json, os, re, traceback

__OUT_FILE = os.environ.pop("__VERIFY_OUT_FILE")
__TESTS_B64 = os.environ.pop("__VERIFY_TESTS_B64")
__ENTRY_FUNC = os.environ.pop("__VERIFY_ENTRY_FUNC")
__ENTRY_CLASS = os.environ.pop("__VERIFY_ENTRY_CLASS") or None
__SOL_FILE = os.environ.pop("__VERIFY_SOL_FILE")

__TEST_CASES = json.loads(base64.b64decode(__TESTS_B64).decode("utf-8"))

with open(__SOL_FILE, "r", encoding="utf-8") as __f:
    __USER_SRC = "from typing import *\\n" + __f.read()

def _split_inline_args(raw):
    parts, current, depth, in_string, string_char = [], [], 0, False, ""
    for ch in str(raw):
        if in_string:
            current.append(ch)
            if ch == string_char:
                in_string = False
            continue
        if ch in {"'", '"'}:
            in_string = True
            string_char = ch
            current.append(ch)
            continue
        if ch in {"[", "{", "("}:
            depth += 1
        elif ch in {"]", "}", ")"} and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            part = "".join(current).strip()
            if part:
                parts.append(part)
            current = []
            continue
        current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts

def _clean_inline_arg(raw):
    return re.sub(r"^\\s*([A-Za-z_][A-Za-z0-9_]*)\\s*=\\s*", "", str(raw)).strip()

def __parse_value(raw):
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if not text:
        return None
    for parser in (json.loads, ast.literal_eval):
        try:
            return parser(text)
        except Exception:
            continue
    return text

def __parse_args(raw):
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        args = raw.get("args")
        return args if isinstance(args, list) else [raw]
    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) > 1:
        return [__parse_value(line) for line in lines]
    inline_parts = [_clean_inline_arg(part) for part in _split_inline_args(lines[0])]
    if len(inline_parts) > 1:
        return [__parse_value(part) for part in inline_parts]
    value = __parse_value(lines[0])
    if isinstance(value, dict) and isinstance(value.get("args"), list):
        return value["args"]
    return [] if value is None else [value]

def __normalize_output(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

__ns = {"__name__": "solution"}
__compile_err = None
__user_stdout = io.StringIO()
try:
    with contextlib.redirect_stdout(__user_stdout):
        exec(compile(__USER_SRC, "solution.py", "exec"), __ns)
except BaseException:
    __compile_err = traceback.format_exc()

results = []
if __compile_err is not None:
    for _ in __TEST_CASES:
        results.append({"stdout": "", "stderr": __compile_err})
else:
    target = None
    if __ENTRY_CLASS and __ENTRY_CLASS in __ns:
        try:
            target = getattr(__ns[__ENTRY_CLASS](), __ENTRY_FUNC, None)
        except Exception:
            target = None
    if target is None:
        target = __ns.get(__ENTRY_FUNC)

    if not callable(target):
        for _ in __TEST_CASES:
            results.append({"stdout": "", "stderr": f"Entrypoint '{__ENTRY_FUNC}' not found in submitted code."})
    else:
        for tc in __TEST_CASES:
            try:
                args = __parse_args(tc.get("input"))
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    res = target(*args)
                results.append({"stdout": __normalize_output(res), "stderr": ""})
            except BaseException:
                results.append({"stdout": "", "stderr": traceback.format_exc()})

with open(__OUT_FILE, "w", encoding="utf-8") as __of:
    json.dump({"results": results, "user_stdout": __user_stdout.getvalue()[:4096]}, __of)
"""
    try:
        sol_file = os.path.join(work_dir, "solution.py")
        runner_file = os.path.join(out_dir, "runner.py")
        with open(sol_file, "w", encoding="utf-8") as f:
            f.write(code)
        with open(runner_file, "w", encoding="utf-8") as f:
            f.write(runner_script)

        env = _minimal_subprocess_env(
            work_dir,
            extra={
                "__VERIFY_OUT_FILE": result_file,
                "__VERIFY_TESTS_B64": tests_b64,
                "__VERIFY_ENTRY_FUNC": func_name,
                "__VERIFY_ENTRY_CLASS": class_name or "",
                "__VERIFY_SOL_FILE": sol_file,
            },
        )
        preexec = _apply_resource_limits if os.name == "posix" else None
        proc = subprocess.run(
            [sys.executable, "-I", runner_file],
            capture_output=True,
            text=True,
            timeout=EXEC_TIMEOUT,
            cwd=work_dir,
            env=env,
            preexec_fn=preexec,
        )
        if not os.path.exists(result_file):
            return {
                "run": {"stdout": proc.stdout[:4096], "stderr": proc.stderr[:4096], "exit_code": proc.returncode},
                "test_results": [
                    {
                        "passed": False,
                        "actual": "",
                        "expected": _normalize_output_text(tc.get("expected_output", "")),
                        "input": tc.get("input", ""),
                        "error": proc.stderr or "Execution terminated unexpectedly",
                    }
                    for tc in test_cases
                ],
            }

        with open(result_file, "r", encoding="utf-8") as rf:
            payload = json.load(rf)

        raw_results = payload.get("results", [])
        structured = []
        for idx, tc in enumerate(test_cases):
            raw = raw_results[idx] if idx < len(raw_results) else {}
            actual = _normalize_output_text(raw.get("stdout", ""))
            expected = _normalize_output_text(tc.get("expected_output", ""))
            err = raw.get("stderr") or None
            passed = (not err) and (_normalize_compare_value(actual) == _normalize_compare_value(expected))
            structured.append({
                "passed": passed,
                "actual": actual,
                "expected": expected,
                "input": tc.get("input", ""),
                "error": err,
            })

        return {
            "run": {
                "stdout": payload.get("user_stdout", ""),
                "stderr": proc.stderr[:4096],
                "exit_code": proc.returncode,
            },
            "test_results": structured,
        }
    except subprocess.TimeoutExpired:
        return {
            "run": {"stdout": "", "stderr": "Time limit exceeded (local)", "exit_code": 124},
            "test_results": [
                {
                    "passed": False,
                    "actual": "",
                    "expected": _normalize_output_text(tc.get("expected_output", "")),
                    "input": tc.get("input", ""),
                    "error": "Time limit exceeded",
                }
                for tc in test_cases
            ],
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        shutil.rmtree(out_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Judge0 execution
# ---------------------------------------------------------------------------

async def _execute_via_judge0(language: str, code: str, stdin: str = "") -> Dict:
    """Submit to Judge0 CE and poll for result."""
    lang_id = JUDGE0_LANG.get(language)
    if not lang_id:
        return {"stdout": "", "stderr": f"Language {language!r} not supported in Judge0", "exit_code": 1}

    payload = {
        "source_code": base64.b64encode(code.encode()).decode(),
        "language_id": lang_id,
        "stdin": base64.b64encode((stdin or "").encode()).decode(),
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            submit = await client.post(
                f"{JUDGE0_URL}/submissions?base64_encoded=true&wait=false",
                json=payload,
            )
            if submit.status_code not in (200, 201):
                return {"stdout": "", "stderr": f"Judge0 submit failed: {submit.status_code}", "exit_code": 1}

            token = submit.json().get("token")
            if not token:
                return {"stdout": "", "stderr": "No token from Judge0", "exit_code": 1}

            data = {}
            for _ in range(20):
                await asyncio.sleep(1.5)
                poll = await client.get(
                    f"{JUDGE0_URL}/submissions/{token}?base64_encoded=true",
                )
                data = poll.json()
                if data.get("status", {}).get("id") not in (1, 2):
                    break

            def _decode(v):
                if not v:
                    return ""
                try:
                    return base64.b64decode(v).decode("utf-8", errors="replace")
                except Exception:
                    return str(v)

            return {
                "stdout": _decode(data.get("stdout")),
                "stderr": _decode(data.get("stderr")) or _decode(data.get("compile_output")),
                "exit_code": data.get("exit_code") or 0,
            }

    except Exception as exc:
        return {"stdout": "", "stderr": f"Judge0 error: {exc}", "exit_code": 1}


# ---------------------------------------------------------------------------
# Smart routing
# ---------------------------------------------------------------------------

async def _execute_code(language: str, code: str, stdin: str = "") -> Dict:
    """
    Route code execution according to VERIFY_SANDBOX_MODE:
      - judge0: route all languages through Judge0 CE
      - local: run Python/JS/local compilers in hardened subprocess
      - auto: Python/JS -> isolated local first, fallback Judge0; Java/C++ -> Judge0 first
    """
    async with _get_exec_semaphore():
        if SANDBOX_MODE == "judge0":
            return await _execute_via_judge0(language, code, stdin)

        if language in ("python", "javascript"):
            result = await asyncio.to_thread(_execute_locally, language, code, stdin)
            if result.get("exit_code") == 127 and SANDBOX_MODE != "local":
                result = await _execute_via_judge0(language, code, stdin)
            return result
        else:
            if SANDBOX_MODE == "local":
                return await asyncio.to_thread(_execute_locally, language, code, stdin)
            result = await _execute_via_judge0(language, code, stdin)
            if result.get("exit_code") == 1 and "not supported" in result.get("stderr", ""):
                result = await asyncio.to_thread(_execute_locally, language, code, stdin)
            return result


# ---------------------------------------------------------------------------
# Batch test runner
# ---------------------------------------------------------------------------

def _parse_batch_results(stdout: str, nonce: Optional[str] = None) -> Optional[List[Dict]]:
    """Extract JSON array between nonce-scoped (or legacy) batch markers from stdout."""
    start_marker = f"---BATCH_RESULTS_START_{nonce}---" if nonce else BATCH_RESULTS_START
    end_marker = f"---BATCH_RESULTS_END_{nonce}---" if nonce else BATCH_RESULTS_END
    try:
        start = stdout.index(start_marker) + len(start_marker)
        end = stdout.index(end_marker, start)
        payload = stdout[start:end].strip()
        parsed = json.loads(payload)
        return parsed if isinstance(parsed, list) else None
    except Exception:
        return None


async def _run_test_cases(language: str, code: str, test_cases: List[Dict]) -> Dict:
    """Run all test cases and return structured results."""
    if not test_cases:
        return {"run": {}, "test_results": []}

    # Hardened isolated runner for local Python batch execution
    if language == "python" and SANDBOX_MODE != "judge0" and _supports_batch_harness(code, language):
        async with _get_exec_semaphore():
            isolated = await asyncio.to_thread(_run_python_batch_isolated, code, test_cases)
        if isolated is not None:
            return isolated

    if _supports_batch_harness(code, language):
        run_nonce = secrets.token_hex(12)
        wrapped = wrap_code_for_execution(code, language, test_cases, nonce=run_nonce)
        run_result = await _execute_code(language, wrapped, "")
        stdout = run_result.get("stdout", "")
        batch = _parse_batch_results(stdout, nonce=run_nonce)
        if batch is not None and len(batch) == len(test_cases):
            structured = []
            for idx, tc in enumerate(test_cases):
                raw = batch[idx] if idx < len(batch) else {}
                actual = _normalize_output_text(raw.get("stdout", ""))
                expected = _normalize_output_text(tc.get("expected_output", ""))
                err = raw.get("stderr") or None
                structured.append({
                    "passed": (not err) and (_normalize_compare_value(actual) == _normalize_compare_value(expected)),
                    "actual": actual,
                    "expected": expected,
                    "input": tc.get("input", ""),
                    "error": err,
                })
            return {"run": run_result, "test_results": structured}

    # Per-test-case fallback (Java/C++ and stdin/stdout scripts)
    test_results = []
    for tc in test_cases:
        run = await _execute_code(language, code, tc.get("input", ""))
        actual = _normalize_output_text(run.get("stdout", ""))
        expected = _normalize_output_text(tc.get("expected_output", ""))
        passed = (run.get("exit_code", 0) == 0) and (
            _normalize_compare_value(actual) == _normalize_compare_value(expected)
        )
        test_results.append({
            "passed": passed,
            "actual": actual,
            "expected": expected,
            "input": tc.get("input", ""),
            "error": run.get("stderr") or None,
        })

    return {"run": {}, "test_results": test_results}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def _is_sandbox_admin(current_user: dict) -> bool:
    if _is_platform_admin(_get_user_roles(current_user)):
        return True
    perms = current_user.get("permissions", {})
    keys = (P.VERIFY_ASSESS_MANAGE, P.VERIFY_QUESTIONS_MANAGE)
    if isinstance(perms, list):
        return any(k in perms for k in keys)
    if isinstance(perms, dict):
        return any(bool(perms.get(k, False)) for k in keys)
    return False


@router.post("/execute")
async def execute_code(
    body: ExecuteRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Execute code with optional test cases.
    - Admins / question authors can test arbitrary code and test cases.
    - Candidates must supply assessment_id + question_id for an active assigned session
      and are evaluated against visible sample test cases (or custom stdin).
    """
    language = _normalize_language(body.language)
    code = (body.code or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="Code cannot be empty")
    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        raise HTTPException(status_code=413, detail="Submitted code exceeds 64KB size limit.")

    is_admin = _is_sandbox_admin(current_user)
    tcs: List[Dict[str, Any]] = []

    if is_admin:
        if body.test_cases:
            tcs = _prepare_test_cases(body.test_cases)
    else:
        if not body.assessment_id or not body.question_id:
            raise HTTPException(
                status_code=403,
                detail="Candidates must provide assessment_id and question_id from an active session.",
            )
        tenant_id = current_user.get("tenant_id", "public")
        repo = AssessmentRepository(tenant_id=tenant_id)
        asm = repo.get_assessment_by_id(body.assessment_id)
        if not asm or (asm.get("status") or "").lower() != "active":
            raise HTTPException(status_code=403, detail="Assessment is not active.")
        assign_row = repo.get_candidate_assignment_state(body.assessment_id, current_user["id"])
        if not assign_row or assign_row.get("terminated_by_proctor") or (assign_row.get("status") or "").lower() in (
            "submitted", "graded", "terminated", "expired"
        ):
            raise HTTPException(status_code=403, detail="No active assignment session found.")

        q_pool = asm.get("questions") or []
        custom_qs = assign_row.get("custom_questions")
        if isinstance(custom_qs, str):
            try:
                custom_qs = json.loads(custom_qs)
            except Exception:
                custom_qs = None
        if isinstance(custom_qs, list) and custom_qs:
            q_pool = custom_qs

        q_match = next((q for q in q_pool if str(q.get("id")) == str(body.question_id)), None)
        if not q_match or (q_match.get("question_type") or "").lower() != "coding":
            raise HTTPException(status_code=404, detail="Coding question not found in this assignment.")

        hidden_count = 0
        if not body.stdin:
            sample_tcs, hidden_count = extract_sample_test_cases(q_match.get("test_cases"))
            tcs = _prepare_test_cases(sample_tcs)

    try:
        if tcs:
            result = await _run_test_cases(language, code, tcs)
        else:
            run = await _execute_code(language, code, body.stdin or "")
            result = {
                "stdout": run.get("stdout", ""),
                "stderr": run.get("stderr", ""),
                "exit_code": run.get("exit_code", 0),
                "has_sample_tests": False,
                "hidden_test_count": hidden_count if not is_admin else 0,
            }
        return {"success": True, "data": result}
    except Exception as exc:
        logger.error(f"sandbox execute error: {exc}")
        raise HTTPException(status_code=500, detail="Code execution failed.")


@router.post("/generate-coding-meta")
async def generate_coding_meta(
    body: GenerateCodingMetaRequest,
    current_user: dict = Depends(require_permission(P.VERIFY_QUESTIONS_MANAGE)),
):
    """
    AI-generate starter code, test cases, and programming language
    for a given coding question.
    """
    ai = AIAgents()
    system = "You are a coding question metadata generator."
    prompt = f"""Analyze this coding question and generate metadata for a LeetCode-style environment.
Question: {body.question_text}

Respond ONLY with a JSON object containing:
- "starter_code": A basic Python function signature with an indented placeholder body like `# Write your code here` followed by `pass`.
- "test_cases": Exactly 3 objects, each with "input" and "expected_output".
  CRITICAL: In "input", each argument for the function MUST be on its own line.
  - If an argument is a list/array, format it as a JSON array (e.g. [1, 2, 3]) on one line.
  - If an argument is a number or string, put it on its own line.
  - Every "expected_output" must be the exact return value or stdout text.
- "programming_language": Set to "python".
"""
    try:
        result = await ai.ai.generate_json(prompt, system)
        return {"success": True, "data": result}
    except Exception as exc:
        logger.error(f"generate_coding_meta failed: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))
