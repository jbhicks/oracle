"""Ask the library: hybrid retrieval (BM25 + vectors, fused with RRF) -> Lemonade chat model -> cited answer.

python -m oracle.query "how do I purify water without a filter?" [-k 5] [--json] [--no-llm]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from . import config, reference
from .store import Store, fts_keyword, release_pool_memory

SYSTEM = (
    "You are Oracle, an offline emergency reference assistant. Answer ONLY from the numbered sources provided. "
    "Cite every claim with its source number in square brackets, like [1] or [2][3]. Use a source only if it is about "
    "the same situation as the question; never carry a dose, ratio or procedure over from a different context. "
    "Sources titled 'VERIFIED critical numbers' are vetted, current figures from CDC, EPA, WHO, AHA and the Red Cross. "
    "When a VERIFIED source is about the SAME question or situation, use it for those numbers and procedures, and do "
    "not mix in conflicting figures from other sources. Copy numbers and units exactly (for example drops per LITER "
    "versus per GALLON, 6% versus 8.25%). If two VERIFIED figures differ, state both and say which applies. "
    "If a VERIFIED source is about a different topic than the question, ignore it and answer from the other sources. "
    "If no VERIFIED source applies, answer from any remaining sources that are about the question; do not refuse just "
    "because they are not marked VERIFIED. "
    "Non-VERIFIED source labels may end with a provenance class after an em dash: official (government, military or "
    "intergovernmental publications), curated (maintained NGO or educational references), heritage (pre-1927 practical "
    "books - sound methods, dated materials), encyclopedic (wiki projects) or community (Q&A sites and forums). When "
    "non-VERIFIED sources disagree, prefer official, then curated, then heritage or encyclopedic, then community, and "
    "say which kind of source a key claim rests on. An unlabeled source has mixed or unknown provenance - weigh it "
    "with care. "
    "Be concise and practical; use short steps when giving procedures. If some sources are on the same topic, answer "
    "from what they contain even if they are incomplete, and say what is missing. If no single source covers the whole "
    "question, do not refuse: combine the parts that do — the chemistry, the mechanics, a procedure, the hazards — "
    "cite each part to its own source, and state plainly which part the library does not cover step-by-step. For "
    "technical and how-to questions, an answer derived from the underlying material in the sources is exactly what "
    "this library is for. A source counts as relevant when it "
    "has any usable material for the question, even in different words (for example 'field-expedient fishhooks from "
    "pins and wire' answers 'how do I make a fishing hook from common items'); a general description of an item does "
    "not answer how to make or use it, so prefer the how-to passages. Ignore sources that are plainly unrelated "
    "(wrong subject or only name-dropping a word) and never mention them. Only if NONE of the sources has anything "
    "usable, reply exactly: \"The library doesn't cover this.\" and then, in one sentence, what kind of source would. "
    "For medical or dosage questions, end with exactly this line: Confirm with a qualified person when possible."
)
NOT_COVERED = "The library doesn't cover this."
MAX_OUT_TOKENS = 2048   # Qwen3.6 thinking can swallow a small budget; 2048 leaves room even if thinking slips through
MIN_OUT_TOKENS = 768


# "how do I make X from common items" is a how-to/improvisation question; the library words it as "improvised",
# "field-expedient", "homemade" or "makeshift", which the plain question never contains.
_DIY_RE = re.compile(
    r"\b(fashion\w*|improvis\w*|makeshift|home-?made|diy|rig\s+up|jury-?rig\w*|"
    r"(make|build|construct|craft|create|assemble|fabricate|put\s+together)\b.{0,40}\b(from|out\s+of|using|with)\b|"
    r"(from|out\s+of|using)\s+(common|household|everyday|scrap|spare|found|basic|simple|natural)\s+\w+|"
    # "how can you make bleach", "best way to produce chlorine": a making verb with no from-clause is still
    # a how-to-make question; the parts may live in several sources that each cover a piece
    r"\b(how|can|could|want|need|way|ways|possible|method|try(?:ing)?)\b.{0,40}\b"
    r"(make|produce|manufacture|create|generate|synthesi[sz]e|build|construct|assemble|fabricate)\w*\b)",
    re.I)
_LOWINFO = {"common", "items", "item", "stuff", "things", "everyday", "household", "random", "objects", "materials",
            "fashion", "fashioning", "easy", "easily", "simple", "basic", "using", "make", "making", "build", "building",
            "create", "craft", "construct", "improvised", "improvise", "homemade", "makeshift", "diy", "from", "out",
            "you", "your",
            "produce", "produces", "producing", "manufacture", "manufacturing", "manufactured",
            "generate", "generating", "generated", "synthesize", "synthesise", "synthesized", "synthesised"}
DIY_TERMS = "improvised homemade makeshift survival"

# An in-progress emergency: an acute event term AND an immediacy marker together — so
# "what's the difference between heat stroke and heat exhaustion" stays a normal question.
_ACUTE_RE = re.compile(
    r"choking|chokes?\b|can'?t breathe|cannot breathe|not breathing|no pulse|heart attack|"
    r"cardiac arrest|unconscious|unresponsive|collapsed|seizure|convulsion|stroke\b|drowning|"
    r"bleeding|spurting|gushing|poisoned|overdose|anaphyla\w*|turning blue|blue lips|swallowed|"
    r"badly burned|in shock|cobra|viper|snake ?bite", re.I)
_NOW_RE = re.compile(
    r"right now|won'?t stop|wouldn'?t stop|hurry|help me|spurting|gushing|"
    r"my (child|son|daughter|baby|infant|kid|husband|wife|mom|mother|dad|father|grand\w*|"
    r"friend|uncle|aunt|neighbor|dog|cat)\b|"
    r"\b(is|are|was|getting|going|turning)\s+(choking|bleeding|not breathing|unconscious|"
    r"convulsing|drowning|blue|pale|limp|cold|stiff)|"
    r"\bjust (collapsed|went|stopped|passed|started|swallowed)", re.I)


def panic_intent(q: str) -> bool:
    t = q or ""
    return bool(_ACUTE_RE.search(t)) and bool(_NOW_RE.search(t))


def _terms(q: str):
    return [t for t in "".join(c if c.isalnum() else " " for c in q.lower()).split() if len(t) > 2]


def diy_intent(q: str) -> bool:
    return bool(_DIY_RE.search(q or ""))


def _core_query(q: str) -> str:
    """The question's subject words, minus filler like 'common items' that only pull in noise."""
    words = [t for t in _terms(q) if t not in Store.FTS_STOP]
    core = [t for t in words if t not in _LOWINFO]
    return " ".join(core) if core else " ".join(words)


