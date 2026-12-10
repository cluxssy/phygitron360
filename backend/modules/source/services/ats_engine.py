"""
Phygitron 360 — ATS Scoring Engine
===================================
Pure Python deterministic skill-matching engine for candidate-to-role fit scoring.
No external dependencies, no DB access — all logic is stateless and testable.

Scoring Model (5-Component Weighted Fit):
- Critical skills  (level: critical; explicit must-have / dealbreaker)  → 35%
- Required skills  (levels: required / expert / advanced)                → 25%
- Preferred skills (levels: preferred / intermediate / beginner)         → 10%
- Education requirements                                                 → 15%
- Experience requirements                                                → 15%
- Unspecified categories redistribute weights proportionally across active categories.

Skill Matching — 4 Layers:
  1. Exact string match after canonicalization         → 1.0
  2. Word-boundary substring match                    → 0.95
  3. Full token-set overlap                           → 0.9
  4. Prefix/suffix token matching (ReactJS ↔ React)   → 0.75
  5. Partial token overlap                            → 0.1–0.65
"""
import re
from typing import Optional, List, Dict, Any

# ---------------------------------------------------------------------------
# Level config
# ---------------------------------------------------------------------------

LEVEL_WEIGHTS = {
    "critical":     5,
    "expert":       4,
    "advanced":     3,
    "required":     4,
    "intermediate": 2,
    "beginner":     1,
    "preferred":    2,
}

_COMPAT_MAP = {
    "critical":  "critical",
    "required":  "required",
    "optional":  "preferred",
    "preferred": "preferred",
}

CRITICAL_LEVELS = {"critical"}
REQUIRED_LEVELS = {"expert", "advanced", "required"}

NOISE_TOKENS = {"and", "or", "the", "of", "for", "with", "in", "at", "a", "an", "to", "on", "is", "are"}
MIN_TOKEN_LEN  = 2
PREFIX_MIN_LEN = 4   # minimum chars for a prefix hit to count

# ---------------------------------------------------------------------------
# Role fallback presets (used when job role has no skills defined)
# ---------------------------------------------------------------------------

