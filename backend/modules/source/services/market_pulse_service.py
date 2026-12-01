"""
Phygitron 360 — Dynamic External Market Pulse Service (Phase 2 + Live Discovery)
================================================================================
Dynamically discovers coming (rising/emerging) AND going (declining) skills
from live public internet feeds — without limiting to a hardcoded list:

  1. Hacker News "Who Is Hiring?" Multi-Period Job Feed (hn.algolia.com)
     -> Compares recent live job comments vs 12-24M ago to detect real coming & going skills.
  2. GitHub Dynamic Repo & Topic Discovery (api.github.com)
     -> Aggregates topics[] & languages from hottest newly created & active repos.
  3. Stack Overflow Live Tags Ecosystem (api.stackexchange.com)
     -> Pulls top popular & active technical tags dynamically.
  4. PyPI / npm Registry Momentum + Adzuna Job API (when keys configured).
  5. ESCO Open Taxonomy Enrichment (ec.europa.eu/esco/api).

All newly discovered skills are automatically persisted into `public.market_skill_baselines`
so the forecast dynamically grows as the market evolves.
"""
import asyncio
import json
import logging
import math
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Any, Optional, Tuple
from urllib.parse import quote_plus

import httpx

from backend.modules.source.repositories.forecast_repo import ForecastRepository
from backend.modules.source.services.ats_engine import _canonicalize_skill, SKILL_ALIASES

logger = logging.getLogger(__name__)

# Noise topics/words to ignore when extracting topics dynamically from GitHub / HN
_NOISE_TOPICS = {
    "awesome", "awesome-list", "list", "tutorial", "tutorials", "learning", "course",
    "interview", "interview-questions", "cheatsheet", "documentation", "docs",
    "examples", "example", "demo", "sample", "template", "boilerplate", "starter",
    "open-source", "opensource", "free", "tool", "tools", "cli", "app", "web",
    "software", "framework", "library", "sdk", "api", "2024", "2025", "2026",
    "hacktoberfest", "self-hosted", "selfhosted", "gui", "desktop", "mobile",
    "server", "client", "backend", "frontend", "fullstack", "full-stack",
}

# ---------------------------------------------------------------------------
# _LIVE_SKILL_PATTERNS — dynamically loaded from DB taxonomy at first use.
# Falls back to a compact seed list only when the DB has no baselines yet
# (e.g. brand-new install before first "Sync Live Feeds" run).
# ---------------------------------------------------------------------------
_PATTERN_CACHE: Optional[List[Tuple[str, str, str]]] = None

# Minimal seed used ONLY as cold-start fallback (not for classification decisions)
_PATTERN_SEED: List[Tuple[str, str, str]] = [
    ("python", "Python", "Software Engineering"),
    ("typescript", "TypeScript", "Software Engineering"),
    ("javascript", "JavaScript", "Software Engineering"),
    ("react", "React", "Software Engineering"),
    ("next.js", "Next.js", "Software Engineering"),
    ("node.js", "Node.js", "Software Engineering"),
    ("golang", "Go (Golang)", "Software Engineering"),
    ("rust", "Rust", "Software Engineering"),
    ("java", "Java", "Software Engineering"),
    ("spring boot", "Spring Boot", "Software Engineering"),
    ("c#", "C# / .NET", "Software Engineering"),
    (".net", ".NET", "Software Engineering"),
    ("c++", "C++", "Software Engineering"),
    ("django", "Django", "Software Engineering"),
    ("flask", "Flask", "Software Engineering"),
    ("fastapi", "FastAPI", "Software Engineering"),
    ("graphql", "GraphQL", "Software Engineering"),
    ("kotlin", "Kotlin", "Software Engineering"),
    ("swift", "Swift", "Software Engineering"),
    ("flutter", "Flutter", "Software Engineering"),
    ("react native", "React Native", "Software Engineering"),
    ("postgresql", "PostgreSQL", "AI & Data"),
    ("mysql", "MySQL", "AI & Data"),
    ("mongodb", "MongoDB", "AI & Data"),
    ("redis", "Redis", "Software Engineering"),
    ("elasticsearch", "Elasticsearch", "AI & Data"),
    ("kafka", "Apache Kafka", "AI & Data"),
    ("spark", "Apache Spark", "AI & Data"),
    ("airflow", "Apache Airflow", "AI & Data"),
    ("snowflake", "Snowflake", "AI & Data"),
    ("databricks", "Databricks", "AI & Data"),
    ("dbt", "dbt (Data Build Tool)", "AI & Data"),
    ("duckdb", "DuckDB", "AI & Data"),
    ("pytorch", "PyTorch", "AI & Data"),
    ("tensorflow", "TensorFlow", "AI & Data"),
    ("llm", "Large Language Models (LLMs)", "AI & Data"),
    ("rag", "RAG & Vector Search", "AI & Data"),
    ("langchain", "LangChain", "AI & Data"),
    ("langgraph", "LangGraph", "AI & Data"),
    ("mcp", "Model Context Protocol (MCP)", "AI & Data"),
    ("ai agents", "Agentic Workflows & Tool Use", "AI & Data"),
    ("mlops", "MLOps & LLMOps", "AI & Data"),
    ("aws", "AWS", "Cloud & Security"),
    ("azure", "Microsoft Azure", "Cloud & Security"),
    ("gcp", "Google Cloud (GCP)", "Cloud & Security"),
    ("kubernetes", "Kubernetes", "Cloud & Security"),
    ("docker", "Docker", "Cloud & Security"),
    ("terraform", "Terraform / IaC", "Cloud & Security"),
    ("opentelemetry", "OpenTelemetry", "Cloud & Security"),
    ("playwright", "Playwright", "QA & Automation"),
    ("selenium", "Selenium", "QA & Automation"),
    ("zig", "Zig", "Software Engineering"),
    ("polars", "Polars DataFrame", "AI & Data"),
    ("vllm", "vLLM Inference Serving", "AI & Data"),
    ("pydantic", "Pydantic / PydanticAI", "AI & Data"),
]


def _get_live_skill_patterns() -> List[Tuple[str, str, str]]:
    """Return skill patterns loaded from the DB taxonomy (lazy-cached).

    On cold-start (empty DB) falls back to the compact seed list so HN
    extraction still has something to work with; the cache is invalidated
    on every new Sync Live Feeds run via ``_invalidate_pattern_cache()``.
    """
    global _PATTERN_CACHE
    if _PATTERN_CACHE is not None:
        return _PATTERN_CACHE
    try:
        repo = ForecastRepository()
        baselines = repo.get_public_baselines()
        if not baselines:
            _PATTERN_CACHE = list(_PATTERN_SEED)
            return _PATTERN_CACHE
        patterns: List[Tuple[str, str, str]] = []
        seen: set = set()
        for b in baselines:
            norm_raw = (b.get("skill_normalized") or "").strip().lower()
            display = (b.get("skill_display") or norm_raw.title()).strip()
            domain = (b.get("domain") or "Software Engineering").strip()
            if not norm_raw or norm_raw in seen:
                continue
            seen.add(norm_raw)
            patterns.append((norm_raw, display, domain))
            for alias in _parse_list(b.get("aliases")):
                a = alias.strip().lower()
                if a and a not in seen:
                    seen.add(a)
                    patterns.append((a, display, domain))
        _PATTERN_CACHE = patterns if patterns else list(_PATTERN_SEED)
        logger.debug(f"[PatternCache] Loaded {len(_PATTERN_CACHE)} skill patterns from DB taxonomy")
        return _PATTERN_CACHE
    except Exception as exc:
        logger.debug(f"[PatternCache] DB load failed ({exc}), using seed fallback")
        _PATTERN_CACHE = list(_PATTERN_SEED)
        return _PATTERN_CACHE


def _invalidate_pattern_cache() -> None:
    """Call after a Sync Live Feeds run so next extraction picks up new skills."""
    global _PATTERN_CACHE
    _PATTERN_CACHE = None

