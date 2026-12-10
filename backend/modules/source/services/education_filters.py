"""Explicit degree aliases and deterministic degree extraction."""
import re

GROUPS = [
    ("B.Tech", "Bachelor of Technology", "Bachelor of Tech"),
    ("M.Tech", "Master of Technology", "Master of Tech"),
    ("B.E.", "Bachelor of Engineering"),
    ("M.E.", "Master of Engineering"),
    ("B.Sc", "Bachelor of Science", "Bachelors in Computer Science"),
    ("M.Sc", "Master of Science"),
    ("BCA", "Bachelor of Computer Applications"),
    ("MCA", "Master of Computer Applications"),
    ("BBA", "Bachelor of Business Administration"),
    ("MBA", "Master of Business Administration"),
    ("B.Com", "Bachelor of Commerce"),
    ("M.Com", "Master of Commerce"),
    ("PhD", "Ph.D", "Doctor of Philosophy"),
    ("Diploma",),
]

BACHELOR_INDICES = {0, 2, 4, 6, 8, 10}
MASTER_INDICES = {1, 3, 5, 7, 9, 11}


def normalize(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def degree_keys(value):
    key = normalize(value)
    if not key:
        return set()

    matched = set()
    for group in GROUPS:
        keys = {normalize(v) for v in group}
        if key in keys:
            return keys
        # Match compound phrases like "M.Tech in Computer Science", "MBA (HR)", "B.Sc. Computer Science"
        for k in keys:
            if len(k) >= 3 and (key.startswith(k) or k in key):
                matched.update(keys)
            elif len(k) == 2 and key.startswith(k):
                matched.update(keys)

    if matched:
        return matched

    raw_lower = str(value or "").lower()
    if "bachelor" in raw_lower or "undergraduate" in raw_lower:
        out = {key, "bachelor", "bachelors"}
        for idx in BACHELOR_INDICES:
            out.update(normalize(v) for v in GROUPS[idx])
        return out
    if "master" in raw_lower or "postgraduate" in raw_lower:
        out = {key, "master", "masters"}
        for idx in MASTER_INDICES:
            out.update(normalize(v) for v in GROUPS[idx])
        return out

    return {key}


_CASE_INSENSITIVE_DEGREES = [
    ("B.Tech", r"\b(?:B\.?\s*Tech|Bachelor\s+of\s+Tech(?:nology)?)\b"),
    ("M.Tech", r"\b(?:M\.?\s*Tech|Master\s+of\s+Tech(?:nology)?)\b"),
    ("B.E.", r"\bBachelor\s+of\s+Engineering\b"),
    ("M.E.", r"\bMaster\s+of\s+Engineering\b"),
    ("B.Sc", r"\b(?:B\.?\s*Sc|Bachelor\s+of\s+Science|Bachelors?\s+in\s+[\w\s]{2,30})\b"),
    ("M.Sc", r"\b(?:M\.?\s*Sc|Master\s+of\s+Science|Masters?\s+in\s+[\w\s]{2,30})\b"),
    ("BCA", r"\b(?:B\.?\s*C\.?\s*A|Bachelor\s+of\s+Computer\s+Applications?)\b"),
    ("MCA", r"\b(?:M\.?\s*C\.?\s*A|Master\s+of\s+Computer\s+Applications?)\b"),
    ("BBA", r"\b(?:B\.?\s*B\.?\s*A|Bachelor\s+of\s+Business\s+Administration)\b"),
    ("MBA", r"\b(?:M\.?\s*B\.?\s*A|Master\s+of\s+Business\s+Administration)\b"),
    ("B.Com", r"\b(?:B\.?\s*Com|Bachelor\s+of\s+Commerce)\b"),
    ("M.Com", r"\b(?:M\.?\s*Com|Master\s+of\s+Commerce)\b"),
    ("PhD", r"\b(?:Ph\.?\s*D|Doctor\s+of\s+Philosophy)\b"),
    ("Diploma", r"\bDiploma\b"),
]

# Require uppercase for B.E. / M.E. abbreviations so English words "be" / "me" never match
_CASE_SENSITIVE_DEGREES = [
    ("B.E.", r"\bB\.?\s*E\.?(?=\s|,|;|\)|/|$)"),
    ("M.E.", r"\bM\.?\s*E\.?(?=\s|,|;|\)|/|$)"),
]


def extract_education_from_text(text: str):
    """Extract canonical degree dicts deterministically from resume text."""
    if not text:
        return []
    found = []
    seen = set()
    for canonical, pat in _CASE_INSENSITIVE_DEGREES:
        if re.search(pat, text, re.IGNORECASE):
            if canonical not in seen:
                seen.add(canonical)
                found.append({"degree": canonical, "institution": "", "field_of_study": ""})
    for canonical, pat in _CASE_SENSITIVE_DEGREES:
        if re.search(pat, text):
            if canonical not in seen:
                seen.add(canonical)
                found.append({"degree": canonical, "institution": "", "field_of_study": ""})
    return found
