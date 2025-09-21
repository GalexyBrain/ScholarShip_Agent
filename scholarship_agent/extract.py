from __future__ import annotations

import json
import re
import time
import math
import logging
from dataclasses import dataclass
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from pdfminer.high_level import extract_text as pdf_extract_text
import dateparser

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_core.exceptions import OutputParserException
from pydantic import BaseModel, Field, ValidationError

from .models import Scholarship
from .config import SETTINGS
from .mcp_client import MCPClient
from .utils import normalize_url, dedupe_preserve_order
from rich.logging import RichHandler

# -----------------------------
# Logging (pretty + structured)
# -----------------------------
LOG = logging.getLogger("scholarship_agent")
logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    datefmt="[%X]",
    handlers=[RichHandler(rich_tracebacks=True, show_level=True, show_path=False)]
)

# -----------------------------
# Pydantic wrapper for LLM out
# -----------------------------
class ScholarshipsOut(BaseModel):
    items: List[Scholarship] = Field(default_factory=list)

# -----------------------------
# Heuristics & utilities
# -----------------------------
OFFICIAL_DOMAINS = (".gov.in", ".nic.in", ".ac.in", ".edu")
AGGREGATOR_HINTS = (
    "buddy4study", "vidyasaarathi", "scholars", "scholarship", "fastweb",
    "aftercollege", "shiksha", "careers360", "collegedunia"
)
SCHOLARSHIP_KEYWORDS = (
    "scholarship", "fellowship", "scheme", "stipend", "bursary", "studentship", "grant"
)

def is_pdf_url(u: str) -> bool:
    return u.lower().endswith(".pdf")

def looks_like_scholarship_url(u: str) -> bool:
    lu = u.lower()
    if any(k in lu for k in SCHOLARSHIP_KEYWORDS):
        return True
    # pages like /education/…/scheme/…
    return "/scheme" in lu or "/schemes" in lu

def score_official(u: str, page_title: str = "") -> float:
    """
    Higher = more likely an official detail page.
    """
    p = urlparse(u)
    host = p.netloc.lower()
    s = 0.0
    if host.endswith(OFFICIAL_DOMAINS):
        s += 4.5
    if any(h in host for h in AGGREGATOR_HINTS):
        s -= 2.0
    # presence of keywords in path/title
    if looks_like_scholarship_url(u):
        s += 1.25
    if any(k in (page_title or "").lower() for k in SCHOLARSHIP_KEYWORDS):
        s += 0.75
    # shorter path = likely root program page
    depth = (p.path or "/").count("/")
    s += max(0, 1.5 - 0.15 * depth)
    return s

def to_ddmmyyyy(text: str) -> str:
    """
    Normalize any recognizable date to DD-MM-YYYY. If not parseable, return 'Not stated'.
    """
    if not text:
        return "Not stated"
    # try direct parse
    dt = dateparser.parse(text, settings={"DATE_ORDER": "DMY"})
    if not dt:
        return "Not stated"
    return dt.strftime("%d-%m-%Y")

def extract_text_from_pdf_url(url: str, timeout: float = 20.0) -> str:
    with httpx.Client(timeout=timeout, headers={"User-Agent": "Mozilla/5.0"}) as client:
        r = client.get(url)
        r.raise_for_status()
        return pdf_extract_text(io_bytes := r.content)

def sanitize_requirements(req: Any) -> Optional[Dict[str, Any]]:
    if req is None:
        return None
    if not isinstance(req, dict):
        return None
    # ensure keys exist
    return {
        "documents": req.get("documents") if isinstance(req.get("documents"), list) else None,
        "gpa_or_marks": req.get("gpa_or_marks") if isinstance(req.get("gpa_or_marks"), str) else None,
        "income_limit": req.get("income_limit") if isinstance(req.get("income_limit"), str) else None,
        "application_portal": req.get("application_portal") if isinstance(req.get("application_portal"), str) else None,
    }

def canonicalize_item(d: Dict[str, Any]) -> Dict[str, Any]:
    # Ensure required shape and date format
    d = dict(d)
    d["application_deadline"] = to_ddmmyyyy(d.get("application_deadline", "") or "Not stated") \
        if d.get("application_deadline") not in (None, "Not stated") else "Not stated"
    d["requirements"] = sanitize_requirements(d.get("requirements"))
    return d

