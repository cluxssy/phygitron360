"""Tenant-scoped Talent Central (Source) settings service."""
import copy
import json
import logging
import re
from typing import Any, Dict, List, Optional

from backend.core.database import get_db_connection

logger = logging.getLogger(__name__)

DEFAULT_EDUCATION_OPTIONS: List[str] = [
    "B.Tech",
    "M.Tech",
    "B.E.",
    "M.E.",
    "B.Sc",
    "M.Sc",
    "BCA",
    "MCA",
    "BBA",
    "MBA",
    "B.Com",
    "M.Com",
    "PhD",
    "Diploma",
]

CRITERIA_KEYS = ("critical", "required", "preferred", "education", "experience")

DEFAULT_SCORING_CONFIG: Dict[str, Dict[str, Any]] = {
    "critical":   {"enabled": True, "weight": 35.0},
    "required":   {"enabled": True, "weight": 25.0},
    "preferred":  {"enabled": True, "weight": 10.0},
    "education":  {"enabled": True, "weight": 15.0},
    "experience": {"enabled": True, "weight": 15.0},
}

DEFAULT_VALUES_CARDS: List[Dict[str, Any]] = [
    {
        "title": "Goal-driven path",
        "paragraphs": [
            "We want the best outcomes for our customers, our products, and each other.",
            "Every teammate understands the mission and how their craft drives measurable success.",
            "Clarity keeps us aligned, energetic, and focused on results that matter.",
        ],
    },
    {
        "title": "Open communication",
        "paragraphs": [
            "We are open as a team and transparent in how we build and collaborate.",
            "We don't put walls up — honest feedback flows freely across every role.",
            "We become better when we share context, ideas, and diverse viewpoints.",
        ],
    },
    {
        "title": "Embrace responsibility",
        "paragraphs": [
            "We act like owners from day one.",
            "Let's empower each other to make smart decisions with confidence.",
            "When we see something that needs improvement, we step up and lead the fix.",
        ],
    },
    {
        "title": "Discover your potential",
        "paragraphs": [
            "We see capability beyond a resume and invest in people ready to grow.",
            "Through mentorship and high-impact projects, we unlock your best work together.",
        ],
    },
]

VALID_CAREERS_TEMPLATES = ("mosaic", "minimal", "gradient", "split", "board")

DEFAULT_CAREERS_BRANDING: Dict[str, Any] = {
    "template": "mosaic",
    "brand_name": "",
    "logo_url": "",
    "accent_color": "#7c3aed",
    "hero_title": "We See Your Potential,\nLet's Discover It Together",
    "hero_accent": "grow on a goal-driven path with us",
    "hero_subtitle": (
        "We are seeking committed professionals who are enthusiastic about helping us "
        "achieve our goal-driven path to success, embrace responsibility, and value open communication."
    ),
    "cta_text": "See open positions",
    "show_values_section": True,
    "values_heading": "Our values",
    "values_subheading": "What we love and stand for every day",
    "values": copy.deepcopy(DEFAULT_VALUES_CARDS),
    "show_powered_by": True,
}

DEFAULT_SOURCE_SETTINGS: Dict[str, Any] = {
    "scoring": copy.deepcopy(DEFAULT_SCORING_CONFIG),
    "education_options": list(DEFAULT_EDUCATION_OPTIONS),
    "auto_apply_role_filters": True,
    "careers_branding": copy.deepcopy(DEFAULT_CAREERS_BRANDING),
}


def scoring_signature(scoring: Optional[Dict[str, Any]]) -> str:
    """Return a deterministic string signature for a scoring configuration."""
    cfg = normalize_scoring_config(scoring, strict=False)
    parts = []
    for k in CRITERIA_KEYS:
        item = cfg[k]
        w = round(float(item["weight"]), 1) if item["enabled"] else 0.0
        parts.append(f"{k}:{'1' if item['enabled'] else '0'}:{w:g}")
    return "|".join(parts)


def normalize_education_options(raw_options: Any, fallback_to_default: bool = True) -> List[str]:
    if not isinstance(raw_options, list):
        return list(DEFAULT_EDUCATION_OPTIONS) if fallback_to_default else []
    seen = set()
    cleaned: List[str] = []
    for item in raw_options:
        val = str(item or "").strip()
        if not val:
            continue
        key = val.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(val)
    if not cleaned and fallback_to_default:
        return list(DEFAULT_EDUCATION_OPTIONS)
    return cleaned


