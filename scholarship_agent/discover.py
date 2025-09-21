from __future__ import annotations
from typing import Dict, List, Tuple
from datetime import datetime
from tavily import TavilyClient
from .config import SETTINGS
from .utils import dedupe_preserve_order, normalize_url, is_candidate_official, http_ok

def _build_queries(domain: str, constraints: Dict[str, str | None], year: int) -> List[str]:
    state = (constraints.get("state") or "").strip()
    cat   = (constraints.get("category") or "").strip()
    level = (constraints.get("level") or "").strip()
    base_filters = "scholarship India"
    if domain:
        base_filters = f"{domain} scholarship India"
    ext = " ".join(x for x in (state, cat, level) if x)
    ext = f" {ext}" if ext else ""
    return [
        f"site:scholarships.gov.in {base_filters} {year}{ext}",
        f"site:aicte-india.org {base_filters}{ext}",
        f"site:*.gov.in {base_filters}{ext}",
        f"site:*.ac.in {base_filters}{ext}",
        f"foundation {base_filters}{ext} site:org",
        f"CSR {base_filters}{ext} official"
    ]

def discover_urls(domain: str, constraints: Dict[str, str | None]) -> Tuple[List[str], str, str | None]:
    """
    Returns (urls, best_query, representative_url)
    Mirrors your FindURL node: multiple queries, filter, validate, order by priority.
    """
    tv = TavilyClient(api_key=SETTINGS.tavily_api_key)
    today = datetime.utcnow()
    year = today.year

    all_candidates: List[str] = []
    used_query = ""
    for q in _build_queries(domain, constraints, year):
        try:
            res = tv.search(q, max_results=12)  # limit per-query; we’ll run several queries
            used_query = q  # last successful query (we also keep final)
            for item in res.get("results", []):
                all_candidates.append(item.get("url",""))
        except Exception:
            # Keep going; we’ll still return what we have
            continue

    # Normalize & Dedupe
    all_candidates = dedupe_preserve_order(all_candidates)

    # Prefer official sources first, then others
    officials = [u for u in all_candidates if is_candidate_official(u)]
    non_off   = [u for u in all_candidates if u not in officials]
    ordered   = officials + non_off

    # Basic liveness check (HTTP 200/redirect ok)
    validated: List[str] = []
    representative = None
    for u in ordered:
        try:
            if http_ok(u, timeout=8.0):
                validated.append(u)
                if representative is None:
                    representative = u
        except Exception:
            continue

    # Cap 25–60 as per your spec; if fewer exist, return all valid
    if len(validated) > 60:
        validated = validated[:60]

    return (validated, used_query, representative)
