"""Text extraction from ZIM archives (python-libzim) and PDFs (PyMuPDF).

Each document yields a list of blocks: (heading_path, text, page). page is None for ZIM entries.
"""
from __future__ import annotations

import os
import pickle
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Iterator, NamedTuple

from lxml import html as lhtml

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCKS = {"p", "li", "pre", "dd", "dt", "blockquote", "th", "td", "figcaption", "caption"} | HEADINGS
DROP = {"script", "style", "noscript", "nav", "footer", "header", "form", "button", "svg", "math", "sup"}
DROP_CLASSES = re.compile(r"\b(navbox|reflist|references|mw-editsection|metadata|noprint|sidebar|catlinks|hatnote)\b")
WS = re.compile(r"\s+")
LEADERS = re.compile(r"(\.\s?){4,}|_{4,}|-{6,}")
# docinfo titles that are really a downloader's temp/partial filename ("hzy7134.tmp", "42511cvr")
# are garbage; also short extensionless codes (digits, no 4-letter run) like "uta4394"
FILENAME_TITLE = re.compile(
    r"^[\w -]{1,64}\.(?:pdf|tmp|temp|part|partial|download|crdownload)$"
    r"|^(?=[a-z0-9]{4,16}$)(?=[a-z0-9]*\d)(?!.*[a-z]{4}).*$", re.I)


class Doc(NamedTuple):
    title: str
    path: str               # ZIM entry path or PDF file name
    blocks: list            # [(heading, text, page)]


def _clean(t: str) -> str:
    return WS.sub(" ", LEADERS.sub(" … ", t)).strip()


def html_blocks(raw: bytes, title: str) -> list:
    try:
        root = lhtml.fromstring(raw)
    except Exception:
        return []
    for bad in root.iter(*DROP):
        bad.drop_tree() if bad.getparent() is not None else None
    for el in root.xpath("//*[@class]"):
        if DROP_CLASSES.search(el.get("class", "")) and el.getparent() is not None:
            el.drop_tree()
    blocks, h = [], [title]
    for el in root.iter(*BLOCKS):
        # skip blocks nested in another block (avoid duplicate text)
        if any(a.tag in BLOCKS for a in el.iterancestors()):
            continue
        txt = _clean(el.text_content())
        if not txt:
            continue
        if el.tag in HEADINGS:
            level = int(el.tag[1])
            h = h[: max(1, level - 1)] + [txt] if level > 1 else [txt]
            continue
        blocks.append((" > ".join(dict.fromkeys(h)), txt, None))
    return blocks


def iter_zim(path: Path, start: int = 0) -> Iterator[tuple[int, Doc | None]]:
    """Yield (entry_index, Doc or None) from entry `start` onward. None = skipped entry."""
    from libzim.reader import Archive

    arc = Archive(str(path))
    get = getattr(arc, "get_entry_by_id", None) or getattr(arc, "_get_entry_by_id")
    n, errors = arc.entry_count, 0
    for i in range(start, n):
        try:
            e = get(i)
            if e.is_redirect:
                yield i, None
                continue
            item = e.get_item()
            mt = item.mimetype
            if mt.startswith("text/html"):
                yield i, Doc(e.title or e.path, e.path, html_blocks(bytes(item.content), e.title or e.path))
            elif mt == "application/pdf":  # zimgit-style collections embed PDFs
                d = pdf_doc(path=None, data=bytes(item.content), name=e.title or e.path)
                if not d.blocks:
                    yield i, None
                    continue
                yield i, Doc(d.title, e.path, d.blocks)
            else:
                yield i, None
        except Exception as ex:
            errors += 1
            if errors <= 5:
                import sys
                print(f"extract error {path.name}#{i}: {ex}", file=sys.stderr)
            yield i, None


def zim_entry_count(path: Path) -> int:
    from libzim.reader import Archive

    return Archive(str(path)).entry_count


def pdf_doc(path: Path | None = None, data: bytes | None = None, name: str = "") -> Doc:
    """Extract text from a PDF. Runs in a child process so a PyMuPDF native crash cannot kill ingest."""
    if os.environ.get("ORACLE_PDF_WORKER") == "1":
        return _pdf_doc_inner(path, data, name)
    return _pdf_doc_isolated(path, data, name)


