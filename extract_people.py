"""CLI: crawl a company website and print its key personalities.

Usage:
    uv run extract_people.py https://www.anthropic.com
    uv run extract_people.py https://www.anthropic.com --json --cap 15 --model qwen2.5:7b
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

from people_extractor import crawl, extract, resolve


def default_out_path(root_url: str) -> Path:
    """output/<domain>.json — e.g. output/anthropic.com.json"""
    domain = urlparse(root_url).netloc.removeprefix("www.") or "site"
    return Path("output") / f"{domain}.json"


def run(root_url: str, model: str, cap: int) -> dict:
    candidates = crawl.discover(root_url, cap=cap)

    all_people: list[dict] = []
    stats = {"discovered": len(candidates), "fetched": 0, "rejected_http": 0,
             "rejected_content": 0, "extracted_from": 0}
    page_log: list[str] = []

    for c in candidates:
        status, text = crawl.fetch_clean(c.url)
        if text is None:  # Guard 1: non-200 / non-HTML
            stats["rejected_http"] += 1
            page_log.append(f"  [skip http {status}] {c.url}")
            continue
        stats["fetched"] += 1

        result = extract.extract_people(text, c.url, model=model)
        if not result["is_company_content"]:  # Guard 2: model rejected the page
            stats["rejected_content"] += 1
            page_log.append(f"  [skip not-company] {c.url}")
            continue

        n = len(result["people"])
        if n:
            stats["extracted_from"] += 1
        all_people.extend(result["people"])
        page_log.append(f"  [ok +{n}] {c.url}")

    return {"people": resolve.merge(all_people), "stats": stats, "log": page_log}


def print_human(root_url: str, out: dict) -> None:
    s = out["stats"]
    print(f"\nKey personalities for {root_url}\n" + "=" * 60)
    if not out["people"]:
        print("(none found)")
    for p in out["people"]:
        name = f"{p['honorific']} {p['name']}" if p.get("honorific") else p["name"]
        roles = ", ".join(p["roles"]) if p["roles"] else "role not stated"
        print(f"\n• {name} — {roles}")
        for url in p["source_urls"]:
            print(f"    source: {url}")
        for span in p["source_spans"][:1]:
            print(f'    "{span}"')

    print("\n" + "-" * 60)
    print(
        f"pages: {s['discovered']} discovered, {s['fetched']} fetched, "
        f"{s['extracted_from']} with people | "
        f"rejected: {s['rejected_http']} http, {s['rejected_content']} not-company"
    )
    print("\ncrawl log:")
    print("\n".join(out["log"]))


def main() -> None:
    ap = argparse.ArgumentParser(description="Extract key personalities from a company site.")
    ap.add_argument("url", help="Company website root URL, e.g. https://www.anthropic.com")
    ap.add_argument("--model", default=extract.DEFAULT_MODEL, help="Ollama model tag")
    ap.add_argument("--cap", type=int, default=25, help="Max pages to crawl")
    ap.add_argument("--json", action="store_true", help="Print raw JSON to stdout too")
    ap.add_argument("--out", help="Path to write JSON results (default output/<domain>.json)")
    ap.add_argument("--no-save", action="store_true", help="Don't write a results file")
    args = ap.parse_args()

    out = run(args.url, model=args.model, cap=args.cap)
    out["source_url"] = args.url

    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print_human(args.url, out)

    if not args.no_save:
        out_path = Path(args.out) if args.out else default_out_path(args.url)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"\nSaved results to {out_path}")


if __name__ == "__main__":
    sys.exit(main())
