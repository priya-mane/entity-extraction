"""Per-page people extraction using a local/Ollama model with a strict schema.

Guard 2 lives here: `is_company_content` lets the model reject soft-404s, poems,
login walls, and nav-only pages that returned HTTP 200. The schema + prompt also
enforce "only what is stated on THIS page — omit rather than guess".
"""

from __future__ import annotations

import ollama
from pydantic import BaseModel, ValidationError

DEFAULT_MODEL = "qwen2.5:7b"  # fully local; override with --model


class Person(BaseModel):
    name: str  # person's name WITHOUT any honorific/title prefix
    role: str | None = None  # role/affiliation exactly as stated, else null
    honorific: str | None = None  # e.g. "Dr.", split off the name, else null
    source_span: str | None = None  # the exact sentence they were mentioned in


class PageExtraction(BaseModel):
    is_company_content: bool  # False for error pages, poems, login walls, nav-only
    people: list[Person] = []


SYSTEM_PROMPT = """\
You extract key personalities (founders, executives, C-suite, board members, \
advisors) from the text of a single company web page.

Hard rules:
1. Use ONLY facts stated in the page text you are given. Do NOT use outside \
knowledge and do NOT infer or guess. If a field is not stated, set it to null.
2. If the page is not real company content — it is an error/404 page, a poem, a \
login wall, or only navigation — set is_company_content to false and return an \
empty people list.
3. A person's name must NOT include a title. Split honorifics like "Dr.", "Mr.", \
"Ms." into the honorific field (name: "Ben Bernanke", honorific: "Dr.").
4. When people are listed under a group heading (e.g. "Board of Directors", \
"Leadership Team"), use that heading as each person's role.
5. source_span must be the exact sentence (copied verbatim) where the person \
appears. If you cannot point to a sentence, do not include the person.
6. Do NOT invent roles, dates, or affiliations. A copyright year is not a \
founding date. No source sentence means no claim."""

USER_TEMPLATE = """\
Company page URL: {url}

--- PAGE TEXT START ---
{text}
--- PAGE TEXT END ---

Extract the key personalities as structured JSON."""


def extract_people(page_text: str, url: str, model: str = DEFAULT_MODEL) -> dict:
    """Return {"is_company_content": bool, "people": [Person-as-dict with url]}.

    Model/transport errors (auth, connection) propagate so a systemic failure is
    loud. A per-page bad-JSON reply is treated as "not company content" and skipped.
    """
    resp = ollama.chat(  # ollama.ResponseError (e.g. 401/404) propagates on purpose
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": USER_TEMPLATE.format(url=url, text=page_text)},
        ],
        format=PageExtraction.model_json_schema(),
        options={"temperature": 0},
    )
    try:
        parsed = PageExtraction.model_validate_json(resp.message.content)
    except ValidationError:
        return {"is_company_content": False, "people": [], "error": "invalid model JSON"}

    people = []
    if parsed.is_company_content:
        for p in parsed.people:
            d = p.model_dump()
            d["source_url"] = url
            people.append(d)
    return {"is_company_content": parsed.is_company_content, "people": people}
