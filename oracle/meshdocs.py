"""Bundle the Meshtastic Docusaurus docs (meshtastic/meshtastic, docs/**) into one Markdown file.

The site is Markdown/HTML, not ZIM/PDF, so ingest gets a Markdown reader instead (see extract.md_doc).
This module is the fetch-side helper the twin scripts call: walk a checkout's docs directory, one
`# <Page Title>` section per page, front matter stripped, relative links reduced to their label text.
Files under `blocks/` starting with `_` are Docusaurus partial snippets, not pages; they are skipped.

    python -m oracle.meshdocs SRC_DOCS_DIR OUT.md [--repo-url URL]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
_TITLE = re.compile(r"(?m)^title:\s*(.+?)\s*$")
_H1 = re.compile(r"(?m)^#\s+(.+?)\s*$")


def page_title(text: str, rel: Path) -> str:
    m = _FRONT.match(text)
    if m:
        t = _TITLE.search(m.group(1))
        if t:
            return t.group(1).strip().strip("\"'")
    m = _H1.search(text)
    if m:
        return m.group(1).strip()
    return rel.with_suffix("").name.replace("-", " ").replace("_", " ").strip().title()


def strip_front(text: str) -> str:
    m = _FRONT.match(text)
    return text[m.end():] if m else text


def build(src: Path, out: Path, repo_url: str = "https://github.com/meshtastic/meshtastic") -> int:
    files = sorted(p for p in src.rglob("*")
                   if p.suffix.lower() in (".md", ".mdx") and not p.name.startswith("_"))
    parts = [f"# Meshtastic documentation\n",
             f"Source: {repo_url} (docs/ directory, Docusaurus). One `#` section per page.\n"]
    n = 0
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        title = page_title(text, p.relative_to(src))
        body = strip_front(text).strip()
        if not body:
            continue
        parts.append(f"\n# {title}\n\n*Source file: {p.relative_to(src)}*\n\n{body}\n")
        n += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(parts), encoding="utf-8")
    return n


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        sys.exit(2)
    url = "https://github.com/meshtastic/meshtastic"
    if "--repo-url" in a:
        i = a.index("--repo-url")
        url, a = a[i + 1], a[:i] + a[i + 2:]
    print(f"bundled {build(Path(a[0]), Path(a[1]), url)} pages -> {a[1]}")
