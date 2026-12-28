"""Heading-aware chunker: ~500-800 tokens per chunk, 10-15% overlap, never across documents.

Input blocks come in document order as (heading, text, page). Consecutive blocks with the same heading form
a section; small sections merge forward. Each chunk keeps its heading and the page of its first paragraph.
"""
from __future__ import annotations

import re

from . import config

SENT = re.compile(r"(?<=[.!?])\s+")


def toks(s: str) -> int:
    return max(1, len(s) // 4)


def _split_long(text: str, max_t: int) -> list[str]:
    if toks(text) <= max_t:
        return [text]
    out, cur = [], ""
    for s in SENT.split(text):
        if toks(s) > max_t:  # no sentence breaks: hard split on words
            if cur:
                out.append(cur)
                cur = ""
            words = s.split()
            step = max(50, max_t * 4 // 6)  # ~6 chars per word incl. space
            out.extend(" ".join(words[k:k + step]) for k in range(0, len(words), step))
            continue
        if cur and toks(cur) + toks(s) > max_t:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


def sections(blocks):
    """Group blocks into [heading, [(text, page)]] and merge tiny sections forward."""
    secs = []
    for heading, text, page in blocks:
        if secs and secs[-1][0] == heading:
            secs[-1][1].append((text, page))
        else:
            secs.append([heading, [(text, page)]])
    merged = []
    for s in secs:
        if merged and sum(toks(t) for t, _ in merged[-1][1]) < config.MIN_SECTION_TOKENS:
            merged[-1][1].extend(s[1])  # keep the first heading as the citation anchor
            continue
        merged.append(s)
    return merged


def chunk_blocks(blocks, target=None, max_t=None, overlap=None):
    """Return [(heading, page, text)]."""
    target = target or config.CHUNK_TARGET_TOKENS
    max_t = max_t or config.CHUNK_MAX_TOKENS
    overlap = config.CHUNK_OVERLAP if overlap is None else overlap
    out = []
    for heading, paras in sections(blocks):
        pieces = [(piece, page) for text, page in paras for piece in _split_long(text, target)]
        cur, carry = [], ""
        for p, page in pieces:
            if cur and toks(" ".join(t for t, _ in cur)) + toks(p) > target:
                body = " ".join(t for t, _ in cur)
                out.append((heading, cur[0][1], f"{carry} {body}".strip()))
                words = body.split()
                carry = " ".join(words[-max(1, int(len(words) * overlap)):])
                cur = []
            cur.append((p, page))
        if cur:
            body = " ".join(t for t, _ in cur)
            out.append((heading, cur[0][1], f"{carry} {body}".strip()))
    return out
