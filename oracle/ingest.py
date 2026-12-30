"""Incremental, resumable indexer.

python -m oracle.ingest [--tier N] [--only ID] [--watch MINUTES] [--status]

Scans $ORACLE_HOME/corpus for complete .zim and .pdf files (skips files with an .aria2 sidecar), orders
them by manifest tier then size, and indexes each one: text -> heading-aware chunks -> SQLite FTS5 +
LanceDB vectors. Progress is committed per batch, so a killed job resumes where it stopped. New or
changed files are picked up on the next run (or automatically with --watch).
"""
from __future__ import annotations

import argparse
import csv
import ctypes
import os
import queue
import sys
import threading
import time
from pathlib import Path

from . import chunk, config, extract, provenance, reference
from .store import Store

LOG = None
NEXT = [0]  # next chunk id, owned by the main thread
_MANIFEST_CACHE: dict = {}
# Rows per writer job for whole-file (pdf/md) sources. One job per file means q/wq hold whole
# files: a 545k-chunk part is ~0.8 GB of float32 vectors, and several in the pipeline at once is
# what saturated RAM on 2026-12-30 (oomd then killed the desktop cgroup, server + indexer together).
# Bounded batches keep the pipeline at ~100 MB regardless of source size.
MD_BATCH = 16384


def _manifest_row(p: Path) -> dict:
    if not _MANIFEST_CACHE:
        _MANIFEST_CACHE.update(provenance.manifest_rows())
    return _MANIFEST_CACHE.get(p.name) or {}


def log(msg):
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}"
    print(line, flush=True)
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if config.IS_WIN:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def lock_alive(path: Path) -> bool:
    try:
        return pid_alive(int(path.read_text().strip()))
    except (OSError, ValueError):
        return False


