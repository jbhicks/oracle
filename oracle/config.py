"""Paths and tunables. Everything lives under ORACLE_HOME (C:\\Oracle on Windows, ~/oracle on Linux)."""
import os
import sys
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
HOME = Path(os.environ.get("ORACLE_HOME") or (r"C:\Oracle" if IS_WIN else Path.home() / "oracle"))
REPO = Path(__file__).resolve().parent.parent
CORPUS = HOME / "corpus"
REFERENCE = REPO / "reference"   # vetted critical numbers; indexed first, pinned in answers
INDEX = HOME / "index"
LOGS = HOME / "logs"
MODELS = HOME / "models"
DB_PATH = INDEX / "oracle.db"
LANCE_PATH = INDEX / "vectors"

# Chunking: about 500-800 tokens with 10-15% overlap. Tokens are estimated as chars/4.
CHUNK_TARGET_TOKENS = int(os.environ.get("ORACLE_CHUNK_TARGET", 560))
CHUNK_MAX_TOKENS = int(os.environ.get("ORACLE_CHUNK_MAX", 760))
CHUNK_OVERLAP = float(os.environ.get("ORACLE_CHUNK_OVERLAP", 0.12))
MIN_SECTION_TOKENS = 120   # smaller sections are merged into the next one
MIN_DOC_WORDS = 25         # skip stubs, redirects, asset pages

# Embedder: bge-small-en-v1.5 (384-d) served by llama.cpp's llama-server on the GPU (Vulkan),
# with a CPU fallback (fastembed, same model). Model window is 512 tokens; the title, heading
# and first ~300 tokens of each chunk are embedded, while the full chunk text goes to the keyword
# index. Truncate by TOKENS (EMBED_MAX_TOKENS), not characters alone: math/code text packs 500-780
# tokens into 1200 chars, and llama-server rejects >512-token inputs with HTTP 400 while cancelling
# sibling tasks in the same request. EMBED_MAX_CHARS is a cheap pre-trim before tokenizing and the
# adaptive starting cap when a local tokenizer.json is unavailable.
EMBED_MODEL_FILE = Path(os.environ.get("ORACLE_EMBED_GGUF", MODELS / "embed" / "bge-small-en-v1.5-f16.gguf"))
EMBED_MODEL_URL = "https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf/resolve/main/bge-small-en-v1.5-f16.gguf"
EMBED_NAME = "bge-small-en-v1.5"
EMBED_DIM = 384
EMBED_PORT = int(os.environ.get("ORACLE_EMBED_PORT", 8091))
EMBED_MAX_TOKENS = int(os.environ.get("ORACLE_EMBED_MAX_TOKENS", 300))
EMBED_MAX_CHARS = int(os.environ.get("ORACLE_EMBED_MAX_CHARS", 1200))
EMBED_BATCH = int(os.environ.get("ORACLE_EMBED_BATCH", 32))
EMBED_PARALLEL = int(os.environ.get("ORACLE_EMBED_PARALLEL", 8))
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

# ANN vector search (lancedb IVF_PQ index on the chunks table; built 2026-12-30,
# 4096 partitions / 96 sub-vectors / 8-bit, ~2.2 GB). nprobes = partitions scanned;
# refine_factor re-ranks that many x k candidates against the exact vectors, which
# recovers flat-scan recall exactly (measured recall@40 = 1.000 on the benchmark
# queries at 256/10, ~20 ms vs ~6 s for the flat scan). Ignored when no index
# exists. ORACLE_VECTOR_NPROBE / ORACLE_VECTOR_REFINE_FACTOR to tune.
VECTOR_NPROBE = int(os.environ.get("ORACLE_VECTOR_NPROBE", "256"))
VECTOR_REFINE_FACTOR = int(os.environ.get("ORACLE_VECTOR_REFINE_FACTOR", "10"))

