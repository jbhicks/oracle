"""Index storage: SQLite (chunks + FTS5 BM25 keyword index + per-source progress) and LanceDB (vectors).

SQLite is the source of truth. Vectors are keyed by chunk id; on open, any vector with an id the SQLite
side never committed (a crash mid-batch) is deleted, which makes ingest safely resumable.
"""
from __future__ import annotations

import sqlite3
import sys
import threading
import time

import lancedb
import numpy as np
import pyarrow as pa

from . import config

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS sources(
  id TEXT PRIMARY KEY, file TEXT, size INTEGER, mtime REAL, tier INTEGER, kind TEXT,
  status TEXT, cursor INTEGER DEFAULT 0, total INTEGER, n_docs INTEGER DEFAULT 0,
  n_chunks INTEGER DEFAULT 0, policy TEXT, updated TEXT, prov TEXT);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, source TEXT, title TEXT, heading TEXT, path TEXT, page INTEGER,
  text TEXT, embedded INTEGER);
CREATE INDEX IF NOT EXISTS chunks_source ON chunks(source);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  title, heading, text, content='chunks', content_rowid='id', tokenize='porter unicode61');
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts_v USING fts5vocab('chunks_fts', 'row');
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


def release_pool_memory() -> None:
    """Return PyArrow's pooled temporary buffers (and glibc's free arenas) to the OS.

    Measured on 31M chunks: a single retrieve() leaves ~4.4 GB sitting in PyArrow's
    default memory pool inside the calling process (RSS 4,714 MB -> 281 MB once
    released, ~220 ms). Left unreleased it eats the machine's free-RAM margin and
    makes memory-guarding model servers refuse requests. Data returned by queries
    has already been materialised into Python objects, so this is safe. Never
    raises: a memory-release helper must not break a query.
    """
    try:
        pa.default_memory_pool().release_unused()
    except Exception:
        pass
    try:
        import sys
        if sys.platform.startswith("linux"):
            import ctypes
            ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


