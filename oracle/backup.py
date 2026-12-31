"""Portable Oracle state archive: backup, list, restore.

Usage:
    python -m oracle.backup [--output DIR] [--with-index] [--with-corpus] [--with-models]
    python -m oracle.backup --list FILE
    python -m oracle.backup --restore FILE [--target DIR]

The default archive is deliberately small: it holds state that is not in git and
not cheaply re-downloadable -- local/ personal lists, the Open WebUI data
directory, and the Lemonade JSON configs -- plus the strixite Quadlet/autostart
and oracle-web drop-in configs on Linux, and a RESTORE.txt manifest. The
corpus, index and model files are opt-in because they are large.
"""
from __future__ import annotations

import argparse
import io
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import config

# Known heavy/irrelevant artifacts under local/: restricted PDFs moved aside by
# verify_books, BIOS update packages, and browser debug screenshots.
EXCLUDE_NAMES = {"backups", ".DS_Store", "Thumbs.db", "__pycache__",
                 "quarantine", "asus", "browser-ask"}
EXCLUDE_SUFFIXES = (".log", ".tmp", ".partial", ".aria2", ".part", ".pyc",
                    ".exe", ".msi", ".zip", ".7z", ".iso", ".img", ".dll",
                    ".sys", ".gguf", ".zim", ".bin", ".cab")
SECRET_HINTS = ("key", "secret", "token")


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024.0


