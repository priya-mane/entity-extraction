# Plan: Extract Key Personalities from a Company Website (local OSS model)

## Context

We're starting an entity-extraction project focused on **US-based private companies**. The first deliverable is the smallest useful slice: **given a company's website root URL, crawl the site and produce one de-duplicated list of the company's key personalities** (founders, executives, board members) — each with a role and the exact source text it came from.

The value (and the hard part) isn't raw LLM extraction — it's *not trusting the input*: dead links, soft-404s (e.g. Anthropic's 404 haiku), JS-shell pages, and hallucinated fields. The design centers on guards + provenance so the output is trustworthy, not just plausible.

Scope locked with the user:
- Input: one **root URL** (e.g. `anthropic.com`).
- Discover the whole site (same-domain), **cap ~25 pages**.
- **Hybrid** filter: discover broadly, but only spend model calls on pages that look like they contain people.
- Extract **people only** — `{name, role, source_span}` — with a strict "null/omit unless stated on the page" rule.
- **Dedupe** by normalized name across pages, merging roles.
- Print a unified list. No database, no confidence scoring, no entity resolution beyond name-normalization (out of scope for v1).

**Model choice:** run a **local open-source model via Ollama** — no cloud API, no API key, private/offline. Default model `qwen2.5:7b` (strong instruction-following + JSON structured output at ~5GB). **Not** using the Anthropic/Claude API.

## Environment

- **Python 3.14.1** via `uv` (downloadable for Apple Silicon; project pinned with `uv`). `uv`, `pyenv`, `brew` all present.
- **Ollama** installed (`/usr/local/bin/ollama`, v0.33.2; `/Applications/Ollama.app`). Server started with `open -a Ollama` (listens on `http://localhost:11434`).
- Model: `qwen2.5:7b` pulled via `ollama pull qwen2.5:7b`.

## Dependencies (managed by `uv`, Python 3.14)

- `ollama` — official Python client for the local server; supports `format=<JSON schema>` for structured output.
- `requests` — HTTP fetch with status codes (Guard 1).
- `beautifulsoup4` — HTML parsing: link discovery, boilerplate stripping, readable-text extraction.
- `pydantic` — schema for structured extraction (`.model_json_schema()` fed to Ollama; validate the reply).

Project init: `uv init`, `uv python pin 3.14`, `uv add ollama requests beautifulsoup4 pydantic`.

## Structure

```
entity-extraction/
├── pyproject.toml           # uv-managed, pinned to Python 3.14
├── README.md                # how to start Ollama + pull model + run
├── extract_people.py        # CLI entrypoint: URL -> printed list
└── people_extractor/
    ├── __init__.py
    ├── crawl.py             # discover + fetch + guards + hybrid filter
    ├── extract.py           # per-page extraction via local Ollama model
    └── resolve.py           # normalize + dedupe + merge
```

## The pipeline

```
root URL
  → crawl.discover()   same-domain BFS (+ sitemap.xml if present), cap 25 URLs
  → crawl.rank()       hybrid filter: keep pages whose URL/anchor text signals people
  → crawl.fetch()      Guard 1: HTTP status == 200 (drops hard 404s like /leadership)
                       clean HTML → readable text (strip nav/script/style/footer)
  → extract.people()   per page: Ollama call, Guard 2 (is_company_content), "null unless stated"
  → resolve.merge()    normalize names, dedupe, merge roles + source URLs
  → print unified list
```

### `crawl.py`
- `discover(root_url, cap=25)`: normalize root to scheme+netloc. Try `/sitemap.xml` first; else BFS following `<a href>` links restricted to the same registrable domain. Strip fragments and tracking query params to avoid dupes. Stop at `cap` unique URLs.
- **Hybrid ranking**: score URLs by people-signal keywords in the path or anchor text — `about, team, leadership, board, company, people, our-team, management, founders, who-we-are`. Only pages above threshold go to the model (key personalities always live on these pages; keeps local inference time down).
- `fetch(url)`: `requests.get` with a real User-Agent + timeout. **Guard 1**: return `None` if status != 200. Parse with BeautifulSoup, drop `<script>/<style>/<nav>/<footer>/<header>`, return cleaned visible text (cap length to keep the prompt bounded — matters more with a small local model).

### `extract.py`
- Pydantic models:
  - `Person{ name: str, role: str | None, honorific: str | None, source_span: str }`
  - `PageExtraction{ is_company_content: bool, people: list[Person] }`
- `extract_people(page_text, url)`: call the local model —
  `ollama.chat(model="qwen2.5:7b", messages=[...], format=PageExtraction.model_json_schema(), options={"temperature": 0})` — then validate the reply with `PageExtraction.model_validate_json(...)`.
  - Prompt enforces the guardrails proven out in conversation:
    - **Guard 2**: `is_company_content=false` for error pages / poems / nav-only / login walls → caller discards.
    - **"Only report what is stated on THIS page. Do not infer or use prior knowledge. Omit a field (null) rather than guessing."** (the HQ/founding-date + "© 2026 is not a founding date" traps).
    - Split honorifics (`Dr. Ben Bernanke` → name `Ben Bernanke`, honorific `Dr.`).
    - Group-level roles apply to each listed person (Board vs LTBT Trustee).
    - `source_span` = the exact sentence the person came from (no span → no claim).
  - `temperature=0` for determinism; attach `url` as provenance to each returned person.
  - Note: small local models are weaker at instruction-following than a frontier model — keep the prompt tight, give one worked example, and rely on the JSON schema to constrain output.

### `resolve.py`
- `normalize(name)`: strip honorific/suffixes, collapse whitespace, casefold for the match key.
- `merge(all_people)`: group by normalized key; keep best display name; union roles; collect source URLs. Return a sorted unified list.

### `extract_people.py` (CLI)
- `uv run extract_people.py <root_url>`.
- Runs the pipeline; prints a readable list — each person: name, role(s), source URL(s) — plus a one-line summary (pages crawled, pages sent to model, pages rejected by guards). Optional `--json` flag; optional `--model` flag to swap the Ollama model.

## Verification (end-to-end)

Requires the Ollama server running and `qwen2.5:7b` pulled. Use the three fixtures we validated by hand against `anthropic.com`:
1. **Happy path** — run on `https://www.anthropic.com`. Expect the `/company` page to yield board members (Dario Amodei, Daniela Amodei, Reed Hastings, …) and LTBT trustees (Ben Bernanke with honorific `Dr.` split off), de-duplicated across pages, each with a source URL.
2. **Guard 1 (hard 404)** — confirm `/company/leadership` returns HTTP 404 and is dropped before any model call (visible in the run summary as a rejected page).
3. **No-hallucination check** — confirm HQ / founding date are **not** invented for Anthropic (page never states them), and "© 2026" is not recorded as a founding date. Feed a known error/nonsense page and confirm `is_company_content=false` → zero people.

Manual acceptance: eyeball the printed list for one real company; every person must have a role source or a `source_span`, and no obviously invented names. Since it's a small local model, expect to iterate once or twice on the extraction prompt to hit these bars.

## Out of scope (v1)
Multi-source conflict resolution, confidence scoring, fuzzy entity resolution, storage/DB, funding/products/firmographics, SEC Form D seeding (future backbone).