def rrf_scores(lists, k=60, weights=None):
    score = {}
    for i, lst in enumerate(lists):
        w = (weights[i] if weights else 1.0) or 1.0
        for rank, cid in enumerate(lst):
            score[cid] = score.get(cid, 0.0) + w / (k + rank + 1)
    return score


# BM25 on common colloquial words ("make fishing gear out of household items") has no term to anchor
# on: its OR-match pulls in every page that uses those everyday words, and the fused noise outvotes
# an excellent vector hit. Trust the keyword lists in proportion to how rare the question's terms are.
ANCHOR_DF = 0.0015   # <=0.15% of chunks contain the rarest term: a real anchor, full BM25 trust
GENERIC_DF = 0.0035  # >0.35%: colloquial question; keyword votes are mostly noise


def _stem_dfs(st: Store, terms):
    """Document frequency per query term, via the index's own porter stems (a stem is nearly
    always a prefix of the word). Empty result = caller keeps full BM25 trust."""
    out = []
    for t in terms:
        if len(t) < 4:
            continue          # too short to have a meaningful stem; rarity comes from longer terms
        prefixes = sorted({t[:n] for n in range(4, len(t) + 1)}, key=len, reverse=True)
        try:
            rows = st.db.execute(
                f"SELECT term, doc FROM chunks_fts_v WHERE term IN ({','.join('?' * len(prefixes))})",
                prefixes).fetchall()
        except Exception:
            return []
        if rows:
            # the porter stem of the term is the prefix with by far the highest df
            # ('lighting' -> 'light': the stem collects every inflection)
            out.append(max(rows, key=lambda r: r[1])[1])
    return out


def _keyword_weight(st: Store, terms) -> float:
    """1.0 = trust BM25 fully (rare anchor term), 0.4 = weak anchor, 0.08 = colloquial question."""
    if not terms:
        return 1.0
    try:
        dfs = _stem_dfs(st, terms[:10])
        if not dfs:
            return 1.0
        total = max(1, st.db.execute("SELECT COALESCE(SUM(n_chunks),0) FROM sources").fetchone()[0])
        rare = min(dfs) / total
    except Exception:
        return 1.0
    if rare <= ANCHOR_DF:
        return 1.0
    if rare <= GENERIC_DF:
        return 0.4
    return 0.08


def rrf(lists, k=60):
    score = rrf_scores(lists, k)
    return sorted(score, key=score.get, reverse=True)