def manifest():
    rows = {}
    for f in (config.REPO / "manifest" / "sources.csv", config.REPO / "manifest" / "books.csv",
              config.HOME / "local" / "extra_sources.csv"):
        if f.exists():
            with open(f, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    rows[Path(r["filename"]).name] = r
    return rows


def discover(max_tier: int):
    man = manifest()
    found = []
    for p in config.CORPUS.rglob("*"):
        if p.suffix.lower() not in (".zim", ".pdf", ".md") or not p.is_file():
            continue
        if Path(str(p) + ".aria2").exists() or Path(str(p) + ".part").exists():
            continue
        r = man.get(p.name)
        sid = r["id"] if r else p.stem
        tier = int(r["tier"]) if r else 9
        if tier <= max_tier:
            found.append((tier, p.stat().st_size, sid, p))
    if config.REFERENCE.exists():
        for p in sorted(config.REFERENCE.glob("*.md")):
            found.append((0, p.stat().st_size, reference.REF_SOURCE if p.name == reference.REF_FILE.name else p.stem, p))
    first = {s: n for n, s in enumerate(getattr(config, "INDEX_FIRST", []))}
    found.sort(key=lambda x: (0 if x[0] == 0 else 1, 0 if x[2] in first else 1, first.get(x[2], 0), x[0], x[1]))
    return found


def register(st: Store, sid, p: Path, tier):
    with st.lock:
        return _register(st, sid, p, tier)


def _clear_source(st: Store, sid):
    """Drop every chunk of one source (sqlite + FTS + lance vectors); True if any existed."""
    ids = [r[0] for r in st.db.execute("SELECT id FROM chunks WHERE source=?", (sid,))]
    if not ids:
        return False
    st.db.execute("INSERT INTO chunks_fts(chunks_fts, rowid, title, heading, text) "
                  "SELECT 'delete', id, title, heading, text FROM chunks WHERE source=?", (sid,))
    st.db.execute("DELETE FROM chunks WHERE source=?", (sid,))
    if st.tbl is not None:
        st.tbl.delete(f"id >= {min(ids)} AND id <= {max(ids)}")
    return True


def _register(st: Store, sid, p: Path, tier):
    s = p.stat()
    row = st.db.execute("SELECT size, mtime, status FROM sources WHERE id=?", (sid,)).fetchone()
    policy = config.EMBED_POLICY.get(sid, "all")
    kind = p.suffix.lower()[1:]
    man = _manifest_row(p)
    prov = provenance.classify(sid=sid, url=man.get("url") or "", license_=man.get("license") or "",
                               name=man.get("name") or "")
    if row and (row[0] != s.st_size or abs(row[1] - s.st_mtime) > 2):
        log(f"CHANGED {sid}: re-indexing")
        _clear_source(st, sid)
        st.db.execute("DELETE FROM sources WHERE id=?", (sid,))
        row = None
    elif row and row[2] == "pending" and _clear_source(st, sid):
        # Interrupted whole-file (pdf/md) source: batched commits can leave chunks behind while
        # the source is still 'pending' (the job was killed mid-embed). Clear them so the re-index
        # adds the full file exactly once instead of duplicating the committed batches.
        log(f"RESUME {sid}: cleared partial chunks, re-indexing")
        st.db.execute("DELETE FROM sources WHERE id=?", (sid,))
        row = None
    if policy == "skip":
        if not row:
            st.db.execute("INSERT INTO sources(id,file,size,mtime,tier,kind,status,cursor,policy,prov) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (sid, str(p), s.st_size, s.st_mtime, tier, kind, "skipped", 0, policy, prov))
            st.commit()
        elif row[2] != "skipped":
            st.set_source(sid, status="skipped", policy=policy)
            st.commit()
        return "skipped"
    if not row:
        st.db.execute("INSERT INTO sources(id,file,size,mtime,tier,kind,status,cursor,policy,prov) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (sid, str(p), s.st_size, s.st_mtime, tier, kind, "pending", 0, policy, prov))
        st.commit()
        return "pending"
    return row[2]


class Writer(threading.Thread):
    """Pipelined batch writer: one stage embeds ahead while this thread writes SQLite/LanceDB.

    Previously one thread embedded AND committed each batch serially, leaving the GPU idle during
    every SQLite/Lance commit. The embed stage runs one batch ahead; DB commits still happen in
    strict FIFO order on this thread (so per-source cursors stay monotonic and every committed
    `embedded=1` SQLite row has its vector written in the same transaction unit — preserving the
    Store startup cleanup invariant `id > max(sqlite id)`).
    """

    def __init__(self, st: Store, emb):
        super().__init__(daemon=True)
        self.st, self.emb = st, emb
        self.q = queue.Queue(maxsize=4)      # extracted jobs awaiting embedding
        self.wq = queue.Queue(maxsize=2)     # embedded jobs awaiting DB commit (bounded RAM)
        self.err = None

    def _fail(self, e):
        import traceback
        log(f"WRITER ERROR: {e!r}\n{traceback.format_exc()}")
        self.err = e

    def _embed_loop(self):
        try:
            while True:
                job = self.q.get()
                if job is None:
                    self.wq.put(None)
                    return
                rows, emb_idx, sid, update = job
                vecs = None
                if emb_idx and not self.err:
                    vecs = self.emb.embed([f"{rows[i][2]} | {rows[i][3]}\n{rows[i][6]}" for i in emb_idx])
                # Propagate embedded jobs (even after an embed error, push the sentinel so run() exits)
                while True:
                    try:
                        self.wq.put((rows, emb_idx, sid, update, vecs), timeout=2)
                        break
                    except queue.Full:
                        if self.err:
                            self.wq.put(None)
                            return
        except Exception as e:  # surface to main thread
            self._fail(e)
            try:
                self.wq.put(None, timeout=2)
            except queue.Full:
                pass

    def run(self):
        et = threading.Thread(target=self._embed_loop, daemon=True)
        et.start()
        try:
            while True:
                item = self.wq.get()
                if item is None:
                    break
                rows, emb_idx, sid, update, vecs = item
                if self.err:
                    continue  # drain remaining items while the error is surfaced
                try:
                    with self.st.lock:
                        if vecs is not None:
                            self.st.add_vectors([rows[i][0] for i in emb_idx], vecs)
                        if rows:
                            self.st.add_chunks(rows)
                        self.st.set_source(sid, **update)
                        self.st.commit()
                except Exception as e:  # surface to main thread
                    self._fail(e)
        finally:
            et.join(timeout=10)

    def put(self, job):
        while True:
            if self.err:
                raise self.err
            try:
                self.q.put(job, timeout=2)
                return
            except queue.Full:
                pass


def index_source(st: Store, writer: Writer, sid, p: Path, deadline):
    with st.lock:
        row = st.db.execute("SELECT cursor, n_docs, n_chunks, policy, kind FROM sources WHERE id=?", (sid,)).fetchone()
    cursor, n_docs, n_chunks, policy, kind = row
    next_id = NEXT[0]
    t0, done0 = time.time(), n_chunks

    def emb_indices(rows, firsts):
        if policy == "none":
            return []
        if policy == "lead":
            return firsts
        return list(range(len(rows)))

    if kind in ("pdf", "md"):
        doc = extract.md_doc(p) if kind == "md" else extract.pdf_doc(p)
        rows = [(next_id + i, sid, doc.title, h, doc.path, pg, t, 1 if policy != "none" else 0)
                for i, (h, pg, t) in enumerate(chunk.chunk_blocks(doc.blocks))]
        # Dispatch in bounded batches (MD_BATCH rows), never the whole file as one job — see
        # MD_BATCH above. "lead" embeds only the file's first chunk, so it rides the first batch.
        n = len(rows)
        seen = 0
        for i in range(0, n, MD_BATCH):
            batch = rows[i:i + MD_BATCH]
            ei = set(emb_indices(batch, [0] if i == 0 else []))
            batch = [r[:7] + (1 if k in ei else 0,) for k, r in enumerate(batch)]
            seen += len(batch)
            upd = dict(n_chunks=seen, n_docs=1)
            if i + MD_BATCH >= n:
                upd.update(status="done", cursor=1, total=1)
            writer.put((batch, sorted(ei), sid, upd))  # put() raises writer.err if the writer died
        NEXT[0] = next_id + n
        return n, True

    total = extract.zim_entry_count(p)
    writer.put(([], [], sid, dict(total=total, status="indexing")))
    rows, firsts, last_flush = [], [], time.time()
    i = cursor - 1
    for i, d in extract.iter_zim(p, cursor):
        if writer.err:
            raise writer.err
        if d is not None and sum(len(b[1]) for b in d.blocks) > config.MIN_DOC_WORDS * 5:
            chs = chunk.chunk_blocks(d.blocks)
            if chs:
                firsts.append(len(rows))
                for h, pg, t in chs:
                    rows.append((next_id, sid, d.title, h, d.path, pg, t, 0))
                    next_id += 1
                n_docs += 1
        if len(rows) >= 1024 or (rows and time.time() - last_flush > 60):
            ei = set(emb_indices(rows, firsts))
            rows = [r[:7] + (1 if k in ei else 0,) for k, r in enumerate(rows)]
            n_chunks += len(rows)
            writer.put((rows, sorted(ei), sid, dict(cursor=i + 1, n_docs=n_docs, n_chunks=n_chunks)))
            rate = (n_chunks - done0) / max(1e-6, time.time() - t0)
            pct = 100.0 * (i + 1) / max(1, total)
            eta = (time.time() - t0) / max(1e-9, (i + 1 - cursor) / max(1, total - cursor)) - (time.time() - t0)
            log(f"  {sid}: entry {i + 1}/{total} ({pct:.1f}%), docs {n_docs}, chunks {n_chunks}, {rate:.0f} chunks/s, source ETA {eta / 60:.0f} min")
            rows, firsts, last_flush = [], [], time.time()
            NEXT[0] = next_id
            if deadline and time.time() > deadline:
                return n_chunks, False
    ei = set(emb_indices(rows, firsts))
    rows = [r[:7] + (1 if k in ei else 0,) for k, r in enumerate(rows)]
    n_chunks += len(rows)
    writer.put((rows, sorted(ei), sid, dict(cursor=total, n_docs=n_docs, n_chunks=n_chunks, status="done")))
    NEXT[0] = next_id
    return n_chunks, True


def index_reference(st: Store, emb, sid, p: Path):
    """Index the vetted reference file: one chunk per '## ' section, whole section kept intact.

    Chunk ids are NEGATIVE (-1, -2, ...) so they can never collide with the ids the main ingest job hands out,
    and so this can safely run while that job is writing. Re-run automatically when the file changes.
    """
    status = register(st, sid, p, 0)
    if status == "done":
        return 0
    secs = reference.load(p)
    rows = [(-(i + 1), sid, reference.LABEL, s.title, s.anchor, None, reference.chunk_text(s), 1) for i, s in enumerate(secs)]
    vecs = emb.embed([f"{reference.LABEL} | {s.title}\n{s.body}" for s in secs]) if secs else None
    with st.lock:
        if vecs is not None:
            st.add_vectors([r[0] for r in rows], vecs)
        if rows:
            st.add_chunks(rows)
        st.set_source(sid, status="done", cursor=len(rows), total=len(rows), n_docs=len(rows), n_chunks=len(rows))
        st.commit()
    log(f"DONE {sid}: {len(rows)} sections from {p.name}")
    return len(rows)


def run_pass(st, writer, max_tier, only, deadline):
    did = 0
    for tier, size, sid, p in discover(max_tier):
        if config.EMBED_POLICY.get(sid) == "skip":
            register(st, sid, p, tier)
    for tier, size, sid, p in discover(max_tier):
        if only and sid != only:
            continue
        if p.suffix.lower() == ".md" and p.is_relative_to(config.REFERENCE):
            if index_reference(st, writer.emb, sid, p):
                did += 1
            continue
        status = register(st, sid, p, tier)
        if status in ("done", "skipped"):
            continue
        log(f"START {sid} (tier {tier}, {size / 1e9:.2f} GB, policy {config.EMBED_POLICY.get(sid, 'all')})")
        n, finished = index_source(st, writer, sid, p, deadline)
        did += 1
        log(f"{'DONE' if finished else 'PAUSED'} {sid}: {n} chunks")
        if not finished:
            break
    return did


def status():
    st = Store(readonly=True)
    rows, (n, emb) = st.stats()
    size = sum(f.stat().st_size for f in config.INDEX.rglob("*") if f.is_file()) / 1e9
    print(f"index: {n or 0} chunks, {emb or 0} embedded, {size:.2f} GB on disk at {config.INDEX}")
    for sid, tier, stt, cur, tot, docs, chs, pol in rows:
        prog = f"{cur}/{tot}" if tot else "-"
        print(f"  t{tier} {sid:28s} {stt:9s} {prog:>20s} docs={docs or 0:<8} chunks={chs or 0:<9} vectors={pol}")
    lock = config.LOGS / "index.lock"
    print("indexer running" if lock_alive(lock) else "indexer not running")


def main():
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", type=int, default=9)
    ap.add_argument("--only")
    ap.add_argument("--watch", type=float, default=0, help="rescan every N minutes until downloads stop and nothing is pending")
    ap.add_argument("--hours", type=float, default=0, help="stop after N hours (resumable)")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--ref", action="store_true",
                    help="index only reference/*.md and exit; safe to run while the main indexer is running")
    a = ap.parse_args()
    config.ensure_dirs()
    if a.status:
        return status()
    LOG = config.LOGS / "index.log"
    if a.ref:
        from .embed import Embedder

        st = Store(cleanup=False)  # never touch vectors the running indexer has not committed yet
        emb = Embedder(log)
        n = 0
        for tier, size, sid, p in discover(0):
            if p.suffix.lower() == ".md":
                n += index_reference(st, emb, sid, p)
        print(f"reference sections indexed: {n}")
        return
    lock = config.LOGS / "index.lock"
    if lock_alive(lock):
        print("indexer already running")
        return
    lock.write_text(str(os.getpid()))
    from .embed import Embedder

    try:
        st = Store()
        NEXT[0] = st.next_id()
        emb = Embedder(log)
        log(f"indexer start: ORACLE_HOME={config.HOME} tier<={a.tier} embedder={config.EMBED_NAME} ({emb.mode})")
        writer = Writer(st, emb)
        writer.start()
        deadline = time.time() + a.hours * 3600 if a.hours else None
        while True:
            did = run_pass(st, writer, a.tier, a.only, deadline)
            if deadline and time.time() > deadline:
                log("time limit reached; re-run to resume")
                break
            downloading = lock_alive(config.LOGS / "download.lock")
            if not a.watch or (did == 0 and not downloading):
                break
            if did == 0:
                time.sleep(a.watch * 60)
        writer.q.put(None)
        writer.join()
        if writer.err:
            raise writer.err
        log("indexer finished")
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
