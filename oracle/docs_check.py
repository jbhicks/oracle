"""Check that every Markdown cross-reference in the repo resolves.

Scans ``*.md`` files for ``[label](target)`` links, skips external URLs, and
verifies that relative paths exist and that ``#anchors`` match a heading in the
target file (GitHub's slug rules, including duplicate-heading suffixes).

Run through ``scripts/checkdocs.sh`` / ``scripts/checkdocs.ps1``.
Exit code 1 when anything is broken, so it can gate a release.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)
INLINE_CODE = re.compile(r"`[^`\n]*`")
HEADING = re.compile(r"^#{1,6}\s+(.*)$")
EXTERNAL = ("http://", "https://", "mailto:", "ftp://")


def strip_code(text: str) -> str:
    """Drop fenced and inline code so links shown as examples are not checked."""
    return INLINE_CODE.sub("", FENCE.sub("", text))


def slug(heading: str) -> str:
    """GitHub-style anchor: lowercase, punctuation dropped, spaces to hyphens."""
    s = heading.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    return re.sub(r"\s+", "-", s)


def anchors(path: Path) -> set[str]:
    out: set[str] = set()
    seen: dict[str, int] = {}
    try:
        text = strip_code(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return out
    for line in text.splitlines():
        m = HEADING.match(line)
        if not m:
            continue
        base = slug(m.group(1))
        n = seen.get(base, 0)
        out.add(base if n == 0 else f"{base}-{n}")
        seen[base] = n + 1
    return out


def markdown_files(paths: list[Path], root: Path) -> list[Path]:
    files: list[Path] = []
    for p in paths or [root]:
        if p.is_dir():
            files.extend(sorted(p.rglob("*.md")))
        elif p.suffix.lower() == ".md" and p.exists():
            files.append(p)
    return sorted(set(files))


def check(paths: list[Path], root: Path) -> int:
    checked = broken = 0
    for md in markdown_files(paths, root):
        text = strip_code(md.read_text(encoding="utf-8", errors="replace"))
        for target in LINK.findall(text):
            if target.startswith(EXTERNAL):
                continue
            checked += 1
            rel, _, anchor = target.partition("#")
            dest = (md.parent / rel).resolve() if rel else md
            if not dest.exists():
                broken += 1
                print(f"BROKEN  {md.relative_to(root)}: {target}  (no such path: {dest})")
                continue
            if anchor and dest.suffix.lower() == ".md" and anchor not in anchors(dest):
                broken += 1
                print(f"BROKEN  {md.relative_to(root)}: {target}  (no such heading in {dest.name})")
    print(f"{checked} links checked, {broken} broken")
    return 1 if broken else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="oracle.docs_check",
        description="Verify that every Markdown cross-reference in the repo resolves.",
    )
    ap.add_argument("paths", nargs="*", help="files or directories (default: the whole repo)")
    ap.add_argument("--root", help="repo root (default: the checkout containing oracle/)")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    paths = [Path(p) for p in args.paths]
    return check(paths, root)


if __name__ == "__main__":
    sys.exit(main())