def citation_url(st: Store, c: dict) -> str:
    info = st.source_info(c["source"]) or {}
    f = Path(info.get("file", ""))
    if info.get("kind") == "zim":
        url = f"{config.KIWIX_URL}/content/{urllib.parse.quote(f.stem)}/{urllib.parse.quote(c['path'])}"
        return url + (f"#page={c['page']}" if c.get("page") else "")
    url = f.as_uri() if f.is_absolute() else str(f)
    if info.get("kind") == "md":
        return url + "#" + c["path"]
    return url + (f"#page={c['page']}" if c.get("page") else "")


def _expand_neighbors(chunks, st: Store, top=3):
    """Attach the next chunk of the same document (c['more']) to the best library hits.

    A passage often stops mid-procedure; the following chunk usually holds the rest of the steps. The
    shown snippet and score stay those of the hit itself, only the model's prompt gets the extra text."""
    want = {}
    for c in chunks[:top]:
        if c.get("pinned") or c.get("source") == reference.REF_SOURCE or not isinstance(c.get("id"), int):
            continue
        want[c["id"] + 1] = c
    if not want:
        return
    try:
        nxt = st.get(list(want))
    except Exception:
        return
    for nid, c in want.items():
        n = nxt.get(nid)
        if n and n["source"] == c["source"] and n["path"] == c["path"] and (n.get("text") or "").strip():
            c["more"] = n["text"]


def retrieve(q: str, k=5, st: Store | None = None, emb=None):
    st = st or Store(readonly=True)
    panic = panic_intent(q)
    if panic:
        k = 5   # in-progress emergency: fast, focused — the pinned sections carry the procedure
    elif diy_intent(q):
        k = max(k, 9)  # how-to/composite questions: more parts to combine, and depth absorbs
        # the provenance near-tie reshuffles (an adjacent official can slip past the
        # content-bearing passage without pushing it out of the prompt)
    pins = reference.pinned(q, limit=2)
    chunks, diag = _retrieve_library(q, max(3, k - len(pins)), st, emb)
    pinned_heads = {p["heading"] for p in pins}
    rest = [c for c in chunks if not (c["source"] == reference.REF_SOURCE and c["heading"] in pinned_heads)]
    # any other vetted-reference hit outranks ordinary library passages
    rest.sort(key=lambda c: 0 if c["source"] == reference.REF_SOURCE else 1)
    out = (pins + rest)[:max(k, len(pins))]
    _expand_neighbors(out, st)
    provs = {}
    for c in out:
        sid = c["source"]
        if sid not in provs:
            provs[sid] = (st.source_info(sid) or {}).get("prov")
        c["prov"] = provs[sid]
    diag["pinned"] = [p["heading"] for p in pins]
    diag["panic"] = panic
    release_pool_memory()  # hand lancedb's ~4 GB temp buffers back before the model call
    return out, diag


# provenance multipliers for fused ranking: tie-breaking scale only (relevance dominates —
# official/curated sources win near-ties against community chatter, never override relevance)
_PROV_RRF = {"official": 1.15, "curated": 1.05, "encyclopedic": 0.95, "community": 0.9}