def _walk_size(path: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    total += (Path(root) / f).stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _filter(exclude_names: set[str], sensitive: bool):
    def filt(ti: tarfile.TarInfo):
        name = Path(ti.name).name
        if name in exclude_names:
            return None
        if name.endswith(EXCLUDE_SUFFIXES):
            return None
        if sensitive and any(h in name.lower() for h in SECRET_HINTS):
            return None
        return ti
    return filt


def _add(tar: tarfile.TarFile, path: Path, arcname: str,
         exclude_names: set[str] | None = None, sensitive: bool = False) -> None:
    if not path.exists():
        return
    tar.add(path, arcname=arcname, recursive=True,
            filter=_filter(exclude_names or EXCLUDE_NAMES, sensitive))


def _lemonade_config_dirs() -> list[Path]:
    # Lemonade was retired on the Linux host 2026-12-31; its config JSONs now
    # live under local/lemonade-config/ (captured by the local/ backup entry).
    # This only fires if a Lemonade install is ever reinstated.
    dirs = [Path.home() / ".config" / "lemonade"]
    if not config.IS_WIN:
        dirs.append(Path("/var/lib/lemonade"))
    return [d for d in dirs if d.is_dir()]


def _add_lemonade(tar: tarfile.TarFile) -> list[Path]:
    found: list[Path] = []
    for d in _lemonade_config_dirs():
        try:
            files = sorted(d.glob("*.json"))
        except OSError:
            continue
        for f in files:
            prefix = "lemonade-config" if d == Path.home() / ".config" / "lemonade" else "lemonade-config-system"
            try:
                tar.add(f, arcname=f"{prefix}/{f.name}")
                found.append(f)
            except OSError:
                continue
    return found


def _strixite_sources() -> list[tuple[Path, str]]:
    """(source file, archive-relative path under strixite-config/) for strixite + oracle-web wiring.

    The chat server on Linux is a podman Quadlet, not a package config, so without
    this a small state backup would not save the inference-server configuration.
    """
    home = Path.home()
    out: list[tuple[Path, str]] = []
    qdir = home / ".config" / "containers" / "systemd"
    if qdir.is_dir():
        for f in sorted(qdir.glob("strixite*.container")):
            out.append((f, f"strixite-config/containers-systemd/{f.name}"))
    udir = home / ".config" / "systemd" / "user"
    svc = udir / "strixite-autostart.service"
    if svc.is_file():
        out.append((svc, "strixite-config/user-systemd/strixite-autostart.service"))
    drop = udir / "oracle-web.service.d"
    if drop.is_dir():
        for f in sorted(drop.glob("*.conf")):
            out.append((f, f"strixite-config/oracle-web.service.d/{f.name}"))
    return out


def _add_strixite(tar: tarfile.TarFile) -> list[Path]:
    found: list[Path] = []
    for src, arc in _strixite_sources():
        try:
            tar.add(src, arcname=arc)
            found.append(src)
        except OSError:
            continue
    return found


def _commit() -> str:
    git = shutil.which("git")
    if not git:
        return "unknown (git not found)"
    try:
        r = subprocess.run([git, "-C", str(config.REPO), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _write_restore_txt(tar: tarfile.TarFile, included: list[str]) -> None:
    body = (
        "Oracle state archive\n"
        f"created: {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n"
        f"host: {platform.node()}\n"
        f"platform: {platform.platform()}\n"
        f"ORACLE_HOME: {config.HOME}\n"
        f"repo: {config.REPO} (commit {_commit()})\n"
        f"python: {sys.version.split()[0]}\n"
        f"models: {', '.join(config.LLM_MODELS) or '(none configured)'}\n"
        f"included: {', '.join(included) or '(nothing)'}\n"
        "\n"
        "Restore with: scripts/backup.sh --restore <this archive>\n"
        "The lemonade-config/ directory is not extracted to ORACLE_HOME by the\n"
        "restore command on purpose: copy its JSONs to the Lemonade config dir\n"
        "(~/.config/lemonade or /var/lib/lemonade).\n"
        "The strixite-config/ directory is likewise kept aside: copy\n"
        "containers-systemd/*.container to ~/.config/containers/systemd/, and\n"
        "user-systemd/* + oracle-web.service.d/ to ~/.config/systemd/user/.\n"
        "Then re-pull models, start the indexer, and run scripts/doctor.sh.\n"
    )
    data = body.encode("utf-8")
    ti = tarfile.TarInfo("RESTORE.txt")
    ti.size = len(data)
    ti.mtime = int(datetime.now(timezone.utc).timestamp())
    tar.addfile(ti, io.BytesIO(data))


def backup(args) -> int:
    outdir = Path(args.output).expanduser().resolve() if args.output else (config.HOME / "backups")
    outdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = outdir / f"oracle-state-{stamp}.tar.gz"

    included: list[str] = []
    large: list[str] = []
    if args.with_index:
        large.append(f"index ({_human(_walk_size(config.HOME / 'index'))})")
    if args.with_corpus:
        large.append(f"corpus ({_human(_walk_size(config.HOME / 'corpus'))})")
    if args.with_models:
        large.append(f"models ({_human(_walk_size(config.HOME / 'models'))})")
    if large:
        print("including large paths: " + ", ".join(large))
        print("this can take a long time; stop the indexer/downloader first if possible")

    with tarfile.open(archive, "w:gz", compresslevel=6) as tar:
        for path, arc, sensitive in (
            (config.HOME / "local", "local", True),
            (config.HOME / "openwebui" / "data", "openwebui/data", False),
        ):
            if path.exists():
                _add(tar, path, arc, sensitive=sensitive)
                included.append(arc)
        if args.with_models and (config.HOME / "models").exists():
            _add(tar, config.HOME / "models", "models")
            included.append("models")
        if args.with_index and (config.HOME / "index").exists():
            _add(tar, config.HOME / "index", "index")
            included.append("index")
        if args.with_corpus and (config.HOME / "corpus").exists():
            _add(tar, config.HOME / "corpus", "corpus")
            included.append("corpus")
        lem = _add_lemonade(tar)
        if lem:
            included.append("lemonade-config")
        stx = _add_strixite(tar)
        if stx:
            included.append("strixite-config")
        _write_restore_txt(tar, included)

    print(f"wrote {archive} ({_human(archive.stat().st_size)})")
    print("note: stop Open WebUI before a backup if you need a guaranteed-consistent chat DB")
    print("copy it off the machine, then restore with: "
          f"scripts/backup.sh --restore \"{archive}\"")
    return 0


def list_archive(file: str) -> int:
    p = Path(file).expanduser()
    if not p.is_file():
        print(f"not found: {p}", file=sys.stderr)
        return 2
    total = 0
    count = 0
    shown = 0
    with tarfile.open(p, "r:*") as tar:
        for m in tar:
            count += 1
            total += max(m.size, 0)
            if shown < 40:
                print(f"{_human(m.size):>10}  {m.name}")
                shown += 1
    print(f"\n{count} members, {_human(total)} uncompressed")
    return 0


def restore(file: str, target: str | None) -> int:
    p = Path(file).expanduser()
    if not p.is_file():
        print(f"not found: {p}", file=sys.stderr)
        return 2
    dest = Path(target).expanduser().resolve() if target else config.HOME
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(p, "r:*") as tar:
        members = tar.getmembers()
        lemon = [m for m in members if m.name.startswith(("lemonade-config/", "lemonade-config-system/"))]
        stx = [m for m in members if m.name.startswith("strixite-config/")]
        special = set(id(m) for m in lemon + stx)
        data = [m for m in members if id(m) not in special]
        try:
            tar.extractall(path=dest, members=data, filter="data")
        except TypeError:  # Python < 3.12
            tar.extractall(path=dest, members=data)
        # Keep server configs beside the restore, not in ORACLE_HOME, so they
        # cannot be mistaken for Oracle data. The operator copies them.
        try:
            tar.extractall(path=dest, members=lemon + stx, filter="data")
        except TypeError:
            tar.extractall(path=dest, members=lemon + stx)
    print(f"restored {len(data)} members to {dest}")
    if lemon:
        print(f"Lemonade configs are in {dest}/lemonade-config*; copy the JSONs to "
              "~/.config/lemonade or /var/lib/lemonade, then restart Lemonade.")
    if stx:
        print(f"strixite/oracle-web configs are in {dest}/strixite-config; copy:\n"
              "  containers-systemd/*.container -> ~/.config/containers/systemd/\n"
              "  user-systemd/* -> ~/.config/systemd/user/\n"
              "  oracle-web.service.d/ -> ~/.config/systemd/user/ (as oracle-web.service.d/)\n"
              "then run: systemctl --user daemon-reload && systemctl --user enable --now "
              "strixite-autostart.service && systemctl --user restart oracle-web.service")
    print("next: re-pull/re-download models and corpus as needed, start the indexer, "
          "then run scripts/doctor.sh")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Oracle state backup/restore")
    ap.add_argument("--output", help="directory for the archive (default: $ORACLE_HOME/backups)")
    ap.add_argument("--with-index", action="store_true", help="include the 100+ GB index")
    ap.add_argument("--with-corpus", action="store_true", help="include the 270+ GB corpus")
    ap.add_argument("--with-models", action="store_true", help="include $ORACLE_HOME/models")
    ap.add_argument("--list", metavar="FILE", help="list an archive")
    ap.add_argument("--restore", metavar="FILE", help="extract an archive")
    ap.add_argument("--target", help="restore target (default: $ORACLE_HOME)")
    args = ap.parse_args(argv)

    if args.list:
        return list_archive(args.list)
    if args.restore:
        return restore(args.restore, args.target)
    return backup(args)


if __name__ == "__main__":
    sys.exit(main())
