"""Check downloaded library PDFs (manifest/books.csv + PDF rows in manifest/sources.csv):
they open, have pages, and are not marked distribution-restricted.
Restricted files are moved to $ORACLE_HOME/local/quarantine/ with --quarantine.

    python -m oracle.verify_books [--quarantine] [--only ID]
Report: $ORACLE_HOME/logs/verify_books.csv (id, status, pages, text_chars, note)
"""
from __future__ import annotations

import argparse
import csv
import re
import shutil

from . import config

# Match explicit restricted markers only. A negative lookahead on
# "distribution restriction: (?!approved...)" false-positives on OCR covers such
# as "'Approved for public release", "Approved for public relase", "Aproved for...",
# or "This manual is approved for public release". Distribution statement A is public.
# "DESTRUCTION NOTICE" is standard boilerplate on public-release Army PDFs too.
RESTRICTED = re.compile(
    r"distribution\s+(?:is\s+)?authorized\s+to\s+(?:u\.?\s?s\.?\s+)?(?:gov\w*|gov't|dod|department|agencies)"
    r"|distribution\s+statement\s+[b-f]\b"
    r"|distribution\s+restriction\s+[b-f]\b"
    r"|for\s+official\s+(?:government\s+)?use\s+only"
    r"|not\s+releasable\s+to",
    re.I,
)


def check(path):
    import pymupdf

    try:
        doc = pymupdf.open(str(path))
    except Exception as ex:  # noqa: BLE001
        return "broken", 0, 0, str(ex)[:120]
    n = doc.page_count
    if n == 0:
        return "broken", 0, 0, "no pages"
    pages = list(range(min(4, n))) + ([n - 1] if n > 4 else [])
    text = " ".join(doc[p].get_text("text") for p in pages)
    m = RESTRICTED.search(text)
    if m:
        return "restricted", n, len(text), m.group(0)[:80].replace("\n", " ")
    return ("ok" if len(text.strip()) > 50 else "ok-noText"), n, len(text), ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quarantine", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args()
    mans = [config.REPO / "manifest" / "books.csv", config.REPO / "manifest" / "sources.csv"]
    rows: list[dict] = []
    for man in mans:
        if not man.exists():
            continue
        with open(man, newline="", encoding="utf-8") as fh:
            rows.extend(r for r in csv.DictReader(fh) if (r.get("filename") or "").lower().endswith(".pdf"))
    out = config.LOGS / "verify_books.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    qdir = config.HOME / "local" / "quarantine"
    with open(out, "w", newline="", encoding="utf-8") as fo:
        w = csv.writer(fo)
        w.writerow(["id", "status", "pages", "text_chars", "note"])
        for r in rows:
            if a.only and r["id"] != a.only:
                continue
            p = config.CORPUS / r["category"] / r["filename"]
            if not p.exists() or p.with_name(p.name + ".aria2").exists():
                st, n, c, note = "missing", 0, 0, ""
            else:
                st, n, c, note = check(p)
                if st == "restricted" and a.quarantine:
                    qdir.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(p), str(qdir / p.name))
                    note += " (quarantined)"
            counts[st] = counts.get(st, 0) + 1
            w.writerow([r["id"], st, n, c, note])
            if st in ("restricted", "broken"):
                print(f"{st:10} {r['id']}  {note}")
    print("summary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())), f"-> {out}")


if __name__ == "__main__":
    main()