class Store:
    def __init__(self, readonly=False, cleanup=None):
        config.ensure_dirs()
        self.db = sqlite3.connect(config.DB_PATH, timeout=60, check_same_thread=False)
        # Writer-side serialization for the indexer: ingest.py's Writer thread, the main
        # indexer and the reference indexer hold this across multi-statement write
        # transactions. The web UI opens a read-only Store and never takes it.
        self.lock = threading.RLock()
        self.db.executescript(SCHEMA)
        # CREATE TABLE IF NOT EXISTS cannot extend an existing table: migrate in place
        if "prov" not in {r[1] for r in self.db.execute("PRAGMA table_info(sources)")}:
            self.db.execute("ALTER TABLE sources ADD COLUMN prov TEXT")
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('embedder', ?)", (config.EMBED_NAME,))
        self.db.commit()
        self.lance = lancedb.connect(str(config.LANCE_PATH))
        self.tbl = None
        self.has_vec_index = False
        if "chunks" in self.lance.table_names():
            self.tbl = self.lance.open_table("chunks")
            try:
                self.has_vec_index = bool(self.tbl.list_indices())
            except Exception:
                self.has_vec_index = False
            if cleanup is None:
                cleanup = not readonly
            if cleanup:
                top = self.db.execute("SELECT COALESCE(MAX(id),0) FROM chunks").fetchone()[0]
                self.tbl.delete(f"id > {top}")

    # ---------- write ----------
    def next_id(self) -> int:
        return self.db.execute("SELECT COALESCE(MAX(id),0) FROM chunks").fetchone()[0] + 1

    def add_chunks(self, rows):
        """rows: (id, source, title, heading, path, page, text, embedded). Not committed."""
        self.db.executemany("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)", rows)
        self.db.executemany("INSERT INTO chunks_fts(rowid,title,heading,text) VALUES(?,?,?,?)",
                            [(r[0], r[2], r[3], r[6]) for r in rows])

    def add_vectors(self, ids, vecs: np.ndarray):
        if len(ids) == 0:
            return
        data = pa.table({"id": pa.array(ids, pa.int64()),
                         "vector": pa.FixedSizeListArray.from_arrays(pa.array(vecs.astype(np.float32).ravel()), config.EMBED_DIM)})
        if self.tbl is None:
            self.tbl = self.lance.create_table("chunks", data)
        else:
            self.tbl.add(data)

    def set_source(self, sid, **kw):
        kw["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        cols = ",".join(f"{k}=?" for k in kw)
        self.db.execute(f"UPDATE sources SET {cols} WHERE id=?", (*kw.values(), sid))

    def commit(self):
        self.db.commit()

    # ---------- read ----------
    # Question-word / filler terms that otherwise dominate BM25 on short queries
    # like "best way to treat a burn" or "ways to build shelter in woods".
    FTS_STOP = {
        "the", "and", "for", "from", "with", "how", "what", "whats", "when", "which", "who",
        "why", "where", "best", "way", "ways", "thing", "things", "could", "would", "should",
        "does", "did", "doing", "can", "into", "about", "than", "then", "that", "this",
        "some", "any", "just", "very", "really", "tell", "please", "begin", "begins",
        "occur", "occurs", "occurring", "something", "anything",
    }

    def keyword(self, q: str, k=40):
        return fts_keyword(self.db, q, k)

    def vector(self, v: np.ndarray, k=40, nprobe: int | None = None,
               refine: int | None = None):
        """Cosine nearest neighbours.

        With an IVF index present (built via `python -m oracle.store --index`
        or one-off `create_index`), scans config.VECTOR_NPROBE partitions and
        re-ranks refine x k candidates against the exact vectors — measured
        recall@40 = 1.000 vs the flat scan at ~20 ms vs ~6 s on 21.3M vectors.
        Without an index this is the original flat cosine scan.
        """
        if self.tbl is None:
            return []
        s = self.tbl.search(v.astype(np.float32))
        s = s.distance_type("cosine") if hasattr(s, "distance_type") else s.metric("cosine")
        if self.has_vec_index:
            np_ = config.VECTOR_NPROBE if nprobe is None else nprobe
            rf = config.VECTOR_REFINE_FACTOR if refine is None else refine
            if np_ and hasattr(s, "nprobes"):
                s = s.nprobes(np_)
            if rf and rf > 1 and hasattr(s, "refine_factor"):
                s = s.refine_factor(rf)
        res = s.limit(k).to_list()
        return [(r["id"], 1.0 - r["_distance"]) for r in res]

    def get(self, ids):
        if not ids:
            return {}
        q = ",".join("?" * len(ids))
        rows = self.db.execute(f"SELECT id,source,title,heading,path,page,text FROM chunks WHERE id IN ({q})", list(ids))
        return {r[0]: dict(zip(("id", "source", "title", "heading", "path", "page", "text"), r)) for r in rows}

    def source_info(self, sid):
        r = self.db.execute("SELECT file,kind,prov FROM sources WHERE id=?", (sid,)).fetchone()
        return {"file": r[0], "kind": r[1], "prov": r[2]} if r else None

    def stats(self):
        rows = self.db.execute("SELECT id,tier,status,cursor,total,n_docs,n_chunks,policy FROM sources ORDER BY tier, size").fetchall()
        n = self.db.execute("SELECT COUNT(*), SUM(embedded) FROM chunks").fetchone()
        return rows, n


def compact_vectors() -> int:
    """Compact small lancedb fragments created by incremental indexing.

    Every indexing batch appends a fragment; lancedb warns once fragments get
    small and numerous ("Table has N small fragments... Run optimize() to
    compact fragments"). Pass explicit target_rows_per_fragment (default
    target can leave small fragments unmerged), and report active fragment
    stats via t.stats() (counting .lance files on disk overcounts because old
    versions are retained). Prunes versions older than 1 day; restart
    oracle-web afterward if it was running so it drops its old snapshot.
    The IVF vector index survives optimize(); rows appended after the index
    was built are still searched (flat-merged), but re-run --index after a
    large ingest. Run ONLY with the indexer stopped.
    """
    from datetime import timedelta
    t0 = time.time()
    st = Store(readonly=True, cleanup=False)
    if st.tbl is None:
        print("no lance 'chunks' table found", file=sys.stderr)
        return 2
    before = st.tbl.stats()["fragment_stats"]
    print(f"before: {before}", flush=True)
    print(f"compacting {st.tbl.name} fragments (takes a few minutes on large tables)...", flush=True)
    st.tbl.optimize(
        cleanup_older_than=timedelta(days=1),
        compaction_options={"target_rows_per_fragment": 262144, "num_threads": 4},
    )
    st.tbl.checkout_latest()
    release_pool_memory()
    after = st.tbl.stats()["fragment_stats"]
    print(f"optimize() finished in {time.time() - t0:.0f}s\nafter: {after}", flush=True)
    return 0


def build_vector_index() -> int:
    """Build (or rebuild) the IVF_PQ ANN index over the chunks vectors.

    Measured 2026-12-30 on 21.3M x 384-d vectors: 4096 partitions / 96
    sub-vectors / 8-bit PQ, 66 s build, ~2.2 GB. Search then runs
    nprobes(256) + refine_factor(10) (config.VECTOR_NPROBE /
    VECTOR_REFINE_FACTOR): recall@40 1.000 vs the flat scan, ~20 ms vs ~6 s.
    Idempotent (replaces any existing index). Re-run after large vector
    additions; rows appended since the build are flat-merged into results.
    """
    t0 = time.time()
    st = Store(readonly=True, cleanup=False)
    if st.tbl is None:
        print("no lance 'chunks' table found", file=sys.stderr)
        return 2
    print("building IVF_PQ cosine index (4096 partitions, 96 sub-vectors, 8-bit)...", flush=True)
    st.tbl.create_index(metric="cosine", index_type="IVF_PQ",
                        num_partitions=4096, num_sub_vectors=96, num_bits=8)
    release_pool_memory()
    print(f"done in {time.time() - t0:.0f}s: {st.tbl.list_indices()}", flush=True)
    return 0


def _cli(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Vector store maintenance")
    p.add_argument("--compact", action="store_true",
                   help="compact lancedb fragments (stop the indexer first)")
    p.add_argument("--index", action="store_true",
                   help="(re)build the IVF_PQ ANN index over the vectors")
    a = p.parse_args(argv)
    if a.compact:
        return compact_vectors()
    if a.index:
        return build_vector_index()
    p.print_help()
    return 2


# ---------- standalone keyword pass (used by Store and by parallel retrieval) ----------

_DF_CACHE: dict = {}
_DF_CAP = 2048


def _term_df(con, t: str) -> int:
    """Document frequency of a query term via the porter-stem vocab (max-df prefix = the stem)."""
    if t in _DF_CACHE:
        return _DF_CACHE[t]
    if len(t) < 4:
        df = 0            # too short for a meaningful stem; the caller's threshold drops nothing
    else:
        prefixes = sorted({t[:n] for n in range(4, len(t) + 1)}, key=len, reverse=True)
        try:
            rows = con.execute(
                f"SELECT term, doc FROM chunks_fts_v WHERE term IN ({','.join('?' * len(prefixes))})",
                prefixes).fetchall()
            df = max(rows, key=lambda r: r[1])[1] if rows else 0
        except Exception:
            df = 0
    if len(_DF_CACHE) >= _DF_CAP:
        _DF_CACHE.clear()
    _DF_CACHE[t] = df
    return df


def fts_keyword(con, q: str, k: int = 40, common_df: float = 0.05):
    """BM25 keyword pass with an ultra-common-term pre-filter.

    Measured on 10M+ chunks: terms above ~5% document frequency ('make' 21% = 2.2M postings,
    'water', 'household', 'build') dominate the posting scan while contributing only noise —
    and porter already stems 'makeshift' to 'make'. Dropping them keeps the anchors
    ('improvised' 3.4%, 'survival' 1.3%, 'drops' 3.2%) and cuts the pass several-fold.
    Returns [] when every term is ultra-common; the vector list carries such questions.
    """
    raw = [t for t in "".join(c if c.isalnum() else " " for c in q.lower()).split() if len(t) > 2]
    terms = [t for t in raw if t not in Store.FTS_STOP] or raw
    if not terms:
        return []
    try:
        total = max(1, con.execute("SELECT COALESCE(SUM(n_chunks),0) FROM sources").fetchone()[0])
        terms = [t for t in terms if _term_df(con, t) <= common_df * total]
    except Exception:
        pass                                   # vocab unavailable: run unfiltered as before
    if not terms:
        return []
    expr = " OR ".join(f'"{t}"' for t in terms[:16])
    return con.execute(
        "SELECT rowid, bm25(chunks_fts, 4.0, 2.0, 1.0) AS s FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY s LIMIT ?",
        (expr, k)).fetchall()


if __name__ == "__main__":
    sys.exit(_cli())