def normalize_scoring_config(raw_scoring: Any, strict: bool = False) -> Dict[str, Dict[str, Any]]:
    src = raw_scoring if isinstance(raw_scoring, dict) else {}
    out: Dict[str, Dict[str, Any]] = {}
    for key in CRITERIA_KEYS:
        default_item = DEFAULT_SCORING_CONFIG[key]
        raw_item = src.get(key) if isinstance(src.get(key), dict) else {}
        enabled = bool(raw_item["enabled"]) if "enabled" in raw_item else default_item["enabled"]
        try:
            weight = float(raw_item["weight"]) if "weight" in raw_item else default_item["weight"]
        except (TypeError, ValueError):
            if strict:
                raise ValueError(f"Invalid weight for '{key}'")
            weight = default_item["weight"]
        if weight < 0 or weight > 100:
            if strict:
                raise ValueError(f"Weight for '{key}' must be between 0 and 100")
            weight = max(0.0, min(100.0, weight))
        out[key] = {"enabled": enabled, "weight": round(weight, 1)}

    if strict:
        enabled_items = [out[k] for k in CRITERIA_KEYS if out[k]["enabled"]]
        if not enabled_items:
            raise ValueError("At least one scoring criterion must be enabled")
        total = round(sum(item["weight"] for item in enabled_items), 1)
        if abs(total - 100.0) > 0.2:
            raise ValueError(f"Enabled scoring weights must sum to 100% (currently {total}%)")

    return out


_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _clean_text(val: Any, fallback: str = "", max_len: int = 500) -> str:
    txt = str(val if val is not None else fallback).strip()
    return txt[:max_len]


def normalize_careers_branding(raw: Any, strict: bool = False) -> Dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    defaults = copy.deepcopy(DEFAULT_CAREERS_BRANDING)

    raw_template = str(src.get("template") or defaults["template"]).strip().lower()
    if raw_template not in VALID_CAREERS_TEMPLATES:
        if strict:
            raise ValueError(f"Invalid template '{raw_template}'. Choose one of: {', '.join(VALID_CAREERS_TEMPLATES)}")
        raw_template = defaults["template"]

    brand_name = _clean_text(src.get("brand_name"), "", 120) if "brand_name" in src else ""

    raw_logo = _clean_text(src.get("logo_url"), "", 1024) if "logo_url" in src else ""
    if raw_logo:
        low = raw_logo.lower()
        allowed_logo = (
            low.startswith("https://")
            or low.startswith("http://")
            or low.startswith("/api/careers/")
        )
        if not allowed_logo:
            if strict:
                raise ValueError("Logo URL must start with https://, http://, or be an uploaded logo")
            raw_logo = ""

    raw_color = str(src.get("accent_color") or defaults["accent_color"]).strip()
    if not _HEX_COLOR_RE.fullmatch(raw_color):
        if strict:
            raise ValueError("Accent color must be a valid 6-digit hex code (e.g. #7c3aed)")
        raw_color = defaults["accent_color"]

    raw_values = src.get("values") if isinstance(src.get("values"), list) else defaults["values"]
    cleaned_values: List[Dict[str, Any]] = []
    for idx, card in enumerate(raw_values[:6]):
        if not isinstance(card, dict):
            continue
        title = _clean_text(card.get("title"), "", 80)
        raw_paras = card.get("paragraphs")
        if isinstance(raw_paras, str):
            paras = [line.strip()[:260] for line in raw_paras.splitlines() if line.strip()]
        elif isinstance(raw_paras, list):
            paras = [str(p or "").strip()[:260] for p in raw_paras if str(p or "").strip()]
        else:
            paras = []
        if title or paras:
            cleaned_values.append({
                "title": title or f"Value {idx + 1}",
                "paragraphs": paras[:4],
            })
    if not cleaned_values:
        cleaned_values = copy.deepcopy(DEFAULT_VALUES_CARDS)

    return {
        "template": raw_template,
        "brand_name": brand_name,
        "logo_url": raw_logo,
        "accent_color": raw_color.lower(),
        "hero_title": _clean_text(src.get("hero_title"), defaults["hero_title"], 180) if "hero_title" in src else defaults["hero_title"],
        "hero_accent": _clean_text(src.get("hero_accent"), defaults["hero_accent"], 120) if "hero_accent" in src else defaults["hero_accent"],
        "hero_subtitle": _clean_text(src.get("hero_subtitle"), defaults["hero_subtitle"], 600) if "hero_subtitle" in src else defaults["hero_subtitle"],
        "cta_text": _clean_text(src.get("cta_text"), defaults["cta_text"], 60) if "cta_text" in src else defaults["cta_text"],
        "show_values_section": bool(src.get("show_values_section", defaults["show_values_section"])),
        "values_heading": _clean_text(src.get("values_heading"), defaults["values_heading"], 80) if "values_heading" in src else defaults["values_heading"],
        "values_subheading": _clean_text(src.get("values_subheading"), defaults["values_subheading"], 180) if "values_subheading" in src else defaults["values_subheading"],
        "values": cleaned_values,
        "show_powered_by": bool(src.get("show_powered_by", defaults["show_powered_by"])),
    }


