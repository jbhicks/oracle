"""Bundle DailyMed SPL release zips into Markdown bundles so the indexer can read them.

DailyMed ships the full FDA SPL corpus as ~3 GB zips of per-label zips (one HL7 CDA XML + product
photos each). The photos are most of the bytes; the text is ~19 KB per label. This module opens each
label's XML, keeps its sections (title + text), and writes one `# <Product>` page per label into a
single Markdown bundle that extract.md_doc / ingest can index like any other .md.

    python -m oracle.spldocs OUT.md PART1.zip PART2.zip ...
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

from lxml import etree

NS = "{urn:hl7-org:v3}"
_WS = re.compile(r"\s+")


def _clean(t: str) -> str:
    return _WS.sub(" ", t or "").strip()


def label_pages(zf: zipfile.ZipFile):
    """Yield (name, setid, [(section title, text)]) for every label inside one release zip."""
    for inner in sorted(n for n in zf.namelist() if n.lower().endswith(".zip")):
        try:
            with zipfile.ZipFile(io.BytesIO(zf.read(inner))) as iz:
                xmls = [n for n in iz.namelist() if n.lower().endswith(".xml")]
                if not xmls:
                    continue
                root = etree.fromstring(iz.read(xmls[0]))
        except (zipfile.BadZipFile, etree.XMLSyntaxError, OSError):
            continue
        setid = root.get("id") or Path(inner).stem.split("_")[-1]
        # product name: first <name> under <subject> (CDA convention); older labels fall back to section titles
        name = _clean(root.findtext(f".//{NS}subject//{NS}name") or "")
        seen: set = set()
        sections = []
        for i, s in enumerate(root.iter(NS + "section")):
            code = s.find(NS + "code")
            title = _clean(s.findtext(NS + "title") or (code.get("displayName") if code is not None else "") or "")
            text = _clean(" ".join(s.itertext()))
            if not text or (title, text) in seen:
                continue
            seen.add((title, text))
            sections.append((title or f"Section {i + 1}", text))
        if not sections:
            continue
        if not name:
            # first section that is not SPL metadata boilerplate (all-caps or "SPL ... data elements")
            name = next((t for t, _ in sections
                         if not t.lower().startswith(("spl listing", "spl product")) and not t.isupper()),
                        sections[0][0])
        sections = [(t, x) for t, x in sections
                    if not t.lower().startswith(("spl listing", "spl product"))]
        yield name, setid, sections


def build(parts: list[Path], out: Path) -> int:
    n = 0
    with open(out, "w", encoding="utf-8") as fo:
        fo.write("# DailyMed SPL drug labels\n\n"
                 "Source: NLM DailyMed public release (FDA SPL). One `#` section per product label.\n")
        for p in parts:
            with zipfile.ZipFile(p) as zf:
                for name, setid, sections in label_pages(zf):
                    fo.write(f"\n# {name}\n\n*Source: DailyMed SPL {setid}*\n")
                    for title, text in sections:
                        fo.write(f"\n## {title}\n\n{text}\n")
                    n += 1
    return n


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        sys.exit(2)
    out = Path(a[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"bundled {build([Path(x) for x in a[1:]], out)} labels -> {out}")
