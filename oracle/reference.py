"""Vetted critical-numbers reference: parse reference/critical-numbers.md and pin matching sections.

The file is split on "## " headings. Each section may carry a trigger comment:
    <!-- triggers: bleach|chlorine|drops|... -->
A question that matches a section's triggers gets that section pinned as its top passage(s), whether or not
the main index has been built. Alternatives written in capitals (CPR, ORS, KI) match case-sensitively.
The same sections are also indexed (tier 0, negative chunk ids) so hybrid search and the web UI can find them.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from . import config

REF_FILE = config.REFERENCE / "critical-numbers.md"
REF_SOURCE = "critical-numbers"
LABEL = "VERIFIED critical numbers"
_TRIG = re.compile(r"<!--\s*triggers:\s*(.*?)\s*-->", re.S)
_cache: dict = {}


class Section(NamedTuple):
    title: str
    anchor: str
    body: str
    triggers: list      # [compiled regex]
    title_words: set


def slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def _compile(expr: str):
    out = []
    for alt in expr.split("|"):
        alt = alt.strip()
        if not alt:
            continue
        core = alt.replace("\\b", "")
        flags = 0 if (core.isupper() and len(core) >= 2) else re.I
        # plain words match as word starts so "bleed" catches "bleeding" but "co" never matches inside "cook"
        pat = alt if "\\" in alt or not alt[0].isalnum() else r"\b" + alt
        try:
            out.append(re.compile(pat, flags))
        except re.error:
            out.append(re.compile(re.escape(alt), flags))
    return out


def load(path: Path | None = None) -> list[Section]:
    path = Path(path or REF_FILE)
    if not path.exists():
        return []
    key = (str(path), path.stat().st_mtime)
    if key in _cache:
        return _cache[key]
    parts = re.split(r"(?m)^## ", path.read_text(encoding="utf-8"))[1:]
    secs = []
    for p in parts:
        title, _, rest = p.partition("\n")
        title = title.strip()
        m = _TRIG.search(rest)
        trig = _compile(m.group(1)) if m else []
        body = _TRIG.sub("", rest).strip()
        words = {w for w in re.findall(r"[a-z]{4,}", title.lower())} - {"water", "with", "from", "that", "this"}
        secs.append(Section(title, slug(title), body, trig, words))
    _cache.clear()
    _cache[key] = secs
    return secs


def checked_date() -> str:
    """Date the figures were verified (first **YYYY-MM-DD** in the file header)."""
    try:
        m = re.search(r"\*\*(\d{4}-\d{2}-\d{2})\*\*", REF_FILE.read_text(encoding="utf-8")[:2000])
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def chunk_text(s: Section) -> str:
    return f"{s.title}\n{s.body}"


def pinned(q: str, limit: int = 2) -> list[dict]:
    """Sections whose triggers match the question, best first. Empty when nothing matches."""
    ql = q.lower()
    scored = []
    for order, s in enumerate(load()):
        hits = sum(1 for rx in s.triggers if rx.search(q))
        if not hits:
            continue
        boost = sum(1 for w in s.title_words if w in ql)
        scored.append((hits + 2 * boost, -order, s))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out = []
    for score, _, s in scored[:limit]:
        out.append({"id": None, "source": REF_SOURCE, "title": f"{LABEL}: {s.title}", "heading": s.title,
                    "path": s.anchor, "page": None, "text": chunk_text(s), "pinned": True, "score": score,
                    "url": REF_FILE.resolve().as_uri() + "#" + s.anchor})
    return out