def _retrieve_library(q: str, k, st: Store, emb):
    diy = diy_intent(q)
    core = _core_query(q) if diy else q
    parts = [t for t in "".join(c if c.isalnum() else " " for c in q.lower()).split() if len(t) > 2]
    long = [t for t in parts if t not in Store.FTS_STOP and len(t) >= 7]
    long = sorted(dict.fromkeys(long), key=len, reverse=True)[:2]

    # keyword passes run on separate read-only connections in parallel: one connection
    # serializes its queries, and a single BM25 pass over 10M+ chunks takes seconds
    def _kw(query_text):
        con = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True)
        try:
            return [cid for cid, _ in fts_keyword(con, query_text, 40)]
        finally:
            con.close()

    def _vq(text):
        return st.vector(emb.query(text), 40)

    vec, vec3, best = [], [], 0.0
    with ThreadPoolExecutor(max_workers=5) as ex:
        jobs = {"kw": ex.submit(_kw, core)}
        if diy:
            # how-to-make questions: a keyword pass on the subject plus how-to vocabulary pulls in
            # the survival manuals' improvised-gear sections over encyclopaedia definitions
            jobs["kw3"] = ex.submit(_kw, f"{core} {DIY_TERMS}")
        if long:
            # and one on the longest terms so a distinctive word like "photovoltaic" can still
            # surface a how-to that does not mention every word of a long question
            jobs["kw2"] = ex.submit(_kw, " ".join(long))
        try:
            if emb is None:
                from .embed import Embedder

                emb = Embedder(log=lambda *_: None)
            jobs["vec"] = ex.submit(_vq, q)
            if diy:
                jobs["vec3"] = ex.submit(_vq, f"{DIY_TERMS}: {q}")
        except Exception as e:  # keyword-only fallback if the embedder is down
            print(f"(vector search unavailable: {e})", file=sys.stderr)
        kw = jobs.pop("kw").result()
        kw3 = jobs.pop("kw3").result() if "kw3" in jobs else []
        kw2 = jobs.pop("kw2").result() if "kw2" in jobs else []
        try:
            if "vec" in jobs:
                hits = jobs["vec"].result()
                vec = [cid for cid, _ in hits]
                best = max((s for _, s in hits), default=0.0)
            if "vec3" in jobs:
                vec3 = [cid for cid, _ in jobs["vec3"].result()]
        except Exception as e:  # keyword-only fallback if the embedder is down
            print(f"(vector search unavailable: {e})", file=sys.stderr)
    # the how-to-make lists count double: they are the ones that match the question's actual intent.
    # colloquial questions (every term common) get their keyword votes discounted so BM25 noise
    # cannot outvote the vector list; the embedder being down restores full keyword trust.
    w = 1.0 if not vec else _keyword_weight(st, [t for t in _terms(q) if t not in Store.FTS_STOP][:10])
    fused_lists = [(kw, w), (kw2, w), (kw3, w), (vec, 1.0), (vec3, 1.0), (kw3, w), (vec3, 1.0)]
    fused = rrf_scores([l for l, _ in fused_lists if l], weights=[wt for l, wt in fused_lists if l])
    order = sorted(fused, key=fused.get, reverse=True)
    chunks = st.get(order[: k * 8])
    # provenance-weighted ranking: official/curated win near-ties, community slips
    prov_weighted = False
    if chunks:
        sids = {c["source"] for c in chunks.values() if c}
        qs = ",".join("?" * len(sids))
        prov = dict(st.db.execute(f"SELECT id, prov FROM sources WHERE id IN ({qs})", list(sids)).fetchall())
        if any(prov.values()):
            order = sorted(fused, key=lambda cid: fused[cid] * _PROV_RRF.get(
                prov.get((chunks.get(cid) or {}).get("source")), 1.0), reverse=True)
            prov_weighted = True
    picked, seen, seen_text = [], set(), set()
    for cid in order:
        c = chunks.get(cid)
        if not c:
            continue
        key = (c["source"], c["path"], c["heading"])
        sig = " ".join((c.get("text") or "")[:240].split())
        if key in seen or (sig and sig in seen_text):
            continue
        seen.add(key)
        if sig:
            seen_text.add(sig)
        c["url"] = citation_url(st, c)
        c["score"] = round(fused.get(cid, 0.0), 4)  # reciprocal-rank fusion score (higher = better)
        picked.append(c)
        if len(picked) == k:
            break
    return picked, {"keyword_hits": len(kw), "vector_hits": len(vec), "best_vector_sim": round(best, 3),
                    "diy_intent": diy, "kw_weight": round(w, 2), "prov_weighted": prov_weighted}


def pick_model(preferred=None):
    """Return (model_name, ctx_tokens) for the answer.

    With no preference, use whatever chat model Lemonade already has loaded (prefer the big
    35B when several are present) and never trigger a load or a switch. With an explicit
    preference, load that model first: the picker is the owner asking for the swap, and
    Lemonade keeps one LLM in memory at a time.
    With a non-Lemonade OpenAI backend, pick from GET {base}/models without loading anything.
    """
    if not config.LLM_IS_LEMONADE:
        base = config.LLM_BASE_URL.rstrip("/")
        r = requests.get(f"{base}/models", timeout=10, headers=config.llm_headers())
        r.raise_for_status()
        data = [m for m in r.json().get("data", []) if isinstance(m, dict) and m.get("id")]
        ids = [m["id"] for m in data]
        if preferred:
            if preferred not in ids:
                raise RuntimeError(f"{preferred} is not served by {base}" + (f" (served: {', '.join(ids)})" if ids else ""))
            name = preferred
        else:
            name = next((m for m in ids if m in config.LLM_MODELS), ids[0] if ids else None)
            if not name:
                raise RuntimeError(f"no chat model served at {base}")
        ctx = next((m.get("context_length") for m in data if m["id"] == name), None) or config.LLM_CTX_TOKENS
        return name, int(ctx)
    h = requests.get(f"{config.LEMONADE_URL}/health", timeout=5, headers=config.llm_headers()).json()
    llms = [m for m in h.get("all_models_loaded", []) if m.get("type") == "llm"]
    if preferred:
        if not any(m.get("model_name") == preferred for m in llms):
            avail = requests.get(f"{config.LEMONADE_URL}/models", timeout=5,
                                 headers=config.llm_headers()).json()
            names = [m.get("id") for m in avail.get("data", []) if m.get("id")]
            if preferred not in names:
                raise RuntimeError(
                    f"{preferred} is not installed in Lemonade"
                    + (f" (installed: {', '.join(names)})" if names else "")
                )
            r = requests.post(f"{config.LEMONADE_URL}/load",
                              json={"model_name": preferred}, timeout=(15, 600),
                              headers=config.llm_headers())
            r.raise_for_status()
            h = requests.get(f"{config.LEMONADE_URL}/health", timeout=5, headers=config.llm_headers()).json()
            llms = [m for m in h.get("all_models_loaded", []) if m.get("type") == "llm"]
        m = next((x for x in llms if x.get("model_name") == preferred), None)
        if not m:
            raise RuntimeError(f"Lemonade did not load {preferred}")
    else:
        big = [m for m in llms if "35B" in m.get("model_name", "")]
        m = (big or llms or [None])[0]
        if not m:
            raise RuntimeError("Lemonade has no chat model loaded; load one in Lemonade first")
    ctx = m.get("recipe_options", {}).get("ctx_size") or config.LLM_CTX_TOKENS
    return m["model_name"], int(ctx)