# Per-source embedding policy. Everything is keyword-indexed unless skipped.
# vectors: all | lead | none | skip
#   lead = only the first chunk of each article is embedded (every chunk still goes into FTS)
#   none = keyword index only, no vectors
#   skip = do not index at all (the file stays on disk and remains browsable in kiwix)
EMBED_POLICY = {
    "wp-all-nopic": "skip",   # stays downloaded for kiwix; top-articles ZIM covers common topics in the index
    "wp-top-nopic": "lead",   # 878k articles: vector on the lead chunk, every chunk in the keyword index
    "wikisource": "lead",     # 858k primary texts: lead vector per text, all chunks keyword-indexed
    "wiktionary": "none",
}

# Source ids listed here are indexed first (ahead of the rest of the same-tier queue).
INDEX_FIRST = ["wikimed"]

# Chat model server (OpenAI-compatible). Default is strixite (the live Linux host's
# local model server, 127.0.0.1:5300). Lemonade is retired (legacy): set
# ORACLE_LLM_BACKEND=lemonade + ORACLE_LLM_URL to bring it back.
LLM_BASE_URL = os.environ.get("ORACLE_LLM_URL", "http://127.0.0.1:5300/v1")
LEMONADE_URL = LLM_BASE_URL  # legacy alias; prefer LLM_BASE_URL
LLM_IS_LEMONADE = os.environ.get("ORACLE_LLM_BACKEND", "openai") == "lemonade"
LLM_CTX_TOKENS = int(os.environ.get("ORACLE_LLM_CTX", 131072))

# Conversation history budget — ONE knob for both layers: the web page trims the
# thread client-side (MAXTURNS/MAXCHARS are injected from here at startup) and
# query._clean_history re-checks server-side for non-browser clients. The client
# value must stay <= the server value so the server never silently re-trims what
# the browser already sent.
HISTORY_MAX_TURNS = int(os.environ.get("ORACLE_HISTORY_MAX_TURNS", 12))
HISTORY_MAX_CHARS = int(os.environ.get("ORACLE_HISTORY_MAX_CHARS", 6000))

_LLM_KEY: dict = {}


def llm_headers() -> dict:
    """Authorization header for the chat backend, if it needs one.

    Lemonade keys (LEMONADE_API_KEY, $ORACLE_HOME/local/lemonade_api_key.txt) belong to
    Lemonade only and are never sent to another backend. Any backend accepts an explicit
    ORACLE_LLM_KEY. No key -> no header.
    """
    if not LLM_IS_LEMONADE:
        key = (os.environ.get("ORACLE_LLM_KEY") or "").strip()
        return {"Authorization": f"Bearer {key}"} if key else {}
    key = _LLM_KEY.get("v")
    if key is None:
        key = (os.environ.get("ORACLE_LLM_KEY") or os.environ.get("LEMONADE_API_KEY") or "").strip()
        if not key:
            try:
                p = HOME / "local" / "lemonade_api_key.txt"
                if p.exists():
                    key = p.read_text(encoding="utf-8").strip()
            except OSError:
                key = ""
        _LLM_KEY["v"] = key
    return {"Authorization": f"Bearer {key}"} if key else {}

# Local chat models the web UI can switch between: Lemonade model_name -> display label.
# An explicit pick loads that model (Lemonade keeps one LLM in memory at a time); no pick
# keeps the current behaviour of using whatever is already loaded.
LLM_MODELS = {
    "Qwen4-35B-A3B-Uncensored-Q4_K_M": "Qwen4 35B A3B Uncensored",
}
KIWIX_URL = os.environ.get("ORACLE_KIWIX_URL", "http://127.0.0.1:8085")
WEB_PORT = int(os.environ.get("ORACLE_WEB_PORT", 8090))

# Maps front (/map): Protomaps tile server (oracle-maps.service) + Valhalla routing
# engine (valhalla Quadlet). Both are optional; the page degrades gracefully when
# one of them is down (status LEDs in the masthead).
MAPS_URL = os.environ.get("ORACLE_MAPS_URL", "http://127.0.0.1:8096")
VALHALLA_URL = os.environ.get("ORACLE_VALHALLA_URL", "http://127.0.0.1:8002")


def ensure_dirs():
    for d in (INDEX, LOGS, MODELS / "embed"):
        d.mkdir(parents=True, exist_ok=True)
