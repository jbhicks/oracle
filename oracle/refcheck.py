"""Re-verify the 13 VERIFIED critical-numbers sections against their cited sources.

python -m oracle.refcheck [--dry]

Fetches every http(s) URL cited in reference/critical-numbers.md and compares each with
the baseline in $ORACLE_HOME/local/refcheck-state.json using two signals:

  similarity   token-set Jaccard against the last fetch. < 0.85 = CHANGED (page rewritten:
                re-read the section's figures; exit 1), 0.85-0.95 = DRIFT (minor churn),
                >= 0.95 = stable. Byte-hash comparison is useless here: several cited pages
                (Red Cross, essentialmeds) rotate scripts and tokens on every request.
  figure check the section's bolded figures (digits + unit) should still appear in the
                page's visible text; a missing one is reported as VERIFY (informational -
                the vetting paraphrases some figures, so misses need a human eye).

Baseline (state) is updated for every successfully fetched URL unless --dry is given, so
each run is a clean diff against the last. CDC/HRSA pages block scripted fetches with 403;
those sections are re-verified by hand (or through the browse-driven real browser).
"""
from __future__ import annotations

import json
import re
import sys
import time

import requests

from . import config, reference

UA = "oracle-refcheck/1.0 (offline emergency library; verifying cited figures)"
_URL_RE = re.compile(r"https?://[^\s\)\]\|\"']+")
_SCRIPT_STYLE = re.compile(r"(?is)<(script|style|noscript)[^>]*>.*?</\1\s*>")
_TOKEN_SCRUB = re.compile(r"(?i)(csrf[_-]?(token|mid)|nonce)\s*[=:]\s*[\"']?[\w\-+/=.]{8,}")
_WS = re.compile(r"\s+")
_UNIT_RE = re.compile(r"\b(drops?|mg|ml|kg|minutes?|hours?|inches|teaspoons?|percent|"
                      r"compressions|pound|feet|meter)\b|[°%]")
_SPLIT_RE = re.compile(r"[a-z0-9][a-z0-9.\-/]{2,}")


def _visible_text(content: bytes) -> str:
    t = content.decode("utf-8", "replace")
    t = _SCRIPT_STYLE.sub(" ", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = _TOKEN_SCRUB.sub(" ", t)
    return _WS.sub(" ", t.replace("&nbsp;", " ").replace("&amp;", "&")).strip().lower()


def _tokens(text: str) -> set:
    return set(_SPLIT_RE.findall(text))


def _sections():
    """[(title, body, urls)] in file order."""
    md = reference.REF_FILE.read_text(encoding="utf-8")
    out, title, body = [], "", ""
    for block in re.split(r"(?m)^(#{1,2} .*)$", md):
        if block.startswith("#"):
            if title and _URL_RE.search(body):
                out.append((title, body, sorted(set(u.rstrip(".,;") for u in _URL_RE.findall(body)))))
            title, body = block.lstrip("# ").strip(), ""
        else:
            body = block
    if title and _URL_RE.search(body):
        out.append((title, body, sorted(set(u.rstrip(".,;") for u in _URL_RE.findall(body)))))
    return out


def _figures(body: str) -> list:
    """Bolded figures worth verifying: the span from its first digit onward."""
    out = []
    for b in re.findall(r"\*\*(.+?)\*\*", body):
        b = _WS.sub(" ", re.sub(r"[`*]", "", b)).strip().lower()
        if re.search(r"\d", b) and _UNIT_RE.search(b):
            m = re.search(r"\d.*$", b)
            if m and len(m.group(0)) >= 3:
                out.append(m.group(0).rstrip(".,;:"))
    return out


def _state_path():
    return config.HOME / "local" / "refcheck-state.json"


def _load_state():
    p = _state_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_state(state):
    p = _state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")


def main():
    dry = "--dry" in sys.argv[1:]
    state = _load_state()
    report, n_changed, n_new, n_bad, n_verify = [], 0, 0, 0, 0
    for title, body, urls in _sections():
        figures = _figures(body)
        texts = []        # visible text of every page of this section that fetched OK
        for url in urls:
            try:
                r = requests.get(url, timeout=25, headers={"User-Agent": UA})
            except requests.RequestException as e:
                report.append(f"UNREACHABLE {title}: {url} ({type(e).__name__})")
                n_bad += 1
                continue
            if r.status_code >= 400:
                report.append(f"UNREACHABLE {title}: {url} (HTTP {r.status_code})")
                n_bad += 1
                continue
            if "pdf" in (r.headers.get("content-type") or "") or url.lower().endswith(".pdf"):
                text = ""   # binary PDF: similarity is still tracked on raw bytes, figures cannot be
                toks = _tokens(r.content.decode("utf-8", "replace"))
            else:
                text = _visible_text(r.content)
                toks = _tokens(text)
            texts.append(text)
            old = state.get(url, {}).get("tokens")
            if old is None:
                report.append(f"NEW          {title}: {url}")
                n_new += 1
            else:
                old = set(old)
                sim = len(toks & old) / max(1, len(toks | old))
                if sim < 0.85:
                    report.append(f"CHANGED      {title}: {url} (similarity {sim:.2f}: the page was "
                                  f"rewritten - re-read this section's figures)")
                    n_changed += 1
                elif sim < 0.95:
                    report.append(f"DRIFT        {title}: {url} (similarity {sim:.2f}: minor churn)")
            if not dry:
                state[url] = {"tokens": sorted(toks), "checked": time.strftime("%Y-%m-%d")}
        for fig in figures:
            if not any(fig in t for t in texts):
                report.append(f"VERIFY       {title}: figure {fig!r} not found verbatim on any cited page")
                n_verify += 1
    if not dry:
        _save_state(state)
    print("\n".join(report) if report else "all cited sources match their baselines")
    print(f"\nrefcheck: {n_new} new baselines, {n_changed} changed, {n_bad} unreachable, "
          f"{n_verify} figures to verify by eye")
    print("CHANGED means a cited source was rewritten: re-read the section, update "
          "reference/critical-numbers.md, then re-index with scripts/index.ps1 -Ref.")
    return 1 if n_changed else 0


if __name__ == "__main__":
    sys.exit(main())
