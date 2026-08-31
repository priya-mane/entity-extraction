"""Normalize names and merge the same person across pages.

This is v1 dedup only: name-normalized exact match. Full fuzzy entity resolution
("J. Smith" == "John Smith") is out of scope.
"""

from __future__ import annotations

import re

_HONORIFICS = {"dr", "mr", "mrs", "ms", "prof", "sir", "mx"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md"}
# Junk the model sometimes emits instead of a real person.
_NON_NAMES = {"null", "none", "n/a", "unknown", "the team", "team"}


def normalize_key(name: str) -> str:
    """Lowercase, strip honorifics/suffixes and punctuation, collapse whitespace.

    Returns "" for non-person junk (e.g. literal "null"), which merge() drops.
    """
    if name.strip().lower() in _NON_NAMES:
        return ""
    tokens = re.sub(r"[^\w\s]", " ", name.lower()).split()
    tokens = [t for t in tokens if t not in _HONORIFICS and t not in _SUFFIXES]
    key = " ".join(tokens)
    # A real personal name has at least two word-tokens; drop single-word noise.
    return key if len(key.split()) >= 2 else ""


def merge(people: list[dict]) -> list[dict]:
    """Group people by normalized name; union roles and source URLs.

    Each input dict: {name, role, honorific, source_span, source_url}.
    Output dict: {name, roles: [...], honorific, source_urls: [...], source_spans: [...]}.
    """
    merged: dict[str, dict] = {}
    for p in people:
        key = normalize_key(p["name"])
        if not key:
            continue
        entry = merged.setdefault(
            key,
            {
                "name": p["name"],
                "roles": [],
                "honorific": p.get("honorific"),
                "source_urls": [],
                "source_spans": [],
            },
        )
        # Prefer a longer display name (usually the more complete one).
        if len(p["name"]) > len(entry["name"]):
            entry["name"] = p["name"]
        entry["honorific"] = entry["honorific"] or p.get("honorific")
        for field, key_in in (("roles", "role"), ("source_urls", "source_url"),
                              ("source_spans", "source_span")):
            val = p.get(key_in)
            if val and val not in entry[field]:
                entry[field].append(val)

    return sorted(merged.values(), key=lambda e: e["name"].lower())