def unique_key(d: Dict[str, Any]) -> str:
    return "|".join([
        (d.get("name") or "").strip().lower(),
        (d.get("provider") or "").strip().lower(),
        (d.get("official_website") or "").strip().lower(),
    ])

# -----------------------------
# Fetching (MCP → httpx fallback)
# -----------------------------
@dataclass
class PageDoc:
    url: str
    title: str
    text: str
    html: str

@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1.2, min=1, max=6),
    retry=retry_if_exception_type((httpx.HTTPError,))
)
def http_get(url: str, timeout: float = 20.0) -> httpx.Response:
    return httpx.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})

def parse_html(url: str, html: str) -> PageDoc:
    soup = BeautifulSoup(html or "", "html.parser")
    title = (soup.title.string if soup.title else "") or ""
    # extract visible body text
    for tag in soup(["script", "style", "noscript"]):
        tag.extract()
    text = " ".join((soup.get_text(" ") or "").split())
    return PageDoc(url=url, title=title.strip(), text=text, html=html)

def mcp_fetch(mcp: MCPClient, url: str) -> Optional[PageDoc]:
    if not mcp.enabled():
        return None
    try:
        doc = mcp.fetch_content(url)
        html = doc.get("html") or ""
        text = doc.get("text") or doc.get("content") or ""
        title = doc.get("title") or ""
        if not (html or text):
            return None
        if not title and html:
            return parse_html(url, html)
        return PageDoc(url=url, title=title, text=text, html=html)
    except Exception:
        return None

def fetch_page(url: str, mcp: MCPClient) -> Optional[PageDoc]:
    LOG.info(f"[fetch] {url}")
    if is_pdf_url(url):
        try:
            pdf_text = extract_text_from_pdf_url(url)
            return PageDoc(url=url, title="PDF Document", text=pdf_text or "", html="")
        except Exception as e:
            LOG.warning(f"[fetch:pdf:error] {url} :: {e}")
            return None

    doc = mcp_fetch(mcp, url)
    if doc:
        return doc

    try:
        r = http_get(url)
        r.raise_for_status()
        return parse_html(url, r.text)
    except Exception as e:
        LOG.warning(f"[fetch:error] {url} :: {e}")
        return None

# -----------------------------
# Discovery (seed → sublinks)
# -----------------------------
def discover_links(seed_url: str, seed_doc: PageDoc, mcp: MCPClient, limit: int = 25) -> List[str]:
    links: List[str] = []

    # 1) try MCP tavily_crawl if present
    if mcp.enabled():
        try:
            crawl = mcp.tavily_crawl(seed_url, depth=1)
            for node in crawl.get("links", []) or []:
                if isinstance(node, str):
                    links.append(normalize_url(node))
                elif isinstance(node, dict) and node.get("url"):
                    links.append(normalize_url(node["url"]))
        except Exception as e:
            LOG.debug(f"[discover:mcp_crawl:error] {e}")

    # 2) fallback: parse anchor tags from seed html
    try:
        soup = BeautifulSoup(seed_doc.html or "", "html.parser")
        for a in soup.find_all("a", href=True):
            u = a.get("href")
            if not u:
                continue
            u = urljoin(seed_url, u)
            links.append(normalize_url(u))
    except Exception as e:
        LOG.debug(f"[discover:anchors:error] {e}")

    links = dedupe_preserve_order([l for l in links if l])
    # prefilter: keep likely scholarship pages or official domains
    def prefilter(u: str) -> bool:
        host = urlparse(u).netloc.lower()
        return looks_like_scholarship_url(u) or host.endswith(OFFICIAL_DOMAINS)

    links = [l for l in links if prefilter(l)]
    # score and pick best
    scored = []
    for l in links:
        scored.append((score_official(l), l))
    scored.sort(reverse=True, key=lambda x: x[0])

    picked = [l for _, l in scored[:limit]]
    LOG.info(f"[discover] picked {len(picked)} of {len(links)} candidates")
    return picked

