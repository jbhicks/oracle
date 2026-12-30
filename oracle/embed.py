"""Local embeddings: bge-small-en-v1.5 via llama.cpp llama-server (GPU/Vulkan), CPU fallback via fastembed.

The server runs on 127.0.0.1:ORACLE_EMBED_PORT (8091). It is started on demand from, in order:
$ORACLE_LLAMA_SERVER, $ORACLE_HOME/tools/llama.cpp, llama-server on PATH, Lemonade's bundled llama.cpp.
Lemonade itself is never asked to load or download anything.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests

from . import config

URL = f"http://127.0.0.1:{config.EMBED_PORT}"


def _candidates():
    exe = "llama-server.exe" if config.IS_WIN else "llama-server"
    env = os.environ.get("ORACLE_LLAMA_SERVER")
    if env:
        yield Path(env)
    tools = config.HOME / "tools" / "llama.cpp"
    if tools.exists():
        yield from tools.rglob(exe)
    p = shutil.which("llama-server")
    if p:
        yield Path(p)
    lem = Path.home() / ".cache" / "lemonade" / "bin" / "llamacpp"
    for sub in ("vulkan", "rocm", "cpu"):
        if (lem / sub).exists():
            yield from (lem / sub).rglob(exe)
    # Lemonade on Linux keeps its llama.cpp build under ~/.local/lemonade/cache,
    # not ~/.cache/lemonade; include it so the embedder can use the GPU build.
    lem_local = Path.home() / ".local" / "lemonade" / "cache" / "bin" / "llamacpp"
    for sub in ("vulkan", "rocm", "cpu"):
        if (lem_local / sub).exists():
            yield from (lem_local / sub).rglob(exe)


def _alive() -> bool:
    try:
        return requests.get(f"{URL}/health", timeout=2).status_code == 200
    except requests.RequestException:
        return False


def ensure_model():
    f = config.EMBED_MODEL_FILE
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading embedding model to {f}")
        urllib.request.urlretrieve(config.EMBED_MODEL_URL, f)
    return f


def start_server(log=print) -> bool:
    if _alive():
        return True
    model = ensure_model()
    for exe in _candidates():
        if not exe.exists():
            continue
        # -c 8192 over 8 parallel slots = 1024 tokens of context per slot, comfortably above both our
        # token cap and bge's 512-token training window (avoids slot-boundary edge cases). Keep
        # -b/-ub 4096: larger ubatches destabilize this Vulkan build on non-causal embedding models.
        args = [str(exe), "-m", str(model), "--embedding", "--pooling", "cls", "-c", "8192", "-b", "4096",
                "-ub", "4096", "--parallel", "8", "-ngl", "99", "--host", "127.0.0.1", "--port", str(config.EMBED_PORT)]
        errlog = open(config.LOGS / "embed-server.log", "ab")
        flags = 0x08000000 if config.IS_WIN else 0  # CREATE_NO_WINDOW
        try:
            proc = subprocess.Popen(args, stdout=errlog, stderr=errlog, stdin=subprocess.DEVNULL, creationflags=flags,
                                    start_new_session=not config.IS_WIN)
        except OSError:
            continue
        deadline = time.time() + 90
        while time.time() < deadline and proc.poll() is None:
            time.sleep(1)
            if _alive():
                log(f"embedding server up: {exe} (pid {proc.pid})")
                return True
        if proc.poll() is None:
            proc.kill()
        log(f"embedding server failed to start: {exe} (exit {proc.poll()}); trying next")
    return False


def _load_tokenizer(max_tokens: int):
    """Load bge's tokenizer.json (shipped in fastembed's model cache) for exact token truncation.

    Returns None if tokenizers or tokenizer.json is unavailable; Embedder then falls back to a
    persistent adaptive character cap. Exact token truncation prevents inputs from ever exceeding
    the model's 512-token window (which makes llama-server return HTTP 400 AND cancel sibling tasks
    from other concurrent requests).
    """
    try:
        from tokenizers import Tokenizer
    except Exception:
        return None
    cands = []
    env = os.environ.get("ORACLE_EMBED_TOKENIZER")
    if env:
        cands.append(Path(env))
    cands.append(config.MODELS / "embed" / "tokenizer.json")
    fast = config.MODELS / "fastembed"
    if fast.exists():
        cands.extend(sorted(fast.glob("**/tokenizer.json")))
    for p in cands:
        try:
            if p.is_file():
                tk = Tokenizer.from_file(str(p))
                tk.enable_truncation(max_length=max_tokens)
                return tk
        except Exception:
            continue
    return None


class Embedder:
    def __init__(self, log=print):
        self.mode = "gpu-llama.cpp" if start_server(log) else "cpu-fastembed"
        self._fe = None
        if self.mode == "cpu-fastembed":
            from fastembed import TextEmbedding

            self._fe = TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=str(config.MODELS / "fastembed"))
            log("embedding on CPU (fastembed); much slower")
        self.pool = ThreadPoolExecutor(config.EMBED_PARALLEL)
        self._local = threading.local()     # per-thread keep-alive requests.Session
        self._tok_lock = threading.Lock()   # guards tokenizer truncation state + encode_batch
        self._cap_lock = threading.Lock()   # guards adaptive caps below
        self._max_tokens = max(64, config.EMBED_MAX_TOKENS)
        self._cap_chars = config.EMBED_MAX_CHARS
        self._tk = None
        if self._fe is None:
            self._tk = _load_tokenizer(self._max_tokens)
            if self._tk is None:
                log("embedding tokenizer.json not found; using adaptive character cap")

    def _session(self) -> requests.Session:
        s = getattr(self._local, "s", None)
        if s is None:
            s = requests.Session()
            self._local.s = s
        return s

    def _post(self, batch, is_tokens: bool = False):
        """Send one batch to llama-server and return its list of embedding vectors.

        Token batches arrive already truncated to <= max_tokens (sent as token-ID arrays, which
        llama-server embeds identically to text without re-tokenizing). On a 400 (e.g. a manually
        raised ORACLE_EMBED_MAX_TOKENS above 512), shrink the budget and PERSIST the smaller cap on
        the instance so later batches never repeat the failure — and never sleep on size errors.
        Transient errors use short bounded backoffs (worst case ~10s, not >100s multi-minute stalls).
        """
        s = self._session()
        last_err = None
        for attempt in range(6):
            if is_tokens:
                lim = self._max_tokens
                payload_in = [ids[:lim] for ids in batch]
            else:
                payload_in = [t[: self._cap_chars] for t in batch]
            try:
                r = s.post(f"{URL}/v1/embeddings", json={"input": payload_in, "model": config.EMBED_NAME},
                           timeout=(10, 120))
            except requests.RequestException as e:
                last_err = e
                if attempt >= 4:
                    raise
                time.sleep(1 + attempt * 1.5)
                if not _alive():
                    start_server()
                continue
            if r.status_code == 200:
                try:
                    return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
                except (ValueError, KeyError, TypeError) as e:
                    raise RuntimeError(f"malformed embeddings response: {r.text[:200]}") from e
            if r.status_code == 400:
                if is_tokens:
                    nxt = max(64, self._max_tokens * 2 // 3)
                    if nxt >= self._max_tokens:
                        raise RuntimeError(f"embeddings HTTP 400 at min token cap: {r.text[:300]}")
                    with self._cap_lock:
                        self._max_tokens = min(self._max_tokens, nxt)
                        if self._tk is not None:
                            with self._tok_lock:
                                self._tk.enable_truncation(max_length=self._max_tokens)
                else:
                    with self._cap_lock:
                        if self._cap_chars <= 200:
                            raise RuntimeError(f"embeddings HTTP 400 at min char cap: {r.text[:300]}")
                        self._cap_chars = max(200, self._cap_chars * 2 // 3)
                continue
            last_err = RuntimeError(f"embeddings HTTP {r.status_code}: {r.text[:300]}")
            if attempt >= 4:
                raise last_err
            time.sleep(1 + attempt * 1.5)
        raise last_err if last_err is not None else RuntimeError("embedding request kept failing")

    def embed(self, texts: list[str]) -> np.ndarray:
        texts = [t[: config.EMBED_MAX_CHARS] for t in texts]
        if not texts:
            return np.zeros((0, config.EMBED_DIM), dtype=np.float32)
        if self._fe is not None:
            v = np.array(list(self._fe.embed(texts, batch_size=32)), dtype=np.float32)
            return v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)
        if self._tk is not None:
            with self._tok_lock:
                ids = [e.ids for e in self._tk.encode_batch(texts)]
            items, is_tokens = ids, True
        else:
            items, is_tokens = texts, False
        batches = [items[i:i + config.EMBED_BATCH] for i in range(0, len(items), config.EMBED_BATCH)]
        out = []
        for res in self.pool.map(lambda b: self._post(b, is_tokens), batches):
            out.extend(res)
        v = np.array(out, dtype=np.float32)
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
        return v

    def query(self, q: str) -> np.ndarray:
        return self.embed([config.QUERY_PREFIX + q])[0]
