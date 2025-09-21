from __future__ import annotations
import argparse
import json
from typing import Dict, List, Optional
from dotenv import load_dotenv
from tqdm import tqdm
from .discover import discover_urls
from .extract import extract_from_url
from .models import Scholarship

def run(domain: str, state: Optional[str], category: Optional[str], level: Optional[str], output: str) -> None:
    constraints: Dict[str, Optional[str]] = {
        "state": state, "category": category, "level": level
    }

    urls, best_query, representative = discover_urls(domain, constraints)

    if not urls:
        # Contract: if nothing is found, return [] cleanly
        result = []
        with open(output, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        return

    all_items: List[Scholarship] = []
    for u in tqdm(urls, desc="Extracting", unit="url"):
        try:
            items = extract_from_url(u)
            all_items.extend(items)
        except Exception:
            continue

    # Post-process: de-dup by (name, provider) rough key
    seen = set()
    deduped: List[Scholarship] = []
    for s in all_items:
        key = (s.name.strip().lower(), s.provider.strip().lower())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(s)

    # Final strict JSON array
    result = [s.model_dump(mode="json") for s in deduped]
    with open(output, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    load_dotenv()
    ap = argparse.ArgumentParser(description="Scholarship Extraction Agent (Python LangChain, Gemini, Tavily)")
    ap.add_argument("--domain", required=True, help="e.g., Engineering, Medicine, Arts")
    ap.add_argument("--state", default=None, help="Optional: Karnataka, etc.")
    ap.add_argument("--category", default=None, help="Optional: Women/SC/ST/OBC/EWS/All")
    ap.add_argument("--level", default=None, help="Optional: UG/PG/PhD/Class 12")
    ap.add_argument("--output", default="scholarships.json", help="Path to save the output JSON file")
    args = ap.parse_args()
    run(args.domain, args.state, args.category, args.level, args.output)
