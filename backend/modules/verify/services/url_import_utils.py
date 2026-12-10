"""
Verify Module — Safe URL Fetching & Question Import Helpers
===========================================================
Provides SSRF-safe HTTP fetching and shared LeetCode / generic webpage
question extraction helpers for both Builder and Question Bank APIs.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx

LEETCODE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Content-Type": "application/json",
    "Referer": "https://leetcode.com/",
}

MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MB cap on scraped pages
MAX_REDIRECTS = 3


def _is_disallowed_ip(ip_str: str) -> bool:
    """Return True if an IP address is private, loopback, link-local, or otherwise non-public."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def validate_public_url(url: str) -> str:
    """
    Validate that a URL is an http(s) URL pointing solely to public IP addresses.
    Raises ValueError if the scheme, host, or resolved IP is unsafe (SSRF guard).
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("URL cannot be empty.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("Only http:// and https:// URLs are supported.")

    if parsed.username or parsed.password:
        raise ValueError("URLs containing embedded credentials are not allowed.")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("URL must include a valid hostname.")

    if hostname in ("localhost", "localhost.localdomain") or hostname.endswith(".local") or hostname.endswith(".internal"):
        raise ValueError("Internal or local hostnames are not permitted.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(hostname)
        if _is_disallowed_ip(hostname):
            raise ValueError("Private, loopback, or reserved IP addresses are not permitted.")
        return cleaned
    except ValueError as exc:
        if "not permitted" in str(exc):
            raise

    # Resolve hostname and verify all returned addresses are public
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve hostname '{hostname}': {exc}") from exc

    if not addr_infos:
        raise ValueError(f"No network addresses resolved for '{hostname}'.")

    for _, _, _, _, sockaddr in addr_infos:
        ip_str = sockaddr[0]
        if _is_disallowed_ip(ip_str):
            raise ValueError("Target URL resolves to a non-public IP address.")

    return cleaned


async def safe_fetch_html(url: str, timeout: float = 20.0) -> str:
    """
    Fetch a webpage safely with SSRF validation on the initial URL and every redirect hop.
    """
    current_url = validate_public_url(url)
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            validate_public_url(current_url)
            resp = await client.get(current_url, headers=headers)
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location")
                if not location:
                    break
                current_url = urljoin(current_url, location)
                continue

            resp.raise_for_status()
            if len(resp.content) > MAX_RESPONSE_BYTES:
                raise ValueError("Target webpage exceeds the 2MB size limit.")
            return resp.text

    raise ValueError("Too many redirects while fetching URL.")


def extract_leetcode_slug(url: str) -> Optional[str]:
    match = re.search(r"leetcode\.com/problems/([^/?#]+)", (url or "").strip(), re.IGNORECASE)
    return match.group(1) if match else None


async def fetch_leetcode_question_data(title_slug: str) -> Dict[str, Any]:
    """Fetch structured problem metadata from LeetCode's public GraphQL endpoint."""
    query = """query questionData($titleSlug: String!) {
        question(titleSlug: $titleSlug) {
            title content difficulty
            topicTags { name }
            codeSnippets { langSlug code }
            exampleTestcases sampleTestCase
        }
    }"""
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
        resp = await client.post(
            "https://leetcode.com/graphql",
            json={
                "operationName": "questionData",
                "variables": {"titleSlug": title_slug},
                "query": query,
            },
            headers=LEETCODE_HEADERS,
        )
        if resp.status_code != 200:
            return {}
        return resp.json().get("data", {}).get("question", {}) or {}


def leetcode_payload_to_question(
    qdata: Dict[str, Any],
    title_slug: str,
    tags: Optional[List[str]] = None,
    topic: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert raw LeetCode GraphQL response into a normalized Verify coding question dict."""
    text = qdata.get("content", "") or ""
    text = re.sub(r"<strong>(.*?)</strong>", r"**\1**", text, flags=re.DOTALL)
    text = re.sub(r"<b>(.*?)</b>", r"**\1**", text, flags=re.DOTALL)
    text = re.sub(r"<em>(.*?)</em>", r"*\1*", text, flags=re.DOTALL)
    text = re.sub(r"<i>(.*?)</i>", r"*\1*", text, flags=re.DOTALL)
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", text, flags=re.DOTALL)
    text = re.sub(r"<pre>(.*?)</pre>", r"```\n\1\n```", text, flags=re.DOTALL)
    text = re.sub(r"<ul>", "", text)
    text = re.sub(r"</ul>", "", text)
    text = re.sub(r"<li>(.*?)</li>", r"- \1\n", text, flags=re.DOTALL)
    text = re.sub(r"<p>(.*?)</p>", r"\1\n\n", text, flags=re.DOTALL)
    text = re.sub(r"<sup>(.*?)</sup>", r"^\1", text, flags=re.DOTALL)
    text = re.sub(r"<sub>(.*?)</sub>", r"_\1", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", "", text)
    text = (
        text.replace("&nbsp;", " ")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
    )
    content_text = text.strip()

    starter_code = ""
    for snippet in qdata.get("codeSnippets") or []:
        if snippet.get("langSlug") in ("python3", "python"):
            starter_code = snippet.get("code", "")
            break
    if not starter_code:
        snippets = qdata.get("codeSnippets") or []
        if snippets:
            starter_code = snippets[0].get("code", "")

    tc_matches = re.findall(
        r"\*\*Input:\*\*(.*?)\n\*\*Output:\*\*(.*?)(?=\n|$)",
        content_text,
        re.IGNORECASE,
    )
    test_cases: List[Dict[str, str]] = [
        {"input": inp.strip(), "expected_output": out.strip()}
        for inp, out in tc_matches
        if out.strip()
    ]

    if not test_cases:
        sample_blob = (qdata.get("exampleTestcases") or qdata.get("sampleTestCase") or "").strip()
        if sample_blob:
            test_cases.append({"input": sample_blob, "expected_output": ""})

    topic_names = [t.get("name") for t in (qdata.get("topicTags") or []) if t.get("name")]
    merged_tags: List[str] = []
    for t in list(tags or []) + topic_names:
        st = str(t).strip()
        if st and st not in merged_tags:
            merged_tags.append(st)

    return {
        "question_text": f"{qdata.get('title', title_slug)}\n\n{content_text[:3000]}",
        "question_type": "coding",
        "options": [],
        "correct_answer": None,
        "starter_code": starter_code,
        "test_cases": test_cases,
        "programming_language": "python",
        "marks": 10,
        "tags": merged_tags,
        "topic": topic,
        "difficulty": (qdata.get("difficulty") or "medium").lower(),
    }


def extract_plain_text_from_html(html: str, max_chars: int = 10000) -> str:
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        page_text = soup.get_text(separator="\n")
    except Exception:
        page_text = re.sub(r"<[^>]+>", "", html)
    return page_text[:max_chars]