def normalize_settings_payload(raw: Any, strict: bool = False) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    scoring = normalize_scoring_config(data.get("scoring"), strict=strict)
    if "education_options" in data:
        edu = normalize_education_options(data.get("education_options"), fallback_to_default=False)
    else:
        edu = list(DEFAULT_EDUCATION_OPTIONS)
    auto_apply = bool(data.get("auto_apply_role_filters", True))
    careers_branding = normalize_careers_branding(data.get("careers_branding"), strict=strict)
    return {
        "scoring": scoring,
        "education_options": edu,
        "auto_apply_role_filters": auto_apply,
        "careers_branding": careers_branding,
    }


class SourceSettingsService:
    def __init__(self, tenant_id: str = "public"):
        self.tenant_id = tenant_id or "public"

    def _ensure_table(self, cur):
        cur.execute(f'SET search_path TO "{self.tenant_id}", public')
        cur.execute("SELECT to_regclass(%s)", (f"{self.tenant_id}.source_settings",))
        if cur.fetchone()[0] is None:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS source_settings (
                    id INTEGER PRIMARY KEY DEFAULT 1,
                    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn_ref = getattr(cur, "connection", None)
            if conn_ref:
                conn_ref.commit()

    def get_settings(self) -> Dict[str, Any]:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._ensure_table(cur)
                cur.execute("SELECT settings FROM source_settings WHERE id = 1")
                row = cur.fetchone()
                if not row or not row[0]:
                    return copy.deepcopy(DEFAULT_SOURCE_SETTINGS)
                return normalize_settings_payload(row[0], strict=False)
        finally:
            conn.close()

    def get_scoring_config(self) -> Dict[str, Dict[str, Any]]:
        try:
            return self.get_settings()["scoring"]
        except Exception as exc:
            logger.warning(f"Failed loading scoring config for tenant {self.tenant_id}: {exc}")
            return copy.deepcopy(DEFAULT_SCORING_CONFIG)

    def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_settings()
        old_sig = scoring_signature(current.get("scoring"))

        merged = {
            "scoring": payload.get("scoring", current["scoring"]),
            "education_options": payload.get("education_options", current["education_options"]),
            "auto_apply_role_filters": payload.get("auto_apply_role_filters", current["auto_apply_role_filters"]),
            "careers_branding": payload.get("careers_branding", current["careers_branding"]),
        }
        normalized = normalize_settings_payload(merged, strict=True)

        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._ensure_table(cur)
                cur.execute("""
                    INSERT INTO source_settings (id, settings, updated_at)
                    VALUES (1, %s::jsonb, CURRENT_TIMESTAMP)
                    ON CONFLICT (id) DO UPDATE
                    SET settings = EXCLUDED.settings, updated_at = CURRENT_TIMESTAMP
                """, (json.dumps(normalized),))
                conn.commit()
        finally:
            conn.close()

        new_sig = scoring_signature(normalized.get("scoring"))
        return {
            "settings": normalized,
            "scoring_changed": old_sig != new_sig,
        }

    def reset_settings(self) -> Dict[str, Any]:
        current = self.get_settings()
        old_sig = scoring_signature(current.get("scoring"))
        defaults = copy.deepcopy(DEFAULT_SOURCE_SETTINGS)

        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                self._ensure_table(cur)
                cur.execute("""
                    INSERT INTO source_settings (id, settings, updated_at)
                    VALUES (1, %s::jsonb, CURRENT_TIMESTAMP)
                    ON CONFLICT (id) DO UPDATE
                    SET settings = EXCLUDED.settings, updated_at = CURRENT_TIMESTAMP
                """, (json.dumps(defaults),))
                conn.commit()
        finally:
            conn.close()

        new_sig = scoring_signature(defaults.get("scoring"))
        return {
            "settings": defaults,
            "scoring_changed": old_sig != new_sig,
        }
