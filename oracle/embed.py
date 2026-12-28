"""Local embeddings: bge-small-en-v1.5 via llama.cpp llama-server (GPU/Vulkan), CPU fallback via fastembed.

The server runs on 127.0.0.1:ORACLE_EMBED_PORT (8091). It is started on demand from, in order:
$ORACLE_LLAMA_SERVER, $ORACLE_HOME/tools/llama.cpp, llama-server on PATH, Lemonade's bundled llama.cpp.
Lemonade itself is never asked to load or download anything.
"""
from __future__ import annotations

import os
import shutil
import subprocess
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
        args = [str(exe), "-m", str(model), "--embedding", "--pooling", "cls", "-c", "4096", "-b", "4096",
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


class Embedder:
    def __init__(self, log=print):
        self.mode = "gpu-llama.cpp" if start_server(log) else "cpu-fastembed"
        self._fe = None
        if self.mode == "cpu-fastembed":
            from fastembed import TextEmbedding

            self._fe = TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=str(config.MODELS / "fastembed"))
            log("embedding on CPU (fastembed); much slower")
        self.pool = ThreadPoolExecutor(config.EMBED_PARALLEL)

    def _post(self, batch):
        cap = config.EMBED_MAX_CHARS
        for attempt in range(8):
            try:
                r = requests.post(f"{URL}/v1/embeddings", json={"input": batch, "model": config.EMBED_NAME}, timeout=300)
                if r.status_code == 400 and cap > 200:
                    # input longer than the model's 512-token window (dense text: numbers, tables). Shrink and retry.
                    cap = cap * 2 // 3
                    batch = [t[:cap] for t in batch]
                    continue
                r.raise_for_status()
                return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
            except requests.RequestException:
                if attempt == 7:
                    raise
                time.sleep(2 + attempt * 3)
                start_server()
        raise RuntimeError("embedding request kept failing")

    def embed(self, texts: list[str]) -> np.ndarray:
        texts = [t[: config.EMBED_MAX_CHARS] for t in texts]
        if not texts:
            return np.zeros((0, config.EMBED_DIM), dtype=np.float32)
        if self._fe is not None:
            return np.array(list(self._fe.embed(texts, batch_size=32)), dtype=np.float32)
        batches = [texts[i:i + config.EMBED_BATCH] for i in range(0, len(texts), config.EMBED_BATCH)]
        out = []
        for res in self.pool.map(self._post, batches):
            out.extend(res)
        v = np.array(out, dtype=np.float32)
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
        return v

    def query(self, q: str) -> np.ndarray:
        return self.embed([config.QUERY_PREFIX + q])[0]