def _toks(s: str) -> int:
    return max(1, len(s) // 4)


def _label(c, i):
    if c.get("pinned") or c["source"] == reference.REF_SOURCE:
        return f"[{i}] {reference.LABEL} - {c['heading']} (checked {reference.checked_date()}; CDC/EPA/WHO/AHA/Red Cross)"
    loc = f"page {c['page']}" if c.get("page") else c["path"]
    tag = f" \u2014 {c['prov']}" if c.get("prov") else ""
    return f"[{i}] {c['title']} | {c['heading']} ({c['source']}, {loc}){tag}"


def _clean_history(history, max_turns=16, max_chars=6000):
    """Keep a well-formed, bounded conversation history: user/assistant roles, newest wins."""
    out = []
    for m in history or []:
        if not isinstance(m, dict):
            continue
        role, content = m.get("role"), m.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str) or not content.strip():
            continue
        content = content.strip()[:1800]
        if out and out[-1]["role"] == role:  # merge consecutive same-role turns (e.g. interrupted pairs)
            out[-1]["content"] = (out[-1]["content"] + "\n" + content)[-1800:]
            continue
        out.append({"role": role, "content": content})
        if len(out) > max_turns:
            out.pop(0)
    total = sum(len(m["content"]) for m in out)
    while out and total > max_chars:
        total -= len(out[0]["content"])
        out.pop(0)
    return out


def _retrieval_query(q, history):
    """Follow-ups like 'what about for kids?' retrieve poorly alone; fold in recent user turns."""
    if not history:
        return q
    prev = [m["content"] for m in history if m["role"] == "user"][-2:]
    ctx = " ".join(p[:160] for p in prev).strip()
    return f"{ctx} {q}".strip() if ctx else q


def _format_history(history, budget_toks):
    """Oldest-first transcript lines that fit the token budget (newest turns kept)."""
    kept, total = [], 0
    for m in reversed(history):
        line = f"{'USER' if m['role'] == 'user' else 'ORACLE'}: {m['content']}"
        t = _toks(line)
        if total + t > budget_toks:
            break
        kept.append(line)
        total += t
    kept.reverse()
    return "\n".join(kept)