ROLE_SKILL_PRESETS = {
    "cyber":    ["Cyber Security", "Network Security", "SIEM", "Penetration Testing", "Linux", "Python"],
    "security": ["Cyber Security", "Network Security", "SIEM", "Penetration Testing", "Linux", "Python"],
    "ai":       ["Python", "Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "NLP"],
    "ml":       ["Python", "Machine Learning", "TensorFlow", "PyTorch", "Scikit-learn", "SQL"],
    "data":     ["Python", "SQL", "Pandas", "NumPy", "Power BI", "Machine Learning"],
    "frontend": ["JavaScript", "React", "HTML", "CSS", "TypeScript"],
    "backend":  ["Python", "FastAPI", "SQL", "API", "Docker"],
}

# ---------------------------------------------------------------------------
# Skill alias map — maps common variants/abbreviations to canonical forms.
# Both sides of a comparison are canonicalized before matching.
# Key rules:
#   - All keys must be lowercase with punctuation stripped (dots, dashes, slashes)
#   - Values are the canonical lowercase form
# ---------------------------------------------------------------------------

SKILL_ALIASES: Dict[str, str] = {
    # ── JavaScript ecosystem ─────────────────────────────────────────────────
    "js":             "javascript",
    "es6":            "javascript",
    "es2015":         "javascript",
    "vanillajs":      "javascript",
    "vanilla js":     "javascript",
    "ts":             "typescript",
    "reactjs":        "react",
    "react js":       "react",
    "vuejs":          "vue",
    "vue js":         "vue",
    "vue3":           "vue",
    "vue2":           "vue",
    "angularjs":      "angular",
    "angular js":     "angular",
    "angular2":       "angular",
    "nodejs":         "node",
    "node js":        "node",
    "nextjs":         "next",
    "next js":        "next",
    "nuxtjs":         "nuxt",
    "nuxt js":        "nuxt",
    "expressjs":      "express",
    "express js":     "express",
    "sveltejs":       "svelte",
    "svelte js":      "svelte",
    "jquery":         "jquery",
    "jq":             "jquery",
    "html5":          "html",
    "css3":           "css",
    "sass":           "scss",

    # ── Python ecosystem ─────────────────────────────────────────────────────
    "py":                       "python",
    "python3":                  "python",
    "sklearn":                  "scikit-learn",
    "scikit learn":             "scikit-learn",
    "tf":                       "tensorflow",
    "tensor flow":              "tensorflow",
    "torch":                    "pytorch",
    "keras":                    "keras",
    "hf":                       "hugging face",
    "huggingface":              "hugging face",
    "langchain":                "langchain",
    "fastapi":                  "fastapi",
    "flask":                    "flask",
    "django":                   "django",

    # ── ML / AI abbreviations ─────────────────────────────────────────────────
    "ml":               "machine learning",
    "dl":               "deep learning",
    "nlp":              "natural language processing",
    "cv":               "computer vision",
    "rl":               "reinforcement learning",
    "llm":              "large language models",
    "llms":             "large language models",
    "genai":            "generative ai",
    "gen ai":           "generative ai",
    "rag":              "retrieval augmented generation",
    "mlops":            "mlops",
    "aiops":            "aiops",

    # ── Cloud ────────────────────────────────────────────────────────────────
    "aws":                      "aws",
    "amazon web services":      "aws",
    "gcp":                      "google cloud",
    "google cloud platform":    "google cloud",
    "azure":                    "azure",
    "microsoft azure":          "azure",
    "ms azure":                 "azure",

    # ── Databases ────────────────────────────────────────────────────────────
    "postgres":         "postgresql",
    "postgre":          "postgresql",
    "mongo":            "mongodb",
    "dynamo":           "dynamodb",
    "dynamo db":        "dynamodb",
    "elastic":          "elasticsearch",
    "es":               "elasticsearch",
    "mssql":            "sql server",
    "ms sql":           "sql server",
    "microsoft sql server": "sql server",
    "mysql":            "mysql",
    "mariadb":          "mysql",
    "redis":            "redis",
    "cassandra":        "cassandra",
    "couch":            "couchdb",
    "couchdb":          "couchdb",
    "neo4j":            "neo4j",
    "clickhouse":       "clickhouse",

    # ── DevOps / Infra ───────────────────────────────────────────────────────
    "k8s":              "kubernetes",
    "kube":             "kubernetes",
    "kubectl":          "kubernetes",
    "terraform":        "terraform",
    "tf infra":         "terraform",
    "ci cd":            "cicd",
    "cicd":             "cicd",
    "gh actions":       "github actions",
    "gha":              "github actions",
    "gitlab ci":        "gitlab",
    "jenkins":          "jenkins",
    "ansible":          "ansible",
    "helm":             "helm",
    "argocd":           "argocd",
    "argo":             "argocd",
    "prometheus":       "prometheus",
    "grafana":          "grafana",
    "elk":              "elasticsearch",

    # ── Security ─────────────────────────────────────────────────────────────
    "pen test":         "penetration testing",
    "pentest":          "penetration testing",
    "pentesting":       "penetration testing",
    "vuln":             "vulnerability assessment",
    "vapt":             "vulnerability assessment",
    "siem":             "siem",
    "soc":              "soc",
    "devsecops":        "devsecops",

    # ── Data / BI ────────────────────────────────────────────────────────────
    "bi":               "business intelligence",
    "powerbi":          "power bi",
    "power-bi":         "power bi",
    "msbi":             "power bi",
    "tableau":          "tableau",
    "looker":           "looker",
    "qlik":             "qlikview",
    "etl":              "etl",
    "elt":              "etl",
    "dbt":              "dbt",
    "airflow":          "airflow",
    "spark":            "apache spark",
    "apache spark":     "apache spark",
    "pyspark":          "apache spark",
    "kafka":            "apache kafka",
    "apache kafka":     "apache kafka",
    "hadoop":           "hadoop",
    "hive":             "hive",
    "presto":           "presto",
    "trino":            "trino",
    "snowflake":        "snowflake",
    "bigquery":         "bigquery",
    "bq":               "bigquery",
    "redshift":         "redshift",
    "databricks":       "databricks",

    # ── General ──────────────────────────────────────────────────────────────
    "rest api":         "rest",
    "restful":          "rest",
    "restful api":      "rest",
    "rest apis":        "rest",
    "gql":              "graphql",
    "grpc":             "grpc",
    "oop":              "object oriented programming",
    "oops":             "object oriented programming",
    "object oriented":  "object oriented programming",
    "solid":            "solid principles",
    "tdd":              "test driven development",
    "bdd":              "behavior driven development",
    "agile scrum":      "agile",
    "scrum":            "agile",
    "kanban":           "agile",
    "bash":             "bash scripting",
    "shell":            "shell scripting",
    "shell script":     "shell scripting",
    "linux":            "linux",
    "unix":             "linux",
    "git":              "git",
    "github":           "git",
    "gitlab":           "git",
    "bitbucket":        "git",
    "jira":             "jira",
    "confluence":       "confluence",
    "figma":            "figma",
    "ui ux":            "ui/ux",
    "uiux":             "ui/ux",
    "ui/ux design":     "ui/ux",
    "user experience":  "ui/ux",
    "user interface":   "ui/ux",
    "microservices":    "microservices",
    "micro services":   "microservices",
    "soa":              "microservices",
    "docker":           "docker",
    "container":        "docker",
    "containerd":       "docker",
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _clean_skill_name(value) -> str:
    return str(value or "").strip()


def _normalise_level(value, fallback: str = "intermediate") -> str:
    raw = str(value or fallback).lower().strip()
    if raw in _COMPAT_MAP:
        return _COMPAT_MAP[raw]
    return raw if raw in LEVEL_WEIGHTS else fallback


def _skill_tokens(value: str) -> set:
    cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in str(value or ""))
    return {t for t in cleaned.split() if len(t) >= MIN_TOKEN_LEN and t not in NOISE_TOKENS}


def _canonicalize_skill(value: str) -> str:
    """
    Normalize a skill name to its canonical form:
      1. Lowercase + strip whitespace
      2. Try alias lookup directly
      3. Strip punctuation (dots, dashes, slashes) and try again
      4. Fall back to normalized original
    """
    normalized = " ".join(str(value or "").lower().split())
    if normalized in SKILL_ALIASES:
        return SKILL_ALIASES[normalized]
    # Strip punctuation variants: "React.js" → "reactjs", "CI/CD" → "cicd"
    stripped = re.sub(r"[.\-_/\\]", "", normalized)
    stripped = " ".join(stripped.split())
    if stripped in SKILL_ALIASES:
        return SKILL_ALIASES[stripped]
    return normalized


def _skill_similarity(required: str, candidate: str) -> float:
    """
    Return a similarity score in [0.0, 1.0] between two skill name strings.

    Matching layers (in order):
      1. Exact match after canonicalization          → 1.0
      2. Word-boundary substring match               → 0.95
      3. Full token-set overlap                      → 0.90
      4. Prefix/suffix token match (≥ PREFIX_MIN_LEN chars) → 0.75 per hit
      5. Partial token overlap (≥50 % coverage)     → 0.45 – 0.65
      6. Low partial overlap                         → 0.10
    """
    if not required or not candidate:
        return 0.0

    # Canonicalize both sides (alias resolution + punctuation strip)
    req  = _canonicalize_skill(required)
    cand = _canonicalize_skill(candidate)

    # Layer 1 — exact
    if req == cand:
        return 1.0

    # Layer 2 — word-boundary substring
    try:
        if re.search(r"\b" + re.escape(req)  + r"\b", cand) or \
           re.search(r"\b" + re.escape(cand) + r"\b", req):
            return 0.95
    except re.error:
        pass

    # Tokenize
    req_tokens  = _skill_tokens(req)
    cand_tokens = _skill_tokens(cand)
    if not req_tokens or not cand_tokens:
        return 0.0

    # Layer 3 — full token overlap
    overlap = req_tokens & cand_tokens
    if len(overlap) == len(req_tokens):
        return 0.90

    # Layer 4 — prefix/suffix token matching
    # e.g. "react" is a prefix of "reactjs"; "postgres" is a prefix of "postgresql"
    prefix_score = 0.0
    for r_tok in req_tokens:
        if r_tok in cand_tokens:
            continue  # already counted in overlap
        for c_tok in cand_tokens:
            min_len = min(len(r_tok), len(c_tok))
            max_len = max(len(r_tok), len(c_tok))
            # Require prefix to cover ≥60 % of the longer token to avoid Java↔JavaScript false hits
            if (min_len >= PREFIX_MIN_LEN
                    and (min_len / max_len) >= 0.60
                    and (r_tok.startswith(c_tok) or c_tok.startswith(r_tok))):
                prefix_score += 0.75
                break

    # Effective overlap (exact token hits + prefix hits)
    effective = len(overlap) + prefix_score
    if req_tokens:
        coverage = effective / len(req_tokens)
    else:
        coverage = 0.0

    if coverage >= 1.0:
        return 0.90
    if coverage >= 0.5:
        return round(0.45 + 0.20 * coverage, 2)  # 0.55 – 0.65
    if overlap or prefix_score > 0:
        return 0.10

    return 0.0


# ---------------------------------------------------------------------------
# Skill normalisation for job-role required_skills field
# ---------------------------------------------------------------------------

def _skill_priority(level: str) -> int:
    lvl = str(level or "").lower().strip()
    if lvl in CRITICAL_LEVELS:
        return 3
    if lvl in REQUIRED_LEVELS:
        return 2
    return 1


_FILLER_PREFIX_RE = re.compile(
    r"^(?:"
    r"(?:strong|solid|deep|proven|extensive|hands[\s\-]on|working|good|excellent|advanced|basic|thorough|demonstrated|in[\s\-]depth|practical|relevant|prior)\s+"
    r")*(?:"
    r"proficiency\s+(?:in|with)|proficient\s+(?:in|with)|"
    r"knowledge\s+(?:of|in)|understanding\s+of|"
    r"experience\s+(?:in|with|of)|expertise\s+(?:in|with)|"
    r"familiarity\s+with|background\s+in|"
    r"ability\s+to(?:\s+(?:use|work\s+with|manage|develop|design|implement))?|"
    r"skilled\s+in|competent\s+in|skills\s+in|"
    r"capabilit(?:y|ies)\s+in|strong|solid|deep|proven|extensive|hands[\s\-]on|working"
    r")\s+",
    re.IGNORECASE,
)
_TRAILING_CLAUSE_RE = re.compile(
    r"(?:,?\s*\b(?:including|such\s+as|specifically|especially|for\s+example|e\.g\.|i\.e\.|etc\.?|and\s+more|is\s+a\s+must|are\s+a\s+must|mandatory|preferred|required)\b.*)$",
    re.IGNORECASE,
)
_TRAILING_NOISE_NOUN_RE = re.compile(
    r"\s+\b(?:capabilities|capability|applications|skills|proficiency|knowledge|expertise|background|fundamentals)\b$",
    re.IGNORECASE,
)


def _format_clean_skill(phrase: str) -> str:
    tokens = [t for t in str(phrase or "").split() if t]
    if not tokens:
        return ""
    # Preserve mixed/upper acronyms like PLC, HMI, SCADA, SQL, TCP/IP, Allen-Bradley, CI/CD
    if any(ch.isupper() for ch in " ".join(tokens)) and len(tokens) <= 5:
        return " ".join(tokens)
    minor = {"and", "of", "in", "for", "to", "with", "on"}
    formatted = []
    for idx, tok in enumerate(tokens):
        if any(ch.isupper() for ch in tok) or "/" in tok or "-" in tok:
            formatted.append(tok)
        elif idx > 0 and tok.lower() in minor:
            formatted.append(tok.lower())
        else:
            formatted.append(tok.capitalize())
    return " ".join(formatted)


def _split_compound_skill_phrase(text: str) -> List[str]:
    """
    Clean an AI-extracted JD skill phrase by stripping requirement-sentence
    filler ('Proficiency in ...', 'Strong ... capabilities', ', including')
    and splitting obvious compound tool/domain pairs without mangling short names.
    """
    cleaned = " ".join(str(text or "").split()).strip(" \t\r\n.,;:-•")
    if not cleaned:
        return []

    cleaned = _TRAILING_CLAUSE_RE.sub("", cleaned).strip(" \t\r\n.,;:-")
    for _ in range(3):
        updated = _FILLER_PREFIX_RE.sub("", cleaned).strip(" \t\r\n.,;:-")
        if updated == cleaned:
            break
        cleaned = updated

    if len(cleaned.split()) >= 2:
        cleaned = _TRAILING_NOISE_NOUN_RE.sub("", cleaned).strip(" \t\r\n.,;:-")

    if not cleaned:
        return []

    # Split comma/semicolon-separated items if multiple meaningful phrases exist
    parts = [p.strip(" \t\r\n.,;:-") for p in re.split(r"\s*[;,]\s*", cleaned) if p.strip()]
    results: List[str] = []
    for part in parts:
        # Handle "X and Y" when it is a prose phrase (> 2 words):
        # - If left side is a single modifier sharing the right-side head noun
        #   (e.g. "electrical and control system engineering", "enterprise and control network communications"),
        #   expand both or split cleanly into "<Left> <Tail>" and "<Right>".
        # - Otherwise (e.g. "Allen-Bradley PLC and HMI"), split directly into [X, Y].
        m_and = re.split(r"\s+\band\b\s+", part, flags=re.IGNORECASE)
        if len(m_and) == 2 and part.lower() not in SKILL_ALIASES:
            left, right = m_and[0].strip(), m_and[1].strip()
            l_words, r_words = left.split(), right.split()
            if left and right:
                if len(l_words) == 1 and len(r_words) >= 2 and not left.isupper():
                    # Check if right ends with a clear domain head noun (engineering, communications, systems, testing, etc.)
                    head = r_words[-1]
                    if head.lower() in {"engineering", "systems", "system", "communications", "communication", "testing", "design", "networking", "analytics", "management"}:
                        results.append(_format_clean_skill(f"{left} {head}"))
                        results.append(_format_clean_skill(right))
                        continue
                if len(part.split()) >= 3 or (left.isupper() or right.isupper()):
                    results.append(_format_clean_skill(left))
                    results.append(_format_clean_skill(right))
                    continue
        formatted = _format_clean_skill(part)
        if formatted:
            results.append(formatted)

    return [r for r in results if r]


def clean_extracted_skills(skills_raw: Optional[Any]) -> List[Dict[str, str]]:
    """
    Sanitise AI-extracted JD skill entries so full requirement sentences,
    filler prefixes ('Strong', 'Proficiency in', 'Knowledge of'), trailing
    ', including' fragments, and compound tool pairs become concise,
    matchable skill tags with preserved critical/required/preferred levels.
    """
    if not skills_raw:
        return []
    expanded: List[Dict[str, str]] = []
    for item in (skills_raw if isinstance(skills_raw, list) else [skills_raw]):
        if isinstance(item, str):
            raw_name, raw_level = item, "required"
        elif isinstance(item, dict):
            raw_name = item.get("skill") or item.get("name") or item.get("title") or item.get("normalized_name") or ""
            raw_level = item.get("level") or item.get("min_level") or item.get("required_level") or "required"
        else:
            continue
        level = _normalise_level(raw_level, fallback="required")
        for split_name in _split_compound_skill_phrase(str(raw_name)):
            expanded.append({"skill": split_name, "level": level})
    return merge_and_dedupe_role_skills(expanded)


_CRITICAL_CLAUSE_RE = re.compile(
    r"\b(?:must[\s\-]?have|is\s+a\s+must|are\s+a\s+must|mandatory|critical|non[\s\-]?negotiable|deal[\s\-]?breaker|essential|strictly\s+required|core\s+requirement)\b",
    re.IGNORECASE,
)
_NON_CRITICAL_CLAUSE_RE = re.compile(
    r"\b(?:nice\s+to\s+have|good\s+to\s+have|preferred|optional|bonus|plus|desirable)\b",
    re.IGNORECASE,
)


def promote_critical_skills_from_jd(
    skills: Optional[List[Dict[str, str]]],
    description: str = "",
) -> List[Dict[str, str]]:
    """
    Deterministically promote skills to 'critical' when the job description
    explicitly marks them in a must-have/mandatory/critical sentence/clause
    (e.g. 'Python is a must', 'Must have React and SQL').
    """
    cleaned = merge_and_dedupe_role_skills(skills)
    if not cleaned or not description or not description.strip():
        return cleaned

    # Split JD into sentences / bullet lines
    clauses = [c.strip() for c in re.split(r"[\n\r.;•]+", description) if c.strip()]
    critical_clauses = [
        c for c in clauses
        if _CRITICAL_CLAUSE_RE.search(c) and not _NON_CRITICAL_CLAUSE_RE.search(c)
    ]
    if not critical_clauses:
        return cleaned

    for item in cleaned:
        skill_name = item.get("skill") or ""
        if not skill_name or item.get("level") in CRITICAL_LEVELS:
            continue
        canon = _canonicalize_skill(skill_name)
        terms = {skill_name.lower(), canon}
        for clause in critical_clauses:
            clause_low = clause.lower()
            matched = False
            for term in terms:
                if not term:
                    continue
                try:
                    if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", clause_low):
                        matched = True
                        break
                except re.error:
                    if term in clause_low:
                        matched = True
                        break
            if matched:
                item["level"] = "critical"
                break

    return cleaned


def merge_and_dedupe_role_skills(skills_raw: Optional[Any]) -> List[Dict[str, str]]:
    """
    Normalise role skill items preserving 'critical', 'required' (including
    expert/advanced), and 'preferred' (including intermediate/beginner), and
    deduplicate by canonical skill name (Critical > Required > Preferred).
    """
    import json

    if isinstance(skills_raw, str):
        try:
            skills_raw = json.loads(skills_raw)
        except Exception:
            if "," in skills_raw:
                skills_raw = [s.strip() for s in skills_raw.split(",") if s.strip()]
            else:
                skills_raw = [skills_raw] if skills_raw.strip() else []

    by_key: Dict[str, Dict[str, str]] = {}
    order: List[str] = []

    for item in (skills_raw or []):
        if isinstance(item, str):
            name, raw_level = item.strip(), "preferred"
        elif isinstance(item, dict):
            name = (item.get("skill") or item.get("name") or item.get("title") or item.get("normalized_name") or "").strip()
            raw_level = (item.get("level") or item.get("min_level") or item.get("required_level") or "required")
        else:
            continue

        name = _clean_skill_name(name)
        if not name:
            continue

        norm_level = _normalise_level(raw_level, fallback="preferred")
        prio = _skill_priority(norm_level)
        key = _canonicalize_skill(name) or name.lower()

        if key not in by_key:
            by_key[key] = {"skill": name, "level": norm_level}
            order.append(key)
        else:
            if prio > _skill_priority(by_key[key]["level"]):
                by_key[key]["level"] = norm_level

    return [by_key[k] for k in order]


def normalise_required_skills(
    required_skills_raw: Optional[list],
    title: str = "",
    description: str = "",
) -> List[Dict]:
    """
    Parse and normalise the required_skills field from a job role record.
    Accepts JSON string, comma-separated string, list of strings, or list of dicts.
    Merges legacy 'critical' skills into 'required' and deduplicates skills.
    Falls back to role preset inference from the job title if no skills defined.
    """
    normalised = merge_and_dedupe_role_skills(required_skills_raw)
    if normalised:
        return normalised

    # Fallback: infer skills from title using presets
    haystack = (title or "").lower()
    inferred  = []
    for keyword, skills in ROLE_SKILL_PRESETS.items():
        if re.search(r"\b" + re.escape(keyword) + r"\b", haystack):
            inferred.extend(skills)

    if not inferred and title:
        inferred = [p.strip() for p in title.replace("/", " ").replace("-", " ").split() if len(p.strip()) > 2]

    seen, fallback = set(), []
    for skill in inferred:
        key = skill.lower()
        if key not in seen:
            fallback.append({"skill": skill, "level": "intermediate"})
            seen.add(key)
    return fallback


# ---------------------------------------------------------------------------
# Experience text fallback matching
# ---------------------------------------------------------------------------

_GENERIC_SKILL_WORDS = {
    'awareness', 'testing', 'development', 'management', 'knowledge',
    'skills', 'experience', 'level', 'practices', 'engineering', 'types'
}

def _check_experience_match(req_name: str, exp_text: str) -> bool:
    """Check if a required skill or its canonical alias/core terms appear as a whole word in experience text."""
    if not req_name or not exp_text:
        return False
    terms = {req_name.strip()}
    canon = _canonicalize_skill(req_name)
    if canon and len(canon) >= 2:
        terms.add(canon)
    for alias, target in SKILL_ALIASES.items():
        if target == canon and len(alias) >= 2:
            terms.add(alias)

    # Core non-generic token extraction (e.g. "HIPAA Awareness" -> "HIPAA", "Shift-Left Testing" -> "Shift-Left")
    tokens = [w for w in re.split(r'[\s/]+', req_name) if w.lower() not in _GENERIC_SKILL_WORDS and len(w) >= 3]
    if tokens:
        stripped_phrase = " ".join(tokens)
        if len(stripped_phrase) >= 3:
            terms.add(stripped_phrase)
        for t in tokens:
            if len(t) >= 4 or t.isupper():
                terms.add(t)

    for term in terms:
        if len(term) < 2:
            continue
        try:
            pattern = r"\b" + re.escape(term) + r"\b"
            if re.search(pattern, exp_text, re.IGNORECASE):
                return True
        except re.error:
            pass
    return False


# ---------------------------------------------------------------------------
# Main scoring function — two-bucket model
# ---------------------------------------------------------------------------

def calculate_role_fit(
    cand_skills: List[Dict],
    req_skills:  List[Dict],
    exp_years:   float = 0.0,
    min_exp:     float = 0.0,
    cand_experience_text: str = "",
    **kwargs,
) -> Dict[str, Any]:
    """
    Score a candidate against a job role using the 5-component weighted model:
      • Critical Skills  (critical)                          → 35%
      • Required Skills  (required/expert/advanced)          → 25%
      • Preferred Skills (preferred/intermediate/beginner)   → 10%
      • Education                                            → 15%
      • Experience                                           → 15%

    Unspecified categories redistribute their weights proportionally across
    specified categories.
    """
    deduped_reqs = merge_and_dedupe_role_skills(req_skills)

    def _is_crit(lvl):
        raw = str(lvl or "").lower().strip()
        norm = _normalise_level(lvl, fallback="preferred")
        return raw in CRITICAL_LEVELS or norm in CRITICAL_LEVELS

    def _is_req(lvl):
        if _is_crit(lvl):
            return False
        raw = str(lvl or "").lower().strip()
        norm = _normalise_level(lvl, fallback="preferred")
        return raw in REQUIRED_LEVELS or norm in REQUIRED_LEVELS

    critical_reqs  = [r for r in deduped_reqs if _is_crit(r.get("level"))]
    required_reqs  = [r for r in deduped_reqs if _is_req(r.get("level"))]
    preferred_reqs = [r for r in deduped_reqs if not _is_crit(r.get("level")) and not _is_req(r.get("level"))]

    # Build candidate skill lookup: name → normalized name (for experience-text boost)
    cand_names: List[str] = []
    for s in cand_skills:
        if isinstance(s, dict):
            raw = _clean_skill_name(s.get("name") or s.get("skill"))
        elif isinstance(s, str):
            raw = _clean_skill_name(s)
        else:
            raw = ""
        if raw:
            cand_names.append(raw)

    def _match_group(req_group: List[Dict]):
        matched, missing, partial = [], [], []
        effective_matches = 0.0

        for req in req_group:
            if isinstance(req, dict):
                req_name = _clean_skill_name(req.get("skill") or req.get("name"))
            elif isinstance(req, str):
                req_name = _clean_skill_name(req)
            else:
                req_name = ""
            if not req_name:
                continue

            best_sim  = 0.0
            best_cand = None
            for cname in cand_names:
                sim = _skill_similarity(req_name, cname)
                if sim > best_sim:
                    best_sim  = sim
                    best_cand = cname

            if best_sim >= 0.75:
                # Full match (exact, alias, token overlap, or prefix match)
                matched.append(req_name)
            elif _check_experience_match(req_name, cand_experience_text):
                # Fallback: verified directly in candidate work history / resume text
                matched.append(req_name)
            elif best_sim > 0.4:
                # Related / partial skill (for display/insights only, does not count as acquired skill)
                partial.append({
                    "skill":           req_name,
                    "candidate_skill": best_cand,
                    "similarity":      round(best_sim, 2),
                })
            else:
                missing.append(req_name)

        effective_matches = float(len(matched))
        return matched, missing, partial, effective_matches

    crit_matched, crit_missing, crit_partial, crit_eff = _match_group(critical_reqs)
    req_matched,  req_missing,  req_partial,  req_eff  = _match_group(required_reqs)
    pref_matched, pref_missing, pref_partial, pref_eff = _match_group(preferred_reqs)

    total_critical  = len(critical_reqs)
    total_required  = len(required_reqs)
    total_preferred = len(preferred_reqs)

    # Strictly: (Actual Skills Candidate has / Total Skills in Category) * 100
    critical_score  = round((len(crit_matched) / total_critical) * 100.0, 1) if total_critical > 0 else None
    required_score  = round((len(req_matched) / total_required) * 100.0, 1) if total_required > 0 else None
    preferred_score = round((len(pref_matched) / total_preferred) * 100.0, 1) if total_preferred > 0 else None

    from backend.modules.source.services.education_filters import degree_keys
    requirements = kwargs.get("education_requirements") or []
    degrees = kwargs.get("candidate_education") or []
    wanted = {k for d in requirements for k in degree_keys(d)}
    found = {k for d in degrees for k in degree_keys(d.get("degree") if isinstance(d, dict) else d)}
    education_score = (100.0 if wanted & found else 0.0) if wanted else None
    experience_score = round(100 * min(1, max(0, float(exp_years or 0)) / float(min_exp)), 1) if min_exp and min_exp > 0 else None

    # Weighted composite score using tenant scoring_config (defaults: 35 / 25 / 10 / 15 / 15)
    # Disabled criteria or unspecified role categories are excluded and remaining weights redistribute proportionally.
    default_weights = {
        "critical":   35.0,
        "required":   25.0,
        "preferred":  10.0,
        "education":  15.0,
        "experience": 15.0,
    }
    raw_cfg = kwargs.get("scoring_config")
    cfg_norm = {}
    sig_parts = []
    for k, def_w in default_weights.items():
        item = (raw_cfg or {}).get(k) if isinstance(raw_cfg, dict) else None
        if isinstance(item, dict):
            enabled = bool(item.get("enabled", True))
            try:
                weight = max(0.0, min(100.0, float(item.get("weight", def_w))))
            except (TypeError, ValueError):
                weight = def_w
        else:
            enabled = True
            weight = def_w
        cfg_norm[k] = (enabled, round(weight, 1))
        eff_w = round(weight, 1) if enabled else 0.0
        sig_parts.append(f"{k}:{'1' if enabled else '0'}:{eff_w:g}")
    config_sig = "|".join(sig_parts)

    scores_map = {
        "critical":   critical_score,
        "required":   required_score,
        "preferred":  preferred_score,
        "education":  education_score,
        "experience": experience_score,
    }
    parts = []
    for k, val in scores_map.items():
        enabled, weight = cfg_norm[k]
        if enabled and weight > 0 and val is not None:
            parts.append((val, weight))
    total_score = round(min(sum(v * w for v, w in parts) / sum(w for _, w in parts), 100.0), 1) if parts else 0.0

    return {
        "score_version": 4,
        "config_sig":        config_sig,
        "education_score":   education_score,
        "experience_score":  experience_score,
        "score":             total_score,
        "critical_score":    critical_score,
        "required_score":    required_score,
        "preferred_score":   preferred_score,
        "critical_matched":  len(crit_matched),
        "critical_total":    total_critical,
        "required_matched":  len(req_matched),
        "required_total":    total_required,
        "preferred_matched": len(pref_matched),
        "preferred_total":   total_preferred,
        "matched_skills":    crit_matched + req_matched + pref_matched,
        "missing_skills":    crit_missing + req_missing + pref_missing,
        "partial_skills":    crit_partial + req_partial + pref_partial,
    }


# ---------------------------------------------------------------------------
# Resume completeness score (independent of role matching)
# ---------------------------------------------------------------------------

def compute_resume_ats_score(candidate: Dict) -> float:
    """Compute a simple ATS readiness score based on profile completeness (0–100)."""
    num_skills   = len(candidate.get("skills", []))
    exp          = candidate.get("total_experience_years") or candidate.get("exp_years") or 0
    loc_points   = 10 if candidate.get("location") else 0
    skill_points = min(num_skills * 5, 50)
    exp_points   = min(exp * 5, 40)
    return skill_points + exp_points + loc_points