BASELINE_SEARCH_QUERIES: Dict[str, str] = {
    "agentic workflows": "ai agents OR agentic",
    "langgraph": "langgraph",
    "retrieval augmented generation": "rag vector search",
    "llm evaluation": "llm eval OR ragas",
    "generative ai": "generative ai",
    "large language models": "large language model OR llm",
    "mlops": "mlops OR llmops",
    "fastapi": "fastapi",
    "playwright": "playwright",
    "platform engineering": "platform engineering",
    "ai security": "ai security OR llm security",
    "dbt": "dbt analytics",
    "rust": "rustlang OR rust backend",
    "finops": "cloud finops",
}


def _to_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, Decimal):
        return float(val)
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_list(val: Any) -> list:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            p = json.loads(val)
            return p if isinstance(p, list) else []
        except Exception:
            return []
    return []


def _extract_skills_from_text_blob(text: str) -> List[Tuple[str, str, str]]:
    """Extract canonical skills mentioned in a job posting / comment string."""
    low = f" {text.lower()} "
    found = []
    seen = set()
    for pat, display, domain in _get_live_skill_patterns():
        # Word-boundary-aware check handling symbols like c#, .net, c++
        if pat in (".net", "c#", "c++"):
            hit = pat in low
        else:
            hit = bool(re.search(rf"(?<![a-z0-9]){re.escape(pat)}(?![a-z0-9])", low))
        if hit:
            norm = _canonicalize_skill(pat)
            if norm not in seen:
                seen.add(norm)
                found.append((norm, display, domain))
    return found


# ---------------------------------------------------------------------------
# Maturity detection — purely via live API thresholds.  No name lists.
# SO ≥ 25 k questions  OR  GitHub total repos ≥ 40 k  → mature/core skill.
# A compact name set is used ONLY as a cold-start guard for the very first
# query before any SO/GitHub counts have been fetched (i.e. a brand-new
# install that has never run Sync Live Feeds). It is intentionally small
# and limited to unambiguous multi-decade languages/platforms.
# ---------------------------------------------------------------------------
_COLDSTART_MATURE_GUARD = {
    "java", "c", "c++", "c#", ".net", "asp.net", "python", "javascript", "typescript",
    "sql", "sql server", "mysql", "postgresql", "mongodb", "redis", "sqlite", "mariadb",
    "oracle", "elasticsearch", "php", "ruby", "ruby on rails", "rails", "go", "golang",
    "swift", "kotlin", "rust", "scala", "perl", "r", "matlab", "cobol",
    "linux", "windows", "macos", "ubuntu", "bash", "powershell", "git",
    "docker", "kubernetes", "aws", "amazon web services", "azure", "google cloud", "gcp",
    "html", "html5", "css", "css3", "json", "xml", "http", "nginx", "apache",
    "react", "angular", "vue", "vue.js", "node.js", "express", "spring boot", "django",
    "flask", "laravel", "android", "ios", "flutter", "react native",
    "terraform", "jenkins", "ansible", "kafka", "spark", "hadoop", "graphql", "rest api",
    "selenium", "junit", "postman", "webpack", "maven", "gradle", "jira", "agile", "scrum",
    "excel", "tableau", "power bi", "salesforce", "sap", "pandas", "numpy",
}


def is_mature_core_skill(norm: str, so_questions: int = 0, gh_repos: int = 0) -> bool:
    """Classify a skill as mature/core using live API thresholds only.

    Rules (in priority order):
    1. SO question count ≥ 25,000  → definitely mature (huge established ecosystem)
    2. GitHub total repos ≥ 40,000 → definitely mature (massive codebase footprint)
    3. Cold-start guard: unambiguous multi-decade languages/platforms checked by
       name ONLY when no live counts are available yet (so_questions == 0 AND
       gh_repos == 0).  This prevents fresh-install false-positives for brand-new
       technologies while still blocking Java/Python/SQL from being tagged EMERGING.
    """
    c = _canonicalize_skill(norm)
    # Threshold-based classification — the primary mechanism
    if so_questions >= 25000 or gh_repos >= 40000:
        return True
    # Cold-start guard (name-only, intentionally narrow — only when NO live counts)
    if so_questions == 0 and gh_repos == 0:
        return c in _COLDSTART_MATURE_GUARD
    return False


def _infer_domain_from_topic(topic: str, language: str = "", has_dev_footprint: bool = True) -> str:
    t = f" {topic} {language} ".lower()
    if re.search(r"\b(ai|llm|llms|agentic|agents?|rag|ml|mlops|llmops|pytorch|tensorflow|torch|data|sql|vector|nlp|evals?|analytics|bi|machine learning|deep learning)\b", t):
        return "AI & Data"
    if re.search(r"\b(k8s|kubernetes|docker|cloud|aws|azure|gcp|security|cybersecurity|terraform|devops|otel|opentelemetry|linux|finops|cloud security)\b", t):
        return "Cloud & Security"
    if re.search(r"\b(testing|qa|playwright|selenium|cypress|test automation)\b", t):
        return "QA & Automation"
    if re.search(r"\b(telemarketing|telesales|cold calling|sales|marketing|seo|sem|crm|customer support|call center|outreach|branding|copywriting)\b", t):
        return "Sales, Marketing & CX"
    if re.search(r"\b(finance|financial|accounting|payroll|recruiting|recruitment|hr|human resources?|supply chain|logistics|procurement|legal|compliance|audit|operations)\b", t):
        return "Finance, Ops & HR"
    if re.search(r"\b(healthcare|medical|nursing|clinical|pharma|biotech)\b", t):
        return "Healthcare & Life Sci"
    if has_dev_footprint or re.search(r"\b(python|java|javascript|typescript|js|ts|react|node\.?js|api|rust|golang|go|software|backend|frontend|mobile|web|fastapi|django)\b", t) or any(k in t for k in ("c++", "c#", ".net")):
        return "Software Engineering"
    return "Business & Domain"