def _pdf_doc_isolated(path: Path | None, data: bytes | None, name: str) -> Doc:
    empty = Doc(name or (path.name if path else "pdf"), name or (path.name if path else ""), [])
    with tempfile.TemporaryDirectory(prefix="oracle-pdf-") as td:
        src = Path(td) / "in.pdf"
        out = Path(td) / "out.pkl"
        if data is not None:
            src.write_bytes(data)
        elif path is not None:
            src = Path(path)
        else:
            return empty
        env = os.environ.copy()
        env["ORACLE_PDF_WORKER"] = "1"
        try:
            r = subprocess.run(
                [sys.executable, "-m", "oracle.extract", str(src), str(out), name],
                env=env, capture_output=True, text=True, timeout=180,
            )
        except subprocess.TimeoutExpired:
            print(f"pdf extract timed out: {name}", file=sys.stderr)
            return empty
        if r.returncode != 0 or not out.exists():
            print(f"pdf extract failed ({r.returncode}): {name} {(r.stderr or '')[:300]}", file=sys.stderr)
            return empty
        title, path_, blocks = pickle.loads(out.read_bytes())
        return Doc(title, path_, blocks)


_MD_COMMENT = re.compile(r"<!--.*?-->", re.S)
_MD_IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_FRONT = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.S)


def md_doc(path: Path) -> Doc:
    """Markdown bundle -> Doc. One `# Title` page per section of a bundle like corpus/md/meshtastic-docs.md;
    pages with `## ` sub-sections keep them in the heading. Blocks are (heading, text, page) like PDFs."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    title = _clean(path.stem.replace("-", " ").replace("_", " ")) or "markdown"
    blocks: list = []
    pages = re.split(r"(?m)^# ", _MD_FRONT.sub("", raw))[1:]
    for pno, pg in enumerate(pages, 1):
        lines = pg.split("\n", 1)
        ptitle = _clean(lines[0])
        body = lines[1] if len(lines) > 1 else ""
        base = f"{title} > {ptitle}" if ptitle else title
        secs = re.split(r"(?m)^## ", body)
        for si, sec in enumerate(secs):
            if si == 0:
                heading, rest = base, sec
            else:
                sec_lines = sec.split("\n", 1)
                heading = f"{base} > {_clean(sec_lines[0])}" if sec_lines[0].strip() else base
                rest = sec_lines[1] if len(sec_lines) > 1 else ""
            rest = _MD_COMMENT.sub(" ", rest)
            rest = _MD_IMG.sub(" ", rest)
            rest = _MD_LINK.sub(lambda m: m.group(1) or "", rest)
            for para in re.split(r"\n\s*\n", rest):
                para = para.strip(" \t")
                if len(_clean(para)) > 3:
                    blocks.append((heading, para, pno))
    return Doc(title, path.name, blocks)


def _pdf_doc_inner(path: Path | None = None, data: bytes | None = None, name: str = "") -> Doc:
    import pymupdf

    doc = pymupdf.open(stream=data, filetype="pdf") if data is not None else pymupdf.open(str(path))
    stem = Path(name).stem if name else path.stem
    meta_title = _clean((doc.metadata or {}).get("title") or "")
    title = (meta_title
             if len(meta_title) > 3 and not FILENAME_TITLE.fullmatch(meta_title)
             and not meta_title.lower().startswith(("microsoft", "untitled", "unknown", "http", "www."))
             else stem.replace("_", " "))
    toc = [(p, _clean(t)) for _lvl, t, p in doc.get_toc(simple=True) if p > 0]
    blocks = []
    for pno in range(doc.page_count):
        page = pno + 1
        heading = title
        for p, t in toc:
            if p <= page:
                heading = f"{title} > {t}"
            else:
                break
        text = doc[pno].get_text("text")
        for para in re.split(r"\n\s*\n", text):
            para = _clean(para)
            if len(para) > 3:
                blocks.append((heading, para, page))
    return Doc(title, name or path.name, blocks)


if __name__ == "__main__":
    # child worker: python -m oracle.extract IN.pdf OUT.pkl [NAME]
    os.environ["ORACLE_PDF_WORKER"] = "1"
    src, dest = Path(sys.argv[1]), Path(sys.argv[2])
    name = sys.argv[3] if len(sys.argv) > 3 else src.name
    d = _pdf_doc_inner(path=src, name=name)
    dest.write_bytes(pickle.dumps((d.title, d.path, d.blocks)))
