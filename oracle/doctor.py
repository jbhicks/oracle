"""Post-install / post-restore health checks for Oracle.

Usage:
    python -m oracle.doctor [--json] [--strict] [--quick]

Exit status is 0 when no check FAILs. With --strict, warnings also fail.
This is deliberately read-only: it never starts a service or downloads anything.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import requests

from . import config

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"
INFO = "INFO"

RESULTS: list[dict] = []


def add(status: str, name: str, detail: str = "") -> None:
    RESULTS.append({"status": status, "name": name, "detail": detail})


def _get(url: str, timeout: float = 3.0):
    try:
        return requests.get(url, timeout=timeout)
    except requests.RequestException:
        return None


def _json(url: str, timeout: float = 3.0):
    r = _get(url, timeout)
    if r is None or r.status_code != 200:
        return None
    try:
        return r.json()
    except ValueError:
        return None


def check_home() -> None:
    if not config.HOME.exists():
        add(FAIL, "ORACLE_HOME", f"{config.HOME} does not exist")
        return
    add(PASS, "ORACLE_HOME", str(config.HOME))
    for name in ("corpus", "index", "models", "logs"):
        p = config.HOME / name
        if p.is_dir():
            add(INFO, f"dir {name}", str(p))
        else:
            add(WARN, f"dir {name}", f"missing: {p}")


def check_repo() -> None:
    if not config.REPO.is_dir():
        add(FAIL, "repo", f"{config.REPO} is missing")
        return
    required = ["oracle/config.py", "reference/critical-numbers.md",
                "manifest/sources.csv", "requirements.txt"]
    missing = [p for p in required if not (config.REPO / p).exists()]
    if missing:
        add(FAIL, "repo files", "missing: " + ", ".join(missing))
    else:
        add(PASS, "repo files", str(config.REPO))


def check_python() -> None:
    v = sys.version_info
    text = f"{v.major}.{v.minor}.{v.micro} ({sys.executable})"
    if v < (3, 10):
        add(FAIL, "python", text + " - need 3.10+")
    elif v < (3, 12):
        add(WARN, "python", text + " - 3.12 is the tested version")
    else:
        add(PASS, "python", text)
    venv = (config.HOME / "venv").resolve()
    try:
        in_venv = Path(sys.prefix).resolve() == venv
    except OSError:
        in_venv = False
    if in_venv:
        add(PASS, "venv", str(venv))
    else:
        add(WARN, "venv", f"not running from {venv}; use scripts/doctor.*")


def check_packages() -> None:
    core = {
        "libzim": "libzim",
        "fitz": "pymupdf",
        "lxml": "lxml",
        "lancedb": "lancedb",
        "pyarrow": "pyarrow",
        "numpy": "numpy",
        "requests": "requests",
    }
    missing = [pkg for mod, pkg in core.items() if importlib.util.find_spec(mod) is None]
    if missing:
        add(FAIL, "python packages", "missing: " + ", ".join(missing))
    else:
        add(PASS, "python packages", "core imports present")
    if importlib.util.find_spec("fastembed") is None:
        add(WARN, "fastembed", "CPU fallback embedder not installed")
    else:
        add(INFO, "fastembed", "CPU fallback available")


def check_index() -> None:
    db = config.DB_PATH
    if not db.exists():
        add(FAIL, "index db", f"missing: {db}")
    else:
        try:
            con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
            try:
                chunks = con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
                sources = con.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
                fts = con.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE name='chunks_fts'"
                ).fetchone()[0]
            finally:
                con.close()
            if chunks <= 0:
                add(FAIL, "index db", f"{db} has 0 chunks")
            else:
                add(PASS, "index db", f"{chunks:,} chunks / {sources:,} sources")
            if fts:
                add(INFO, "index fts", "chunks_fts present")
            else:
                add(WARN, "index fts", "chunks_fts missing")
        except sqlite3.Error as e:
            add(WARN, "index db", f"could not read {db}: {e}")
    lance = config.LANCE_PATH
    if lance.is_dir() and any(lance.iterdir()):
        add(PASS, "vectors", str(lance))
    else:
        add(WARN, "vectors", f"missing or empty: {lance}")


def check_reference() -> None:
    ref = config.REFERENCE / "critical-numbers.md"
    if not ref.exists():
        add(FAIL, "reference", f"missing: {ref}")
        return
    try:
        sections = sum(1 for line in ref.read_text(encoding="utf-8").splitlines()
                       if line.startswith("## "))
    except OSError as e:
        add(FAIL, "reference", str(e))
        return
    if sections == 0:
        add(FAIL, "reference", f"no '## ' sections in {ref}")
    elif sections < 13:
        add(WARN, "reference", f"{sections} sections (baseline was 13)")
    else:
        add(PASS, "reference", f"{sections} sections")


def check_disk() -> None:
    try:
        usage = shutil.disk_usage(config.HOME)
    except OSError as e:
        add(FAIL, "disk", str(e))
        return
    free_gb = usage.free / (1024 ** 3)
    text = f"{free_gb:.1f} GB free of {usage.total / (1024 ** 3):.1f} GB"
    if free_gb < 100:
        add(FAIL, "disk floor", text + " - project rule is 100 GB minimum")
    elif free_gb < 150:
        add(WARN, "disk floor", text + " - getting tight")
    else:
        add(PASS, "disk floor", text)


def check_llm() -> None:
    base = config.LLM_BASE_URL.rstrip("/")
    if not config.LLM_IS_LEMONADE:
        models = _json(base + "/models")
        data = (models or {}).get("data", []) if isinstance(models, dict) else []
        ids = sorted(m.get("id") for m in data if isinstance(m, dict) and m.get("id"))
        if not ids:
            add(FAIL, "llm server", f"no models from {base}/models")
            return
        add(PASS, "llm server", ", ".join(ids))
        return
    health = _json(base + "/health")
    if health is None:
        # Lemonade is not answering. The live Linux host serves through
        # strixite (OpenAI-compatible, 127.0.0.1:5300); probe it so a bare
        # doctor run reports the truth instead of failing on the wrong server.
        strix = _json("http://127.0.0.1:5300/v1/models")
        ids = (strix or {}).get("data", []) if isinstance(strix, dict) else []
        ids = sorted(m.get("id") for m in ids if isinstance(m, dict) and m.get("id"))
        if ids:
            add(PASS, "llm server",
                f"strixite at http://127.0.0.1:5300/v1 ({', '.join(ids)}); "
                "Lemonade is down — set ORACLE_LLM_BACKEND=openai and "
                "ORACLE_LLM_URL=http://127.0.0.1:5300/v1 to make it the default")
        else:
            add(FAIL, "lemonade", f"no 200 from {base}/health")
        return
    add(PASS, "lemonade", f"version {health.get('version', '?')}")

    models = _json(base + "/models")
    data = (models or {}).get("data", []) if isinstance(models, dict) else []
    by_id = {m.get("id"): m for m in data if isinstance(m, dict)}
    if not by_id:
        add(FAIL, "lemonade models", "no models returned")
    else:
        add(INFO, "lemonade models", ", ".join(sorted(by_id)))

    if not config.LLM_MODELS:
        add(FAIL, "LLM_MODELS", "oracle/config.py has no local models")
    for name in config.LLM_MODELS:
        m = by_id.get(name) or by_id.get("builtin." + name) or by_id.get("user." + name)
        if m is None:
            add(FAIL, f"model {name}", "not installed in Lemonade")
        elif not m.get("downloaded", False):
            add(FAIL, f"model {name}", "registered but not downloaded")
        else:
            add(PASS, f"model {name}", f"{m.get('size', '?')} GB")

    loaded = health.get("model_loaded") or ""
    if loaded:
        add(INFO, "loaded model", loaded)
        if loaded not in config.LLM_MODELS:
            add(WARN, "loaded model", f"{loaded} is not in the Oracle picker")
        elif loaded.startswith("Qwen4"):
            add(INFO, "loaded model",
                "Qwen4 uncensored: deep gate passed 2026-12-06 (18/18 structure, 18/18 LLM)")
    else:
        add(INFO, "loaded model", "none; the next request will load one")

    if "Qwen4-35B-A3B-Uncensored" in by_id:
        add(INFO, "Qwen4 uncensored",
            "installed and in the Oracle picker; deep gate passed 2026-12-06")


def check_embedder() -> None:
    url = f"http://127.0.0.1:{config.EMBED_PORT}/health"
    r = _get(url)
    if r is not None and r.status_code == 200:
        add(PASS, "embedder", f"{url} -> 200")
    else:
        add(WARN, "embedder",
            f"{url} not reachable; CPU fastembed fallback may be used")


def check_web() -> None:
    url = f"http://127.0.0.1:{config.WEB_PORT}/api/llm-stats"
    stats = _json(url)
    if stats is None:
        add(FAIL, "Oracle web", f"no 200 from {url}")
    else:
        add(PASS, "Oracle web", f"{config.WEB_PORT} model={stats.get('model')} state={stats.get('state')}")


def check_optional_http() -> None:
    ow = os.environ.get("ORACLE_OPENWEBUI_URL", "http://127.0.0.1:8095")
    r = _get(ow)
    if r is not None and r.status_code < 400:
        add(PASS, "Open WebUI", f"{ow} -> 200")
    else:
        add(WARN, "Open WebUI", f"{ow} not reachable (optional front end)")
    r = _get(config.KIWIX_URL)
    if r is not None and r.status_code < 400:
        add(PASS, "kiwix", f"{config.KIWIX_URL} -> 200")
    else:
        add(WARN, "kiwix", f"{config.KIWIX_URL} not reachable (library browser)")


def check_corpus(quick: bool) -> None:
    if quick:
        add(INFO, "corpus", "skipped (--quick)")
        return
    corpus = config.HOME / "corpus"
    if not corpus.is_dir():
        add(WARN, "corpus", f"missing: {corpus}")
        return
    rows: list[dict] = []
    for rel in ("manifest/sources.csv", "manifest/books.csv", "local/extra_sources.csv"):
        p = (config.REPO / rel) if rel.startswith("manifest/") else (config.HOME / rel)
        if not p.exists():
            continue
        try:
            with p.open(newline="", encoding="utf-8") as fh:
                rows.extend(dict(r) for r in csv.DictReader(fh))
        except (OSError, csv.Error) as e:
            add(WARN, f"corpus manifest {rel}", str(e))
    expected = [r for r in rows if r.get("filename") and r.get("category")]
    present = 0
    for r in expected:
        f = corpus / str(r["category"]) / str(r["filename"])
        if f.is_file() and not f.with_name(f.name + ".aria2").exists():
            present += 1
    if not expected:
        add(WARN, "corpus", "no manifest rows with filename/category")
    elif present == 0:
        add(WARN, "corpus", f"0 of {len(expected)} manifest files present")
    elif present < len(expected):
        add(INFO, "corpus", f"{present:,} of {len(expected):,} manifest files present")
    else:
        add(PASS, "corpus", f"{present:,} of {len(expected):,} manifest files present")


def check_git() -> None:
    git = shutil.which("git")
    if not git:
        add(WARN, "git", "git not on PATH")
        return
    try:
        head = subprocess.run([git, "-C", str(config.REPO), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=5)
        if head.returncode != 0:
            add(WARN, "git", head.stderr.strip() or "not a git checkout")
            return
        dirty = subprocess.run([git, "-C", str(config.REPO), "status", "--porcelain"],
                               capture_output=True, text=True, timeout=5)
        commit = head.stdout.strip()
        if dirty.stdout.strip():
            add(WARN, "git", f"{commit}; working tree has uncommitted changes")
        else:
            add(PASS, "git", commit)
    except (OSError, subprocess.SubprocessError) as e:
        add(WARN, "git", str(e))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Oracle post-install/post-restore health check")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--strict", action="store_true", help="warnings also fail")
    ap.add_argument("--quick", action="store_true", help="skip the corpus manifest scan")
    args = ap.parse_args(argv)

    for fn in (check_home, check_repo, check_python, check_packages, check_index,
               check_reference, check_disk, check_llm, check_embedder,
               check_web, check_optional_http, check_git):
        try:
            fn()
        except Exception as e:  # a check must not take the whole doctor down
            add(FAIL, getattr(fn, "__name__", "check"), f"crashed: {e}")
    try:
        check_corpus(args.quick)
    except Exception as e:
        add(WARN, "corpus", f"scan failed: {e}")

    counts = {s: sum(1 for r in RESULTS if r["status"] == s) for s in (PASS, WARN, FAIL, INFO)}
    failed = counts[FAIL] > 0 or (args.strict and counts[WARN] > 0)

    if args.json:
        print(json.dumps({"ok": not failed, "counts": counts, "results": RESULTS}, indent=2))
    else:
        for r in RESULTS:
            line = f"[{r['status']}] {r['name']}"
            if r["detail"]:
                line += f" - {r['detail']}"
            print(line)
        print(f"\nsummary: {counts[PASS]} pass, {counts[WARN]} warn, "
              f"{counts[FAIL]} fail, {counts[INFO]} info")
        print("result: " + ("FAIL" if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