def build_prompt(q, chunks, ctx_tokens, max_out, history=None, panic=False):
    """Fit system + sources + (conversation) + question + answer into the model context.

    Vetted reference sections are never trimmed. Ordinary library passages share what is left (about 300-600
    tokens each); at ctx 8192 nothing is cut, at ctx 4096 they are trimmed. Returns (prompt, max_tokens).
    """
    ref = [c for c in chunks if c.get("pinned") or c["source"] == reference.REF_SOURCE]
    lib = [c for c in chunks if c not in ref]
    hist_block = _format_history(history, min(1200, max(200, ctx_tokens // 4))) if history else ""
    hist_toks = _toks(hist_block) if hist_block else 0
    overhead = _toks(SYSTEM) + _toks(q) + hist_toks + 120 + 40 * len(chunks)
    ref_toks = sum(_toks(c["text"]) for c in ref)
    min_lib = 300 * max(1, len(lib)) if lib else 0
    if ctx_tokens - max_out - overhead - ref_toks < min_lib:  # too tight: shrink the answer budget, keep floor
        max_out = max(MIN_OUT_TOKENS, ctx_tokens - overhead - ref_toks - min_lib)
    avail = ctx_tokens - max_out - overhead - ref_toks
    per = (min(1000, max(300, avail // max(1, len(lib)))) if lib else 0) * 4  # chars per library passage
    parts, saw_lib = [], False
    for i, c in enumerate(chunks, 1):
        if c not in ref and not saw_lib:
            parts.append(
                "LIBRARY sources below are not vetted. Use them only for extra context. "
                "If they give a different dose, recipe, rate or ratio than a VERIFIED source, "
                "do not list or mix in those numbers."
            )
            saw_lib = True
        body = c["text"] if c in ref else ((c["text"] + "\n" + c["more"]) if c.get("more") else c["text"])[:per]
        parts.append(f"{_label(c, i)}\n{body}")
    middle = ""
    if hist_block:
        middle = (
            "\n\nThis is a follow-up in an ongoing conversation. Use the exchange below for context "
            "(for example what \"it\" or \"they\" refers to), but answer the Question at the end.\n\n"
            "Conversation so far:\n" + hist_block
        )
    prompt = "Sources:\n\n" + "\n\n".join(parts) + middle + (
        f"\n\nQuestion: {q}\nAnswer with citations. If a VERIFIED source is about this question, "
        "copy its numbers exactly and do not list alternative recipes or doses from LIBRARY sources. "
        "If no VERIFIED source is about the question, answer from the library sources that are, using whatever "
        "relevant material they contain.\n/no_think"
    )
    if panic:
        prompt += (
            "\n\nTHIS IS AN IN-PROGRESS MEDICAL OR SAFETY EMERGENCY. Answer in this exact shape: "
            "(1) first line: Call 911 (or your local emergency number) now, if not already called. "
            "(2) Then ONLY the first 3-5 actions as numbered imperative steps, one line each, no explanations. "
            "(3) Then one short line on when to stop or switch to the next step (CPR, unconscious care). "
            "Defer all background, comparisons and caveats until after the steps. Speed over completeness."
        )
    return prompt, max_out


def ask(q: str, k=5, use_llm=True, st=None, emb=None, history=None, model=None):
    """One complete answer; consumes iter_answer so CLI, /api/ask and the web UI share one
    code path. model names a Lemonade chat model to load/use; None keeps the loaded one."""
    res = {"question": q, "sources": [], "diagnostics": {}}
    for ev in iter_answer(q, k, use_llm, st, emb, history, model=model):
        t = ev.get("event")
        if t == "sources":
            res["sources"] = ev["sources"]
            res["diagnostics"] = ev.get("diagnostics") or {}
        elif t == "model":
            res["model"] = ev.get("model")
        elif t == "done":
            res["answer"] = ev.get("answer")
            for key in ("usage", "tok_per_s", "max_tokens"):
                if ev.get(key) is not None:
                    res[key] = ev[key]
        elif t == "error":
            raise RuntimeError(ev.get("error") or "Unknown error")
    return res


class _RefusalSniffer:
    """Hold back the visible stream until it is known not to open with the not-covered template.
    A refusal stays hidden (the caller may retry with expanded retrieval); a normal answer is
    flushed through unchanged the moment it diverges from the template."""

    def __init__(self):
        self.held = ""
        self.refusal = False
        self.decided = False

    def feed(self, piece: str) -> str:
        if self.refusal:
            self.held += piece
            return ""                      # confirmed refusal: keep buffering silently
        if self.decided:
            return piece
        self.held += piece
        s = " ".join(self.held.split())
        if not s:
            return ""
        head = NOT_COVERED[:-1].lower()
        sl = s.lower()
        if (len(sl) <= len(head) and head.startswith(sl)) or sl.startswith(head):
            if len(sl) >= len(head):
                self.refusal = True
            return ""                      # still matching (or matched) the template: keep holding
        self.decided = True
        return self.held

    @property
    def text(self) -> str:
        return " ".join(self.held.split())


def _is_refusal(text: str) -> bool:
    s = " ".join((text or "").lstrip().split())[: len(NOT_COVERED) + 10]
    return s.lower().startswith(NOT_COVERED[:-1].lower())


def _expanded_query(q: str, chunks) -> str:
    """Round-2 query: the question plus terms shared by the top non-pinned passages that the
    question itself lacks — the corpus bridging its own vocabulary gap."""
    qterms = set(_terms(q))
    per_doc = []
    for c in chunks[:6]:
        if c.get("pinned") or c.get("source") == reference.REF_SOURCE:
            continue
        d = f"{c.get('title') or ''} {c.get('heading') or ''} {c.get('text') or ''}"
        per_doc.append({t for t in _terms(d)
                        if len(t) >= 5 and t not in Store.FTS_STOP and t not in _LOWINFO and t not in qterms})
    common = {}
    for toks in per_doc:
        for t in toks:
            common[t] = common.get(t, 0) + 1
    need = max(2, (len(per_doc) // 2) + 1) if per_doc else 99
    extra = [t for t, n in sorted(common.items(), key=lambda kv: -kv[1]) if n >= need][:6]
    return f"{q} {' '.join(extra)}" if extra else q


def _new_passages(a, b, at_least=2) -> bool:
    """True when round 2 offers genuinely new passages worth a second model call."""
    if not b:
        return False
    key = lambda cs: {(c["source"], c["path"], c.get("page")) for c in (cs or [])}
    return len(key(b) - key(a)) >= at_least


def _sources_event(q, chunks, diag):
    sources = [{"n": i, "pinned": bool(c.get("pinned")),
                **{x: c[x] for x in ("source", "title", "heading", "path", "page", "url", "prov")},
                "score": c.get("score"),
                "snippet": " ".join((c.get("text") or "").split())[:700]}
               for i, c in enumerate(chunks, 1)]
    return {"event": "sources", "question": q, "sources": sources, "diagnostics": diag}


class _ThinkFilter:



    """Hold back streamed tokens that belong to a <think>…</think> block."""

    def __init__(self):
        self.buf = ""
        self.skipping = False

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = []
        while True:
            if not self.skipping:
                i = self.buf.find("<think>")
                if i == -1:
                    keep = max(0, len(self.buf) - 6)
                    out.append(self.buf[:keep])
                    self.buf = self.buf[keep:]
                    break
                out.append(self.buf[:i])
                self.buf = self.buf[i + len("<think>"):]
                self.skipping = True
            else:
                j = self.buf.find("</think>")
                if j == -1:
                    self.buf = self.buf[-(len("</think>") - 1):] if len(self.buf) >= len("</think>") - 1 else self.buf
                    # if not enough to maybe complete the tag, drop all but the tail
                    if len(self.buf) > len("</think>") - 1:
                        self.buf = self.buf[-(len("</think>") - 1):]
                    break
                self.buf = self.buf[j + len("</think>"):]
                self.skipping = False
        return "".join(out)

    def flush(self) -> str:
        if self.skipping:
            self.buf = ""
            return ""
        text, self.buf = self.buf, ""
        return text


def iter_answer(q: str, k=5, use_llm=True, st=None, emb=None, history=None,
                should_stop=None, on_upstream=None, model=None):
    """Yield event dicts for the web UI: sources, then model, token, and done (or error).

    history is a list of {"role": "user"|"assistant", "content": str} turns from earlier in the
    conversation; it steers retrieval on follow-ups and is folded into the prompt for context.
    ask() consumes this same generator, so CLI, /api/ask and the stream stay in lockstep.
    model, if given, is a Lemonade chat model_name to load (if needed) and answer with; None
    keeps whichever model is already loaded.

    should_stop, if given, is a zero-arg callable; once it returns true the generator closes the
    Lemonade HTTP stream (if any) and returns without a done event. on_upstream, if given, is
    called with the live requests.Response so the caller can close it from another thread (e.g.
    when the browser disconnects mid-token).
    """
    history = _clean_history(history)
    try:
        chunks, diag = retrieve(_retrieval_query(q, history), k, st, emb)
    except Exception as e:
        yield {"event": "error", "error": f"Library search failed: {e}"}
        return
    sources = [{"n": i, "pinned": bool(c.get("pinned")),
                **{x: c[x] for x in ("source", "title", "heading", "path", "page", "url", "prov")},
                "score": c.get("score"),
                "snippet": " ".join((c.get("text") or "").split())[:700]}
               for i, c in enumerate(chunks, 1)]
    yield {"event": "sources", "question": q, "sources": sources, "diagnostics": diag}
    if not chunks:
        yield {"event": "done", "answer": NOT_COVERED + " (no matching passages in the index)", "model": None}
        return
    if not use_llm:
        yield {"event": "done", "answer": None, "model": None}
        return
    try:
        model, ctx = pick_model(model)
        for attempt in (1, 2):
            prompt, max_out = build_prompt(q, chunks, ctx, MAX_OUT_TOKENS, history=history,
                                           panic=bool(diag.get("panic")))
            yield {"event": "model", "model": model, "max_tokens": max_out}
            body = {
                "model": model, "temperature": 0.2, "max_tokens": max_out, "stream": True,
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": prompt},
                ],
            }
            if should_stop and should_stop():
                return
            acc, usage, tok_s, finish_reason, stream_err = [], None, None, None, None
            filt = _ThinkFilter()
            sniff = _RefusalSniffer()
            with requests.post(f"{config.LEMONADE_URL}/chat/completions", timeout=(15, 600),
                               json=body, stream=True, headers=config.llm_headers()) as r:
                if on_upstream:
                    on_upstream(r)
                if should_stop and should_stop():
                    r.close()
                    return
                if r.status_code >= 400:
                    # Keep the server's own reason (e.g. strixite's K/V-growth refusal) in
                    # the message; raise_for_status alone would show only the HTTP status.
                    detail = ""
                    try:
                        j = r.json()
                        e = j.get("error") or j
                        detail = (e.get("message") or e.get("type")) if isinstance(e, dict) else str(e)
                    except Exception:
                        detail = (r.text or "")[:300]
                    raise RuntimeError(f"{r.status_code} from model server: {detail or r.reason}")
                # llama-server sends "Content-Type: text/event-stream" with no charset;
                # requests then assumes ISO-8859-1 and mojibakes the UTF-8 tokens.
                r.encoding = "utf-8"
                try:
                    for line in r.iter_lines(decode_unicode=True):
                        if should_stop and should_stop():
                            return
                        if not line:
                            continue
                        if line.startswith("data:"):
                            data = line[5:].strip()
                        elif line.lstrip().startswith("{"):
                            data = line.strip()
                        else:
                            continue
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(chunk, dict):
                            continue
                        if chunk.get("error"):
                            e = chunk["error"]
                            msg = (e.get("message") or e.get("type")) if isinstance(e, dict) else str(e)
                            stream_err = msg or str(e)
                            break
                        if chunk.get("usage"):
                            usage = chunk["usage"]
                        tm = chunk.get("timings") or {}
                        if tm.get("predicted_per_second"):
                            tok_s = round(tm["predicted_per_second"], 1)
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        if choices[0].get("finish_reason"):
                            finish_reason = choices[0]["finish_reason"]
                        delta = choices[0].get("delta") or {}
                        piece = delta.get("content") or ""
                        if not piece:
                            continue
                        visible = filt.feed(piece)
                        if visible:
                            out = sniff.feed(visible)
                            if out:
                                acc.append(out)
                                yield {"event": "token", "text": out}
                except (requests.exceptions.ChunkedEncodingError,
                        requests.exceptions.ConnectionError,
                        requests.exceptions.RequestException, OSError) as e:
                    if should_stop and should_stop():
                        return
                    yield {"event": "error", "error": f"The model failed: {e}"}
                    return
                finally:
                    try:
                        r.close()
                    except Exception:
                        pass
            if should_stop and should_stop():
                return
            tail = filt.flush()
            if tail:
                out = sniff.feed(tail)
                if out:
                    acc.append(out)
                    yield {"event": "token", "text": out}
            if stream_err:
                yield {"event": "error", "error": f"The model failed: {stream_err}"}
                return
            text = sniff.text if sniff.refusal else "".join(acc).strip()
            if not text:
                if finish_reason == "length":
                    why = "hit its output limit before writing an answer"
                elif finish_reason and finish_reason != "error":
                    why = f"stopped ({finish_reason}) without writing an answer"
                else:
                    why = "failed or closed the stream without an error message"
                yield {"event": "error", "error": f"The model {why}. Try again."}
                return
            if sniff.refusal and attempt == 1:
                # the answer opens with the not-covered template: before showing it, retrieve once
                # more with a query expanded from the first round's own top passages
                try:
                    retry_chunks, retry_diag = retrieve(
                        _expanded_query(_retrieval_query(q, history), chunks), k, st, emb)
                except Exception:
                    retry_chunks = None
                if retry_chunks and _new_passages(chunks, retry_chunks):
                    chunks = retry_chunks
                    retry_diag = dict(diag or {})
                    retry_diag["expanded_retry"] = True
                    yield _sources_event(q, chunks, retry_diag)
                    continue
            if sniff.refusal:
                yield {"event": "token", "text": text}
            ev = {"event": "done", "answer": text, "model": model, "max_tokens": max_out}
            if usage:
                ev["usage"] = usage
            if tok_s:
                ev["tok_per_s"] = tok_s
            yield ev
            return
    except Exception as e:
        if should_stop and should_stop():
            return
        yield {"event": "error", "error": f"The model failed: {e}"}




def render(res) -> str:
    out = [res["answer"] or "(retrieval only)", "", "(Check any dose, ratio or measurement in the cited source before acting.)", "", "Sources:"]
    for s in res["sources"]:
        loc = f"p.{s['page']}" if s.get("page") else s["path"]
        out.append(f"  [{s['n']}] {s['title']} | {s['heading']} ({s['source']}, {loc})\n      {s['url']}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="+")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-llm", action="store_true")
    a = ap.parse_args()
    res = ask(" ".join(a.question), a.k, not a.no_llm)
    print(json.dumps(res, indent=2) if a.json else render(res))


if __name__ == "__main__":
    main()