# -----------------------------
# LLM chain (hardened)
# -----------------------------
SYSTEM_INSTRUCTIONS = """You are a Scholarship Extraction Agent.

Goal: From the provided page content and a few sub-URLs, return ALL scholarships (India-eligible) you can confirm from OFFICIAL or FIRST-PARTY sources.

Rules:
- Output is a STRICT JSON array of scholarship objects (NO extra keys, NO commentary).
- Use the following keys exactly:
  name, provider, amount, description, eligibility, category, level, application_deadline, official_website, requirements
- requirements is either null OR an object with keys: documents (list or null), gpa_or_marks (str or null), income_limit (str or null), application_portal (str or null).
- Prefer OFFICIAL pages: *.gov.in, *.nic.in, *.ac.in, *.edu, or first-party foundations/companies (.org/.com matching issuer).
- Aggregators (e.g., Buddy4Study, Vidyasaarathi) may be used as application_portal but should not be set as official_website unless the issuer explicitly delegates it as the official detail page.
- Dates must be DD-MM-YYYY if available; otherwise "Not stated".
- If information is missing on the official page, use "Not stated" (or null inside requirements).
- Only include scholarships that are India-eligible or explicitly open to Indian students.
"""

def build_extractor_chain() -> Runnable:
    llm = ChatGoogleGenerativeAI(
        model=SETTINGS.gemini_model,
        temperature=0,
    )
    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_INSTRUCTIONS),
        ("human",
         "SEED URL: {url}\n"
         "SEED TITLE: {title}\n"
         "SEED CONTENT (truncated):\n{content}\n\n"
         "CANDIDATE SUB-URL TITLES & SNIPPETS:\n{cand_snippets}\n\n"
         "Return ONLY the JSON array of scholarship objects, no commentary.")
    ])
    return prompt | llm

def llm_extract(
    url: str,
    seed_doc: PageDoc,
    candidate_docs: List[PageDoc]
) -> List[Dict[str, Any]]:
    # Build snippets for subdocs to give the model multiple confirmatory sources
    snippets = []
    for d in candidate_docs[:10]:
        snip = (d.text[:1200] + "...") if len(d.text) > 1200 else d.text
        snippets.append(f"- URL: {d.url}\n  TITLE: {d.title}\n  SNIPPET: {snip}\n")

    chain = build_extractor_chain()
    msg = {
        "url": url,
        "title": seed_doc.title,
        "content": seed_doc.text[:20000],
        "cand_snippets": "\n".join(snippets)
    }

    t0 = time.time()
    LOG.info("[llm] invoking structured extraction")
    raw = chain.invoke(msg)  # may return a string
    LOG.info(f"[llm] done in {time.time()-t0:.2f}s")

    # Gemini sometimes returns JSON-string content. Try direct parse then fallback repair.
    text = raw if isinstance(raw, str) else getattr(raw, "content", str(raw))
    parsed: List[Dict[str, Any]] = []
    try:
        # model instructed to return an array
        parsed = json.loads(text)
    except Exception:
        # attempt to extract the first JSON array substring
        m = re.search(r"\[\s*{.*}\s*\]", text, flags=re.S)
        if m:
            parsed = json.loads(m.group(0))
        else:
            LOG.error("[llm] could not find JSON array in response")
            parsed = []

    # Canonicalize + validate shape
    cleaned = []
    seen = set()
    for item in parsed:
        item = canonicalize_item(item)
        key = unique_key(item)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item)
    return cleaned

# -----------------------------
# Public API
# -----------------------------
def extract_from_url(url: str) -> List[Scholarship]:
    LOG.info(f"[run] start {url}")
    mcp = MCPClient()

    seed_doc = fetch_page(url, mcp)
    if not seed_doc:
        LOG.error("[run] failed to fetch seed")
        return []

    # discover candidates
    candidates = discover_links(url, seed_doc, mcp, limit=20)

    # fetch up to 12 best candidates with scoring
    scored = [(score_official(u), u) for u in candidates]
    scored.sort(reverse=True, key=lambda x: x[0])
    pick_urls = [u for _, u in scored[:12]]

    cand_docs: List[PageDoc] = []
    for u in pick_urls:
        d = fetch_page(u, mcp)
        if d:
            cand_docs.append(d)

    # LLM extraction (from seed + candidates)
    items = llm_extract(url, seed_doc, cand_docs)

    # Enforce pydantic model (will raise if invalid → we log and drop bad items)
    valid_items: List[Scholarship] = []
    for i, d in enumerate(items):
        try:
            valid_items.append(Scholarship(**d))
        except ValidationError as ve:
            LOG.warning(f"[validate:item:{i}] dropping invalid item :: {ve}")

    LOG.info(f"[run] extracted {len(valid_items)} scholarships")
    return valid_items
