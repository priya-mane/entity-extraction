# entity-extraction

Extract key personalities (founders, executives, board members) from a company
website, using a **local open-source model via Ollama**. See `PLAN.md` for the
full design and rationale.

## Prerequisites

- [Ollama](https://ollama.com) running locally (`open -a Ollama`).
- A local model pulled, e.g.:
  ```
  ollama pull qwen2.5:7b
  ```
- [uv](https://docs.astral.sh/uv/) (project is pinned to Python 3.14).

## Run

```
uv run extract_people.py https://www.anthropic.com
```

Options:
- `--model <tag>` — Ollama model to use (default `qwen2.5:7b`).
- `--cap <n>` — max pages to crawl (default 25).
- `--json` — emit raw JSON instead of the readable list.

## How it works

```
root URL
  → discover   same-site pages (homepage links + sitemap.xml), people-likely only, capped
  → fetch      Guard 1: drop non-200 / non-HTML (e.g. hard 404s); strip boilerplate
  → extract    Guard 2: model flags non-company pages (soft-404s, poems, login walls);
               "only what is stated on the page — omit rather than guess"
  → resolve    dedupe by normalized name, merge roles + source URLs
  → print      one unified list with provenance
```

Modules live in `people_extractor/` (`crawl.py`, `extract.py`, `resolve.py`);
`extract_people.py` is the CLI.

## Note on cloud models

An Ollama model tag ending in `:cloud` (e.g. `deepseek-v4-flash:cloud`) runs on
Ollama's servers and requires `ollama signin` — page text leaves your machine.
Use a plain local tag (`qwen2.5:7b`, `llama3.1:8b`) to stay fully offline.
