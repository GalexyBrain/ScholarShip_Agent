from __future__ import annotations
import re
import time
import httpx
from typing import Iterable, List, Tuple
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

TRACK_PARAMS = {"utm_source","utm_medium","utm_campaign","utm_term","utm_content","fbclid","gclid","ref"}

def normalize_url(u: str) -> str:
    u = u.strip()
    if not u:
        return u
    parts = list(urlsplit(u))
    # Drop fragments
    parts[4] = ""  # fragment
    # Drop tracking params
    if parts[3]:
        q = [(k,v) for (k,v) in parse_qsl(parts[3], keep_blank_values=True) if k not in TRACK_PARAMS]
        parts[3] = urlencode(q)
    # Force https if scheme missing but netloc present
    if not parts[0] and parts[1]:
        parts[0] = "https"
    return urlunsplit(tuple(parts))

def dedupe_preserve_order(urls: Iterable[str]) -> List[str]:
    seen = set()
    out = []
    for u in urls:
        n = normalize_url(u)
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out

def is_candidate_official(u: str) -> bool:
    # Government/University/Foundation preference
    host = urlsplit(u).netloc.lower()
    return any(s in host for s in (".gov.in", ".nic.in", ".ac.in", "aicte-india.org", "ugc.ac.in", "scholarships.gov.in", "tatatrusts.org", "reliancefoundation.org"))

@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=6),
    retry=retry_if_exception_type((httpx.HTTPError,)))
def http_ok(u: str, timeout: float = 10.0) -> bool:
    # HEAD first; fall back to GET if disallowed
    with httpx.Client(follow_redirects=True, timeout=timeout) as client:
        try:
            r = client.head(u)
            if r.status_code == 405:
                r = client.get(u)
        except httpx.HTTPError:
            raise
    return 200 <= r.status_code < 400