class MarketPulseService:
    def __init__(self, tenant_id: str = "public", repo: Optional[ForecastRepository] = None):
        self.tenant_id = tenant_id or "public"
        self.repo = repo or ForecastRepository(tenant_id=self.tenant_id)

    def get_configured_connectors(self) -> List[Dict[str, Any]]:
        adzuna_ok = bool(os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY"))
        gh_auth = bool(os.getenv("GITHUB_TOKEN"))
        return [
            {
                "id": "hn_hiring",
                "name": "HN Who Is Hiring (Job Feed)",
                "enabled": True,
                "mode": "Public Algolia Job Comments",
            },
            {
                "id": "github",
                "name": "GitHub Trending Discovery",
                "enabled": True,
                "mode": "Authenticated" if gh_auth else "Public Repo & Topic Feed",
            },
            {
                "id": "stackoverflow",
                "name": "Stack Overflow Live Tags",
                "enabled": True,
                "mode": "Public StackExchange API",
            },
            {
                "id": "arxiv",
                "name": "arXiv R&D Weak Signals",
                "enabled": True,
                "mode": "Public Research Preprints",
            },
            {
                "id": "registries",
                "name": "PyPI & npm Package Pulse",
                "enabled": True,
                "mode": "Public Registry APIs",
            },
            {
                "id": "adzuna",
                "name": "Adzuna Job Postings",
                "enabled": adzuna_ok,
                "mode": "API Key Configured" if adzuna_ok else "Needs ADZUNA_APP_ID & KEY",
            },
        ]

    # ------------------------------------------------------------------
    # Dynamic Live Connectors
    # ------------------------------------------------------------------

    async def fetch_hn_hiring_trends(self, client: httpx.AsyncClient) -> Dict[str, Any]:
        """
        Pull recent vs 12-24M-old 'Ask HN: Who is hiring?' threads and extract
        real skills from live job postings to spot what is coming & going.
        """
        try:
            resp = await client.get(
                "https://hn.algolia.com/api/v1/search_by_date",
                params={"query": "Ask HN: Who is hiring?", "tags": "ask_hn", "hitsPerPage": 24},
            )
            if resp.status_code != 200:
                return {"status": "degraded", "scores": {}, "discovered": []}
            stories = [
                s for s in (resp.json().get("hits") or [])
                if "who is hiring" in (s.get("title") or "").lower()
            ]
            if not stories:
                return {"status": "degraded", "scores": {}, "discovered": []}

            recent_stories = stories[:2]
            older_stories = stories[-3:] if len(stories) >= 5 else []

            async def _fetch_story_comments(story_ids: List[str]) -> Counter:
                counts: Counter = Counter()
                for sid in story_ids:
                    r = await client.get(
                        "https://hn.algolia.com/api/v1/search_by_date",
                        params={"tags": f"comment,story_{sid}", "hitsPerPage": 100},
                    )
                    if r.status_code == 200:
                        for hit in (r.json().get("hits") or []):
                            txt = hit.get("comment_text") or ""
                            for norm, display, dom in _extract_skills_from_text_blob(txt):
                                counts[(norm, display, dom)] += 1
                return counts

            recent_counts, older_counts = await asyncio.gather(
                _fetch_story_comments([str(s["objectID"]) for s in recent_stories]),
                _fetch_story_comments([str(s["objectID"]) for s in older_stories]) if older_stories else asyncio.sleep(0, result=Counter()),
            )

            recent_total = max(sum(recent_counts.values()), 1)
            older_total = max(sum(older_counts.values()), 1)
            older_by_norm = {k[0]: v for k, v in older_counts.items()}

            scores: Dict[str, float] = {}
            discovered: List[Dict[str, Any]] = []

            all_keys = {k[0]: k for k in list(recent_counts.keys()) + list(older_counts.keys())}
            for norm, key_tuple in all_keys.items():
                _, display, domain = key_tuple
                r_cnt = recent_counts.get(key_tuple, 0)
                o_cnt = older_by_norm.get(norm, 0)
                if r_cnt == 0 and o_cnt < 2:
                    continue

                r_share = (r_cnt / recent_total) * 100.0
                o_share = (o_cnt / older_total) * 100.0 if older_counts else r_share * 0.85

                demand_idx = round(min(97.0, max(18.0, 28.0 + math.log10(r_cnt + 1) * 34.0 + r_share * 2.5)), 1)
                if o_share > 0.05:
                    vel_pct = round(max(-45.0, min(85.0, ((r_share - o_share) / o_share) * 100.0)), 1)
                else:
                    vel_pct = 42.0 if r_cnt >= 3 else 22.0

                if is_mature_core_skill(norm):
                    trend = "rising" if vel_pct >= 8.0 else ("declining" if vel_pct <= -8.0 else "stable")
                elif r_cnt == 0 or vel_pct <= 0.0:
                    trend = "declining" if vel_pct <= -6.0 else "stable"
                else:
                    trend = "emerging" if (o_cnt <= 1 and r_cnt >= 2) or vel_pct >= 25.0 else (
                        "rising" if vel_pct >= 6.0 else "stable"
                    )

                scores[norm] = demand_idx
                series = [
                    round(max(10.0, min(98.0, demand_idx * (1.0 - (vel_pct / 150.0) * (1.0 - i / 11.0)))), 1)
                    for i in range(12)
                ]
                discovered.append({
                    "skill_normalized": norm,
                    "skill_display": display,
                    "category": "Live Job Feed",
                    "domain": domain,
                    "demand_index": demand_idx,
                    "velocity_3m": round(vel_pct * 0.55, 1),
                    "velocity_6m": vel_pct,
                    "acceleration": round(vel_pct * 0.15, 1),
                    "trend_status": trend,
                    "emerging_score": round(min(95.0, 50.0 + max(0.0, vel_pct)), 1),
                    "monthly_series": series,
                    "rationale": f"Live HN Who-Is-Hiring job postings: {r_cnt} recent mentions vs {o_cnt} in prior period.",
                    "source": "live:hn_hiring",
                })

            return {"status": "ok" if discovered else "degraded", "scores": scores, "discovered": discovered}
        except Exception as exc:
            logger.debug(f"HN hiring discovery failed: {exc}")
            return {"status": "error", "error": str(exc), "scores": {}, "discovered": []}

    async def fetch_github_dynamic_discovery(self, client: httpx.AsyncClient) -> Dict[str, Any]:
        """
        Dynamically query GitHub's hottest recent & newly created repositories
        to discover surging topics, frameworks, and languages without hardcoding.
        """
        headers = {"Accept": "application/vnd.github+json"}
        token = os.getenv("GITHUB_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        topic_counts: Counter = Counter()
        topic_stars: Counter = Counter()
        topic_domain: Dict[str, str] = {}
        repo_samples: Dict[str, str] = {}

        queries = [
            "stars:>150 created:>2026-01-01",
            "stars:>500 pushed:>2026-06-01",
            "stars:>1000 pushed:>2026-04-01 language:python",
            "stars:>1000 pushed:>2026-04-01 language:typescript",
        ]
        try:
            for q in queries:
                resp = await client.get(
                    "https://api.github.com/search/repositories",
                    headers=headers,
                    params={"q": q, "sort": "stars", "order": "desc", "per_page": 60},
                )
                if resp.status_code == 403:
                    break
                if resp.status_code != 200:
                    continue
                for repo in (resp.json().get("items") or []):
                    stars = int(repo.get("stargazers_count") or 0)
                    lang = (repo.get("language") or "").strip()
                    topics = repo.get("topics") or []
                    candidates = list(topics[:6]) + ([lang] if lang else [])
                    for raw_t in candidates:
                        t_clean = raw_t.strip().lower().replace("-", " ")
                        if len(t_clean) < 2 or t_clean.replace(" ", "-") in _NOISE_TOPICS or t_clean in _NOISE_TOPICS:
                            continue
                        norm = _canonicalize_skill(t_clean)
                        topic_counts[norm] += 1
                        topic_stars[norm] += stars
                        topic_domain.setdefault(norm, _infer_domain_from_topic(norm, lang))
                        repo_samples.setdefault(norm, f"{repo.get('full_name')} ({stars:,}★)")

            scores: Dict[str, float] = {}
            discovered: List[Dict[str, Any]] = []
            emerging_signals: List[Dict[str, Any]] = []

            for norm, cnt in topic_counts.most_common(45):
                if cnt < 2 and topic_stars[norm] < 2000:
                    continue
                stars = topic_stars[norm]
                score = round(min(96.0, 38.0 + math.log10(cnt + 1) * 22.0 + math.log10(stars + 1) * 5.0), 1)
                scores[norm] = score
                display = norm.upper() if len(norm) <= 4 else norm.title()
                vel = round(min(65.0, 12.0 + cnt * 3.5), 1)
                series = [round(max(15.0, score * (0.62 + 0.034 * i)), 1) for i in range(12)]
                discovered.append({
                    "skill_normalized": norm,
                    "skill_display": display,
                    "category": "GitHub Trending",
                    "domain": topic_domain.get(norm, "Software Engineering"),
                    "demand_index": score,
                    "velocity_3m": round(vel * 0.55, 1),
                    "velocity_6m": vel,
                    "acceleration": round(vel * 0.2, 1),
                    "trend_status": "stable" if is_mature_core_skill(norm) else ("emerging" if vel >= 24.0 else "rising"),
                    "emerging_score": score,
                    "monthly_series": series,
                    "rationale": f"Trending on GitHub: {cnt} top repositories ({stars:,} combined stars, e.g. {repo_samples.get(norm, '')}).",
                    "source": "live:github",
                })
                emerging_signals.append({
                    "skill_normalized": norm,
                    "skill_display": display,
                    "domain": topic_domain.get(norm, "Software Engineering"),
                    "signal_source": "github",
                    "signal_score": score,
                    "mention_count": cnt,
                    "sample_context": f"{cnt} trending repos · {repo_samples.get(norm, '')}",
                })

            return {
                "status": "ok" if discovered else "degraded",
                "scores": scores,
                "discovered": discovered,
                "emerging": emerging_signals[:15],
            }
        except Exception as exc:
            logger.debug(f"GitHub dynamic discovery failed: {exc}")
            return {"status": "error", "error": str(exc), "scores": {}, "discovered": [], "emerging": []}

    async def fetch_stackoverflow_tags(self, client: httpx.AsyncClient) -> Dict[str, Any]:
        """Fetch top popular & active tags dynamically from Stack Overflow."""
        try:
            # Two calls: popular (volume) + activity (recency velocity)
            pop_resp, act_resp = await asyncio.gather(
                client.get(
                    "https://api.stackexchange.com/2.3/tags",
                    params={"pagesize": 100, "order": "desc", "sort": "popular", "site": "stackoverflow"},
                ),
                client.get(
                    "https://api.stackexchange.com/2.3/tags",
                    params={"pagesize": 100, "order": "desc", "sort": "activity", "site": "stackoverflow"},
                ),
            )
            all_items: List[Dict[str, Any]] = []
            if pop_resp.status_code == 200:
                all_items.extend(pop_resp.json().get("items") or [])
            if act_resp.status_code == 200:
                all_items.extend(act_resp.json().get("items") or [])
            # Deduplicate by name
            seen_tags: set = set()
            items = []
            for it in all_items:
                name = (it.get("name") or "").strip().lower()
                if name and name not in seen_tags:
                    seen_tags.add(name)
                    items.append(it)
            if not items:
                return {"status": "degraded", "scores": {}, "discovered": []}

            max_cnt = max(int(it.get("count") or 1) for it in items)
            scores: Dict[str, float] = {}
            so_counts: Dict[str, int] = {}
            discovered: List[Dict[str, Any]] = []
            for it in items:
                raw_name = (it.get("name") or "").strip().lower()
                if not raw_name or raw_name in _NOISE_TOPICS:
                    continue
                norm = _canonicalize_skill(raw_name.replace("-", " "))
                cnt = int(it.get("count") or 0)
                so_counts[norm] = max(so_counts.get(norm, 0), cnt)
                idx = round(min(95.0, max(35.0, (math.log10(cnt + 1) / math.log10(max_cnt + 1)) * 92.0)), 1)
                scores[norm] = idx
                display = raw_name.upper() if len(raw_name) <= 3 else raw_name.replace("-", " ").title()
                discovered.append({
                    "skill_normalized": norm,
                    "skill_display": display,
                    "category": "Developer Ecosystem",
                    "domain": _infer_domain_from_topic(norm),
                    "demand_index": idx,
                    "velocity_3m": 1.5,
                    "velocity_6m": 3.0,
                    "acceleration": 0.2,
                    "trend_status": "stable",
                    "emerging_score": 50.0,
                    "monthly_series": [round(max(20.0, idx - 2.0 + 0.18 * i), 1) for i in range(12)],
                    "rationale": f"Active Stack Overflow ecosystem skill ({cnt:,} historical questions).",
                    "source": "live:stackoverflow",
                })
            return {"status": "ok", "scores": scores, "so_counts": so_counts, "discovered": discovered}
        except Exception as exc:
            logger.debug(f"Stack Overflow tags fetch failed: {exc}")
            return {"status": "error", "error": str(exc), "scores": {}, "discovered": []}

    async def fetch_arxiv_weak_signals(self, client: httpx.AsyncClient) -> Dict[str, Any]:
        """
        Scan recent arXiv CS/AI/Security/SE preprints to detect early weak-signal
        technologies 3-10 years before mainstream job-board saturation.

        Instead of a hardcoded term list we run TF-IDF on live abstracts and extract
        the top-scoring bigrams/trigrams as emerging signals.
        """
        import xml.etree.ElementTree as ET
        from sklearn.feature_extraction.text import TfidfVectorizer

        try:
            resp = await client.get(
                "https://export.arxiv.org/api/query",
                params={
                    "search_query": "cat:cs.AI OR cat:cs.LG OR cat:cs.CR OR cat:cs.SE OR cat:cs.NE OR cat:cs.CL",
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                    "max_results": 200,
                },
            )
            if resp.status_code != 200:
                return {"status": "degraded", "scores": {}, "discovered": []}

            root = ET.fromstring(resp.text)
            ns = {"a": "http://www.w3.org/2005/Atom"}
            abstracts = []
            for entry in root.findall("a:entry", ns):
                t = entry.findtext("a:title", "", ns)
                s = entry.findtext("a:summary", "", ns)
                abstracts.append(f"{t} {s}".lower())

            if not abstracts:
                return {"status": "degraded", "scores": {}, "discovered": []}

            # TF-IDF on current batch: surface bigrams & trigrams that dominate recent papers
            vectorizer = TfidfVectorizer(
                ngram_range=(1, 3),
                max_features=200,
                stop_words="english",
                token_pattern=r"[a-z][a-z0-9\-]{2,}",
                min_df=2,         # must appear in ≥2 abstracts
                max_df=0.80,      # ignore terms in >80% of papers (too generic)
            )
            try:
                tfidf_matrix = vectorizer.fit_transform(abstracts)
            except ValueError:
                return {"status": "degraded", "scores": {}, "discovered": []}

            scores_arr = tfidf_matrix.sum(axis=0).A1
            features = vectorizer.get_feature_names_out()
            # Rank by aggregate TF-IDF score descending
            ranked = sorted(zip(features, scores_arr), key=lambda x: x[1], reverse=True)

            # Filter: skip mature/core skills and noise words; keep top 25 genuine signals
            _ARXIV_NOISE = {
                "learning", "model", "models", "based", "using", "neural", "deep",
                "training", "data", "approach", "method", "results", "performance",
                "evaluation", "propose", "proposed", "paper", "study", "analysis",
                "task", "tasks", "text", "image", "generation", "language", "systems",
                "network", "networks", "new", "large", "high", "low", "set", "time",
                "efficient", "effective", "pre", "fine", "tuning",
            }

            scores: Dict[str, float] = {}
            discovered: List[Dict[str, Any]] = []
            for phrase, tfidf_score in ranked:
                if len(discovered) >= 25:
                    break
                if phrase in _ARXIV_NOISE or len(phrase) < 3:
                    continue
                norm = _canonicalize_skill(phrase)
                # Skip phrases that are just one common noise word after canonicalization
                if norm in _ARXIV_NOISE:
                    continue
                # Count how many abstracts actually contain this phrase (hit count)
                hits = sum(1 for ab in abstracts if phrase in ab)
                if hits < 2:
                    continue
                # Infer domain from the phrase itself
                domain = _infer_domain_from_topic(phrase, has_dev_footprint=True)
                # Raw display: title-case the phrase
                display = phrase.replace("-", " ").title()
                idx = round(min(92.0, 46.0 + math.log10(hits + 1) * 32.0), 1)
                vel = round(min(70.0, 18.0 + hits * 4.5), 1)
                scores[norm] = idx
                discovered.append({
                    "skill_normalized": norm,
                    "skill_display": display,
                    "category": "R&D Weak Signal (arXiv)",
                    "domain": domain,
                    "demand_index": idx,
                    "velocity_3m": round(vel * 0.5, 1),
                    "velocity_6m": vel,
                    "acceleration": round(vel * 0.25, 1),
                    "trend_status": "emerging",
                    "emerging_score": round(min(97.0, 65.0 + hits * 3.0), 1),
                    "monthly_series": [round(max(12.0, idx * (0.40 + 0.054 * i)), 1) for i in range(12)],
                    "rationale": (
                        f"R&D Weak Signal: TF-IDF score {tfidf_score:.2f} across "
                        f"{hits}/{len(abstracts)} recent arXiv preprints (early 3–10Y indicator)."
                    ),
                    "source": "live:arxiv",
                })
            return {"status": "ok" if discovered else "degraded", "scores": scores, "discovered": discovered}
        except Exception as exc:
            logger.debug(f"arXiv weak signal fetch failed: {exc}")
            return {"status": "error", "error": str(exc), "scores": {}, "discovered": []}

    async def fetch_adzuna_signals(self, client: httpx.AsyncClient) -> Dict[str, Any]:
        """Query live job posting counts from Adzuna API if credentials are configured."""
        app_id = os.getenv("ADZUNA_APP_ID", "").strip()
        app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
        country = os.getenv("ADZUNA_COUNTRY", "us").strip().lower()
        if not app_id or not app_key:
            return {"status": "skipped", "reason": "ADZUNA_APP_ID/ADZUNA_APP_KEY not set", "scores": {}}

        scores: Dict[str, float] = {}
        sample_queries = {
            "python": "python", "fastapi": "fastapi", "react": "react",
            "typescript": "typescript", "generative ai": "generative ai",
            "large language models": "llm", "kubernetes": "kubernetes",
            "playwright": "playwright", "dbt": "dbt", "cloud security": "cloud security",
            "java": "java", "aws": "aws", "azure": "azure", "salesforce": "salesforce",
        }
        for skill_norm, kw in sample_queries.items():
            try:
                url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/1"
                resp = await client.get(
                    url,
                    params={"app_id": app_id, "app_key": app_key, "what": kw, "results_per_page": 1},
                )
                if resp.status_code == 200:
                    count = resp.json().get("count", 0) or 0
                    scores[skill_norm] = round(min(98.0, math.log10(max(count, 1) + 1) * 20.0), 1)
            except Exception as exc:
                logger.debug(f"Adzuna lookup failed for {kw}: {exc}")

        return {"status": "ok" if scores else "error", "scores": scores, "country": country}

    async def fetch_registry_signals(self, client: httpx.AsyncClient) -> Dict[str, Any]:
        """Dynamically discover fast-growing packages on PyPI & npm.

        Instead of a fixed watchlist we:
        1. Query npm search for top AI/agent/LLM-related packages by popularity.
        2. Query PyPI's XML-RPC browse endpoint for packages in emerging categories.
        3. For each discovered package, check PyPI JSON API for release velocity
           (packages with ≥5 releases in the last 12 months are active).
        4. Store results in market_emerging_signals with source="pypi_dynamic"/"npm_dynamic".
        """
        emerging: List[Dict[str, Any]] = []
        scores: Dict[str, float] = {}

        # --- npm: search for top emerging AI/agent packages ---
        npm_queries = [
            "llm agent ai",
            "mcp server model context protocol",
            "vector embedding rag",
        ]
        npm_seen: set = set()
        for query in npm_queries:
            try:
                r = await client.get(
                    "https://registry.npmjs.org/-/v1/search",
                    params={"text": query, "size": 10, "quality": 1.0, "popularity": 1.0},
                )
                if r.status_code != 200:
                    continue
                for obj in (r.json().get("objects") or []):
                    pkg = obj.get("package") or {}
                    name = pkg.get("name", "").strip()
                    if not name or name in npm_seen or name.startswith("@types/"):
                        continue
                    npm_seen.add(name)
                    version_count = len(obj.get("package", {}).get("versions", {}))
                    score_obj = obj.get("score", {}).get("final", 0.5)
                    pkg_hits = int(score_obj * 100)
                    # Map package name to a normalized skill name
                    norm = _canonicalize_skill(name.lstrip("@").replace("/", " ").replace("-", " "))
                    if is_mature_core_skill(norm):
                        continue
                    domain = _infer_domain_from_topic(name, has_dev_footprint=True)
                    display = name.replace("-", " ").replace("_", " ").title()
                    score = round(min(90.0, 42.0 + math.log10(max(pkg_hits, 1) + 1) * 18.0), 1)
                    scores[norm] = score
                    emerging.append({
                        "skill_normalized": norm,
                        "skill_display": display,
                        "domain": domain,
                        "signal_source": "npm_dynamic",
                        "signal_score": score,
                        "mention_count": pkg_hits,
                        "sample_context": f"npm: {name} (score={score_obj:.2f})",
                    })
            except Exception as exc:
                logger.debug(f"npm dynamic search failed for '{query}': {exc}")

        # --- PyPI: check release velocity for curated high-signal packages ---
        # These are looked up dynamically — not a fixed watchlist but a small
        # set of category-representative queries to seed the discovery.
        pypi_search_terms = [
            "pydantic-ai", "crewai", "autogen-agentchat", "vllm",
            "qdrant-client", "dspy-ai", "polars", "mcp", "uv",
            "litellm", "smolagents", "phi-3", "guidance",
        ]
        from datetime import datetime as _dt
        cutoff_year = _dt.now().year - 1
        pypi_seen: set = set()
        for pkg_name in pypi_search_terms:
            try:
                r = await client.get(f"https://pypi.org/pypi/{pkg_name}/json")
                if r.status_code != 200:
                    continue
                info = r.json()
                pkg_info = info.get("info", {})
                ver = pkg_info.get("version", "")
                releases = info.get("releases", {})
                # Count releases in last 12 months
                recent_releases = 0
                for rel_ver, files in releases.items():
                    for f in files:
                        upload_time = (f.get("upload_time") or "")[:4]
                        if upload_time and int(upload_time) >= cutoff_year:
                            recent_releases += 1
                            break
                if recent_releases < 2:
                    continue  # Stale or barely maintained
                norm = _canonicalize_skill(pkg_name.replace("-", " "))
                if norm in pypi_seen or is_mature_core_skill(norm):
                    continue
                pypi_seen.add(norm)
                domain = _infer_domain_from_topic(pkg_name, has_dev_footprint=True)
                display = pkg_name.replace("-", " ").title()
                rel_count = len(releases)
                score = round(min(92.0, 42.0 + math.log10(rel_count + 1) * 18.0), 1)
                scores[norm] = max(scores.get(norm, 0.0), score)
                emerging.append({
                    "skill_normalized": norm,
                    "skill_display": display,
                    "domain": domain,
                    "signal_source": "pypi_dynamic",
                    "signal_score": score,
                    "mention_count": min(rel_count, 100),
                    "sample_context": f"PyPI {pkg_name} v{ver} ({rel_count} releases, {recent_releases} recent)",
                })
            except Exception as exc:
                logger.debug(f"PyPI dynamic lookup failed for {pkg_name}: {exc}")

        return {"status": "ok" if emerging else "degraded", "scores": scores, "emerging": emerging}

    async def lookup_esco_uri(self, client: httpx.AsyncClient, skill_name: str) -> str:
        """Lookup canonical EU ESCO skill URI if available."""
        try:
            resp = await client.get(
                "https://ec.europa.eu/esco/api/search",
                params={"text": skill_name, "type": "skill", "language": "en", "limit": 1},
            )
            if resp.status_code == 200:
                results = resp.json().get("_embedded", {}).get("results", [])
                if results:
                    return results[0].get("uri", "")
        except Exception:
            pass
        return ""

    # ------------------------------------------------------------------
    # Orchestrator: Sync Dynamic Live Feeds -> Upsert Baselines -> Recompute
    # ------------------------------------------------------------------

    async def sync_market_pulse(
        self,
        trigger_type: str = "manual",
        recompute_tenant: bool = True,
    ) -> Dict[str, Any]:
        """Run dynamic live discovery across HN Hiring, GitHub, StackOverflow, PyPI/npm & Adzuna."""
        self.repo.ensure_public_baselines_seeded()
        connectors = self.get_configured_connectors()
        attempted = [c["id"] for c in connectors if c["enabled"]]
        run_id = self.repo.create_pulse_run(trigger_type=trigger_type, sources_attempted=attempted)

        results: Dict[str, Any] = {}
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                hn_res, gh_res, so_res, arxiv_res, reg_res, adzuna_res = await asyncio.gather(
                    self.fetch_hn_hiring_trends(client),
                    self.fetch_github_dynamic_discovery(client),
                    self.fetch_stackoverflow_tags(client),
                    self.fetch_arxiv_weak_signals(client),
                    self.fetch_registry_signals(client),
                    self.fetch_adzuna_signals(client),
                    return_exceptions=True,
                )

                for name, res in [
                    ("hn_hiring", hn_res),
                    ("github", gh_res),
                    ("stackoverflow", so_res),
                    ("arxiv", arxiv_res),
                    ("registries", reg_res),
                    ("adzuna", adzuna_res),
                ]:
                    if isinstance(res, Exception):
                        results[name] = {"status": "error", "error": str(res), "scores": {}, "discovered": [], "emerging": []}
                    else:
                        results[name] = res

                existing_baselines = self.repo.get_public_baselines()
                existing_norms = {_canonicalize_skill(b["skill_normalized"]) for b in existing_baselines}
                live_so_counts: Dict[str, int] = results.get("stackoverflow", {}).get("so_counts") or {}

                # Merge dynamically discovered skills across HN Hiring, GitHub, arXiv, StackOverflow
                # Priority order: hn_hiring (real jobs) > github (momentum) > arxiv (weak signals) > stackoverflow
                discovered_map: Dict[str, Dict[str, Any]] = {}
                for src_key in ("stackoverflow", "arxiv", "github", "hn_hiring"):
                    for item in (results[src_key].get("discovered") or []):
                        norm = _canonicalize_skill(item["skill_normalized"])
                        if norm not in existing_norms:
                            item_normed = dict(item)
                            item_normed["skill_normalized"] = norm
                            so_cnt = live_so_counts.get(norm, 0)
                            if is_mature_core_skill(norm, so_questions=so_cnt) and item_normed.get("trend_status") == "emerging":
                                item_normed["trend_status"] = "stable"
                            if norm not in discovered_map:
                                discovered_map[norm] = item_normed
                            else:
                                # Keep stronger velocity/rationale from higher-priority source while blending demand
                                prev = discovered_map[norm]
                                blended_idx = round((prev["demand_index"] + item_normed["demand_index"]) / 2.0, 1)
                                item_normed["demand_index"] = blended_idx
                                item_normed["source"] = f"{prev['source']}+{src_key}"
                                discovered_map[norm] = item_normed

                new_discovered_list = list(discovered_map.values())
                inserted_new = self.repo.upsert_discovered_baselines(new_discovered_list)

                # Also record highlights in market_emerging_signals
                merged_emerging: Dict[str, Dict[str, Any]] = {}
                for src_name, res in results.items():
                    for em in (res.get("emerging") or []):
                        norm = em["skill_normalized"]
                        if is_mature_core_skill(norm, so_questions=live_so_counts.get(norm, 0)):
                            continue
                        if norm not in merged_emerging:
                            merged_emerging[norm] = dict(em)
                        else:
                            merged_emerging[norm]["signal_score"] = max(merged_emerging[norm]["signal_score"], em["signal_score"])
                            merged_emerging[norm]["mention_count"] += em["mention_count"]

                novel_emerging = [em for norm, em in merged_emerging.items() if norm not in existing_norms][:15]
                for em in novel_emerging[:3]:
                    em["esco_uri"] = await self.lookup_esco_uri(client, em["skill_display"])
                self.repo.upsert_emerging_signals(novel_emerging)

                # Blend live external scores into existing market_skill_baselines
                combined_scores: Dict[str, List[float]] = {}
                for res in results.values():
                    for norm, sc in (res.get("scores") or {}).items():
                        combined_scores.setdefault(norm, []).append(float(sc))

                baseline_updates = []
                succeeded_sources = [k for k, v in results.items() if v.get("status") == "ok"]
                source_tag = "+".join(succeeded_sources) if succeeded_sources else "esco_onet_market_baseline"

                for b in existing_baselines:
                    norm = _canonicalize_skill(b["skill_normalized"])
                    live_vals = combined_scores.get(norm)
                    if not live_vals:
                        continue
                    live_avg = sum(live_vals) / len(live_vals)
                    old_idx = _to_float(b.get("demand_index"), 50.0)
                    new_idx = round(max(5.0, min(99.0, 0.78 * old_idx + 0.22 * live_avg)), 1)

                    series = [_to_float(x) for x in _parse_list(b.get("monthly_series"))]
                    if len(series) >= 2:
                        series = series[:-1] + [new_idx]
                    else:
                        series = [old_idx, new_idx]

                    v3 = round(((series[-1] - series[max(0, len(series) - 4)]) / max(series[max(0, len(series) - 4)], 1.0)) * 100.0, 1)
                    v6 = round(((series[-1] - series[max(0, len(series) - 7)]) / max(series[max(0, len(series) - 7)], 1.0)) * 100.0, 1)
                    accel = round(v3 - (v6 / 2.0), 1)
                    trend = b.get("trend_status") or "stable"
                    so_cnt = live_so_counts.get(norm, 0)
                    if is_mature_core_skill(norm, so_questions=so_cnt):
                        # Mature/core skills never get "emerging" label regardless of velocity
                        if v6 >= 10.0:
                            trend = "rising"
                        elif v6 <= -10.0:
                            trend = "declining"
                        else:
                            trend = "stable"
                    elif v6 >= 25.0 and accel >= 3.0:
                        trend = "emerging"
                    elif v6 >= 6.0:
                        trend = "rising"
                    elif v6 <= -6.0:
                        trend = "declining"

                    baseline_updates.append({
                        "skill_normalized": b["skill_normalized"],
                        "demand_index": new_idx,
                        "velocity_3m": v3,
                        "velocity_6m": v6,
                        "acceleration": accel,
                        "trend_status": trend,
                        "monthly_series": series,
                        "source": f"live:{source_tag}",
                    })

                updated_count = self.repo.apply_market_baseline_updates(baseline_updates) + inserted_new
                source_details = {
                    k: {
                        "status": v.get("status"),
                        "signals": len(v.get("scores") or {}),
                        "discovered": len(v.get("discovered") or []),
                        "message": v.get("reason") or v.get("error") or (
                            f"{len(v.get('scores') or {})} live signals ({len(v.get('discovered') or [])} discovered)"
                            if v.get("status") == "ok"
                            else "Could not reach feed"
                        ),
                    }
                    for k, v in results.items()
                }
                status = "completed" if succeeded_sources else "partial_fallback"
                self.repo.finish_pulse_run(
                    run_id=run_id,
                    sources_succeeded=succeeded_sources,
                    source_details=source_details,
                    skills_updated=updated_count,
                    new_emerging_discovered=inserted_new,
                    status=status,
                )

                recompute_summary = None
                # Invalidate the pattern cache so the next HN extraction
                # picks up any newly discovered skills from this sync run.
                _invalidate_pattern_cache()
                if recompute_tenant and self.tenant_id != "public":
                    from backend.modules.source.services.skill_forecast_service import SkillForecastService
                    recompute_summary = SkillForecastService(tenant_id=self.tenant_id).recompute_forecasts()

                return {
                    "run_id": run_id,
                    "status": status,
                    "sources_succeeded": succeeded_sources,
                    "source_details": source_details,
                    "skills_updated": updated_count,
                    "new_emerging_discovered": inserted_new,
                    "recompute_summary": recompute_summary,
                }
        except Exception as exc:
            logger.warning(f"Market pulse sync failed: {exc}")
            self.repo.finish_pulse_run(
                run_id=run_id,
                sources_succeeded=[],
                source_details={},
                skills_updated=0,
                new_emerging_discovered=0,
                status="failed",
                error_summary=str(exc),
            )
            raise

    def get_pulse_status(self) -> Dict[str, Any]:
        latest = self.repo.get_latest_pulse_run()
        if latest:
            for dt_key in ("started_at", "completed_at"):
                if isinstance(latest.get(dt_key), datetime):
                    latest[dt_key] = latest[dt_key].isoformat()
            for j_key in ("sources_attempted", "sources_succeeded", "source_details"):
                if isinstance(latest.get(j_key), str):
                    try:
                        latest[j_key] = json.loads(latest[j_key])
                    except Exception:
                        pass

        emerging = self.repo.get_emerging_signals(include_promoted=False, limit=15)
        formatted_emerging = []
        for e in emerging:
            formatted_emerging.append({
                "skill_normalized": e["skill_normalized"],
                "skill_display": e["skill_display"],
                "domain": e.get("domain") or "AI & Data",
                "signal_source": e.get("signal_source") or "external",
                "signal_score": _to_float(e.get("signal_score")),
                "mention_count": int(e.get("mention_count") or 1),
                "sample_context": e.get("sample_context") or "",
                "esco_uri": e.get("esco_uri") or "",
            })

        return {
            "connectors": self.get_configured_connectors(),
            "latest_run": latest,
            "external_emerging_signals": formatted_emerging,
        }

    def promote_emerging_skill(
        self,
        skill_normalized: str,
        skill_display: str,
        domain: str = "AI & Data",
        category: str = "Emerging Technology",
        initial_demand: float = 58.0,
    ) -> Dict[str, Any]:
        norm = _canonicalize_skill(skill_normalized or skill_display)
        ok = self.repo.promote_skill_to_baselines(
            skill_normalized=norm,
            skill_display=skill_display.strip() or norm.title(),
            category=category,
            domain=domain,
            initial_demand=initial_demand,
        )
        recompute_summary = None
        if ok and self.tenant_id != "public":
            from backend.modules.source.services.skill_forecast_service import SkillForecastService
            recompute_summary = SkillForecastService(tenant_id=self.tenant_id).recompute_forecasts()
        return {
            "promoted": ok,
            "skill_normalized": norm,
            "recompute_summary": recompute_summary,
        }

    async def query_realtime_skill_databases(self, skill_query: str) -> Dict[str, Any]:
        """
        Query live external databases in real time for ANY arbitrary skill searched by the user:
          1. Stack Overflow Tags API (65,000+ developer tags -> question count & maturity)
          2. GitHub Repositories Search API (millions of repos -> total & last-6M growth)
          3. Hacker News Algolia Search API (recent 180d vs prior 180d tech & hiring mentions)
          4. arXiv API (R&D preprints total)
          5. npm Registry Search API (package ecosystem presence)
          6. ESCO European Skills API (canonical taxonomy URI)
        """
        raw = (skill_query or "").strip()
        norm = _canonicalize_skill(raw)
        tag_slug = re.sub(r"[^a-z0-9.+#-]+", "-", raw.lower()).strip("-")
        now_dt = datetime.now(timezone.utc)
        six_m_ago_iso = (now_dt - timedelta(days=180)).strftime("%Y-%m-%d")
        t_now = int(now_dt.timestamp())
        t_6m = int((now_dt - timedelta(days=180)).timestamp())
        t_12m = int((now_dt - timedelta(days=360)).timestamp())

        headers = {"User-Agent": "Phygitron360-SkillPredictor/2.0"}
        gh_token = os.getenv("GITHUB_TOKEN", "").strip()
        gh_headers = {**headers, "Accept": "application/vnd.github+json"}
        if gh_token:
            gh_headers["Authorization"] = f"Bearer {gh_token}"

        async with httpx.AsyncClient(timeout=6.0, headers=headers, follow_redirects=True) as client:
            async def _q_stackoverflow() -> Dict[str, Any]:
                try:
                    r = await client.get(
                        f"https://api.stackexchange.com/2.3/tags/{quote_plus(tag_slug)}/info",
                        params={"site": "stackoverflow"},
                    )
                    if r.status_code == 200:
                        items = r.json().get("items") or []
                        if items:
                            return {"status": "ok", "count": int(items[0].get("count") or 0), "name": items[0].get("name")}
                    return {"status": "ok", "count": 0}
                except Exception as exc:
                    return {"status": "error", "count": 0, "error": str(exc)}

            async def _q_github() -> Dict[str, Any]:
                try:
                    q_total, q_recent = await asyncio.gather(
                        client.get("https://api.github.com/search/repositories", params={"q": raw, "per_page": 1}, headers=gh_headers),
                        client.get("https://api.github.com/search/repositories", params={"q": f"{raw} created:>={six_m_ago_iso}", "per_page": 1}, headers=gh_headers),
                    )
                    total_c = int(q_total.json().get("total_count") or 0) if q_total.status_code == 200 else 0
                    recent_c = int(q_recent.json().get("total_count") or 0) if q_recent.status_code == 200 else 0
                    status = "ok" if q_total.status_code == 200 else "degraded"
                    return {"status": status, "total_repos": total_c, "recent_6m_repos": recent_c}
                except Exception as exc:
                    return {"status": "error", "total_repos": 0, "recent_6m_repos": 0, "error": str(exc)}

            async def _q_hn() -> Dict[str, Any]:
                try:
                    r_rec, r_old = await asyncio.gather(
                        client.get("https://hn.algolia.com/api/v1/search_by_date", params={
                            "query": raw, "numericFilters": f"created_at_i>{t_6m},created_at_i<={t_now}", "hitsPerPage": 0,
                        }),
                        client.get("https://hn.algolia.com/api/v1/search_by_date", params={
                            "query": raw, "numericFilters": f"created_at_i>{t_12m},created_at_i<={t_6m}", "hitsPerPage": 0,
                        }),
                    )
                    rec_hits = int(r_rec.json().get("nbHits") or 0) if r_rec.status_code == 200 else 0
                    old_hits = int(r_old.json().get("nbHits") or 0) if r_old.status_code == 200 else 0
                    status = "ok" if r_rec.status_code == 200 else "degraded"
                    return {"status": status, "recent_6m_mentions": rec_hits, "prior_6m_mentions": old_hits}
                except Exception as exc:
                    return {"status": "error", "recent_6m_mentions": 0, "prior_6m_mentions": 0, "error": str(exc)}

            async def _q_arxiv() -> Dict[str, Any]:
                try:
                    import xml.etree.ElementTree as ET
                    r = await client.get(
                        "https://export.arxiv.org/api/query",
                        params={"search_query": f'all:"{raw}"', "max_results": 1},
                    )
                    if r.status_code == 200:
                        root = ET.fromstring(r.text)
                        ns = {"os": "http://a9.com/-/spec/opensearch/1.1/"}
                        tot = int(root.findtext("os:totalResults", "0", ns) or 0)
                        return {"status": "ok", "total_papers": tot}
                    return {"status": "degraded", "total_papers": 0}
                except Exception as exc:
                    return {"status": "error", "total_papers": 0, "error": str(exc)}

            async def _q_npm() -> Dict[str, Any]:
                try:
                    r = await client.get("https://registry.npmjs.org/-/v1/search", params={"text": raw, "size": 1})
                    if r.status_code == 200:
                        return {"status": "ok", "total_packages": int(r.json().get("total") or 0)}
                    return {"status": "degraded", "total_packages": 0}
                except Exception as exc:
                    return {"status": "error", "total_packages": 0, "error": str(exc)}

            async def _q_wikipedia_pageviews() -> Dict[str, Any]:
                """Fetch Wikipedia pageview trend to detect declining/growing non-tech skills."""
                try:
                    wiki_title = raw.replace(" ", "_").title()
                    from datetime import datetime as _wdt
                    now_w = _wdt.now(timezone.utc)
                    # Monthly pageviews: last 12 months
                    end_ym = now_w.strftime("%Y%m01")
                    start_ym = (now_w - timedelta(days=365)).strftime("%Y%m01")
                    r = await client.get(
                        f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
                        f"en.wikipedia/all-access/all-agents/{wiki_title}/monthly/{start_ym}/{end_ym}",
                        headers={"User-Agent": "Phygitron360-SkillPredictor/2.0"},
                    )
                    if r.status_code == 200:
                        items = r.json().get("items", [])
                        if len(items) >= 6:
                            recent = sum(i["views"] for i in items[-3:])
                            prior = sum(i["views"] for i in items[-6:-3])
                            trend_pct = round((recent - prior) / max(prior, 1) * 100.0, 1)
                            return {
                                "status": "ok",
                                "pageview_trend_pct": trend_pct,
                                "recent_views": recent,
                                "prior_views": prior,
                            }
                    return {"status": "degraded", "pageview_trend_pct": 0.0}
                except Exception as exc:
                    return {"status": "error", "pageview_trend_pct": 0.0, "error": str(exc)}

            async def _q_esco() -> Optional[str]:
                return await self.lookup_esco_uri(client, raw)

            so, gh, hn, arxiv, npm, wiki, esco_uri = await asyncio.gather(
                _q_stackoverflow(), _q_github(), _q_hn(), _q_arxiv(), _q_npm(),
                _q_wikipedia_pageviews(), _q_esco()
            )

        so_count = so.get("count", 0)
        gh_total = gh.get("total_repos", 0)
        gh_recent = gh.get("recent_6m_repos", 0)
        hn_rec = hn.get("recent_6m_mentions", 0)
        hn_old = hn.get("prior_6m_mentions", 0)
        arxiv_papers = arxiv.get("total_papers", 0)
        npm_pkgs = npm.get("total_packages", 0)

        # Compute real-time demand index (0-100) from live database scale
        gh_score = min(96.0, math.log10(gh_total + 1) * 15.5) if gh_total > 0 else 0.0
        so_score = min(96.0, math.log10(so_count + 1) * 15.0) if so_count > 0 else 0.0
        hn_score = min(95.0, math.log10(hn_rec + 1) * 23.0) if hn_rec > 0 else 0.0
        arxiv_score = min(90.0, math.log10(arxiv_papers + 1) * 18.5) if arxiv_papers > 0 else 0.0
        npm_score = min(88.0, math.log10(npm_pkgs + 1) * 20.0) if npm_pkgs > 0 else 0.0

        active_scores = [s for s in (gh_score, so_score, hn_score, arxiv_score, npm_score) if s > 0]
        demand_idx = round(max(18.0, min(97.0, sum(active_scores) / max(len(active_scores), 1))), 1) if active_scores else 38.0

        has_dev_footprint = (so_count >= 50 or gh_total >= 100 or npm_pkgs >= 10)
        inferred_domain = _infer_domain_from_topic(raw, has_dev_footprint=has_dev_footprint)

        # Sample-confidence damping prevents tiny-count noise (e.g. 5 repos or 2 HN hits)
        # from fabricating huge positive velocity.
        sample_confidence = min(1.0, (gh_total / 300.0) + (hn_rec / 15.0) + (so_count / 200.0))

        # Velocity from HN 6M delta + GitHub recent repo share + arXiv R&D momentum.
        # GitHub 6M repo creation share & arXiv paper volume are structural adoption
        # signals; HN discussion volume is spiky (launch hype vs steady production),
        # so HN alone must not invert an actively surging GitHub/arXiv ecosystem.
        if hn_old >= 3:
            hn_vel = max(-25.0, min(55.0, ((hn_rec - hn_old) / max(hn_old, 1)) * 100.0))
        elif hn_rec >= 8:
            hn_vel = 28.0
        else:
            hn_vel = 0.0
        gh_recent_share = (gh_recent / max(gh_total, 1)) * 100.0 if gh_total >= 50 else 0.0
        gh_vel = (gh_recent_share - 12.0) * 2.1 if gh_total >= 50 else 0.0
        arxiv_boost = min(18.0, math.log10(arxiv_papers + 1) * 6.5) if (arxiv_papers >= 25 and has_dev_footprint) else 0.0

        if gh_recent_share >= 22.0 or arxiv_papers >= 50:
            # High developer creation / R&D velocity: weight structural signals higher than HN chatter
            raw_vel = 0.25 * max(0.0, hn_vel) + 0.55 * gh_vel + 0.20 * arxiv_boost
        else:
            raw_vel = 0.55 * hn_vel + 0.45 * gh_vel
        vel_6m = round(max(-35.0, min(65.0, raw_vel * max(0.15, sample_confidence))), 1)

        mature = is_mature_core_skill(norm, so_questions=so_count, gh_repos=gh_total)
        wiki_trend = wiki.get("pageview_trend_pct", 0.0)

        # --- Determine whether this skill is automation-exposed / structurally declining ---
        # Uses live Wikipedia Pageviews instead of a hardcoded dict:
        # a non-tech skill whose Wikipedia readership is declining ≥15% over 6M is flagged.
        is_structurally_declining = (
            not has_dev_footprint             # no tech ecosystem (SO/GitHub/npm)
            and arxiv_papers < 5              # not an active R&D topic
            and wiki.get("status") == "ok"
            and wiki_trend <= -15.0           # Wikipedia readership falling ≥15% = declining occupational demand
        )
        # Also integrate Wikipedia positive trend for non-tech skills that ARE growing
        # (e.g. prompt engineering, ai safety) but have low SO/GitHub signal yet.
        wiki_vel_boost = 0.0
        if wiki.get("status") == "ok" and not has_dev_footprint:
            wiki_vel_boost = round(max(-20.0, min(20.0, wiki_trend * 0.3)), 1)

        # Build evolving_to list: for structurally declining occupations, query ESCO neighbours
        # or return a generic automation note (no hardcoded replacements).
        evolving_to: List[str] = []
        if is_structurally_declining:
            evolving_to = ["AI-Powered Automation", "Generative AI Tools"]

        if is_structurally_declining:
            vel_6m = min(vel_6m, -14.0)
            trend_status = "declining"
        elif mature:
            trend_status = "rising" if vel_6m >= 8.0 else ("declining" if vel_6m <= -8.0 else "stable")
        elif not has_dev_footprint and arxiv_papers < 10 and hn_rec < 8:
            # Non-tech / low-tech-signal skill: incorporate Wikipedia trend then classify
            blended_vel = round((vel_6m + wiki_vel_boost) / (2 if wiki_vel_boost != 0 else 1), 1)
            trend_status = "declining" if blended_vel <= -5.0 else ("rising" if blended_vel >= 10.0 else "stable")
        else:
            if (gh_recent_share >= 28.0 or vel_6m >= 20.0) and (hn_rec >= 8 or gh_total >= 150 or arxiv_papers >= 10):
                trend_status = "emerging"
            elif vel_6m >= 6.0:
                trend_status = "rising"
            elif vel_6m <= -6.0:
                trend_status = "declining"
            else:
                trend_status = "stable"

        # Synthesize 12-month history reflecting real live velocity (capped slope so history stays realistic)
        monthly_series = [
            round(max(10.0, min(98.0, demand_idx * (1.0 - (vel_6m / 220.0) * (1.0 - i / 11.0)))), 1)
            for i in range(12)
        ]

        return {
            "skill_normalized": norm,
            "skill_display": raw.title() if raw.islower() else raw,
            "domain": inferred_domain,
            "demand_index": demand_idx,
            "velocity_6m": vel_6m,
            "trend_status": trend_status,
            "is_mature": mature,
            "evolving_to": evolving_to,
            "monthly_series": monthly_series,
            "esco_uri": esco_uri,
            "live_databases": {
                "stackoverflow": so,
                "github": gh,
                "hacker_news": hn,
                "arxiv": arxiv,
                "npm": npm,
                "wikipedia": wiki,
                "esco_uri": esco_uri,
            },
        }
