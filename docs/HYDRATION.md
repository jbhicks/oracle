# Hydrating Oracle (from public sources only)

This repository contains **only code, manifests, and scripts** — no corpus files, no model
weights, no SQLite/LanceDB index, and no secrets. Everything below is how to rebuild the
working system from public downloads.

## What lives where

| Data | Location (default Linux `ORACLE_HOME=~/oracle`) | Rebuilt from |
|---|---|---|
| ZIM archives + PDF books/guides | `$ORACLE_HOME/corpus/` | `manifest/sources.csv` and `manifest/books.csv` (public URLs) |
| Embedder GGUF (`bge-small-en-v1.5-f16.gguf`) | `$ORACLE_HOME/models/embed/` | HuggingFace (`CompendiumLabs/bge-small-en-v1.5-gguf`, URL in `oracle/config.py`); downloaded automatically |
| RAG index (`oracle.db` + `vectors/`) | `$ORACLE_HOME/index/` | Built locally by the indexer from the corpus (SQLite FTS5 + LanceDB) |
| Chat LLM weights | strixite (default) or your chosen server | `strixw` conversion (see below); the Lemonade GGUF fallback was retired 2026-12-31 |
| Kiwix binary tools | `$ORACLE_HOME/tools/` | Fetched by `./bootstrap.sh` / `bootstrap.ps1` |

## 1. Bootstrap (creates `$ORACLE_HOME`, venv, kiwix-tools)

Linux:
```bash
git clone https://github.com/jbhicks/oracle.git ~/oracle/repo
cd ~/oracle/repo
./bootstrap.sh
```
Windows (PowerShell):
```powershell
git clone https://github.com/jbhicks/oracle.git C:\Oracle\repo; cd C:\Oracle\repo
.\bootstrap.ps1
```
All data is written outside the repo, under `ORACLE_HOME` (override with `export ORACLE_HOME=/path`).

## 2. Hydrate the corpus (public ZIMs and PDFs)

`manifest/sources.csv` lists Kiwix ZIM archives (Wikipedia, StackExchange, medical and
field guides, etc.); `manifest/books.csv` lists ~6,300 openly licensed PDFs (archive.org,
OpenStax, WHO, FAO, MSF, government and university repositories). Only public domain or
openly licensed sources are listed.

```bash
scripts/download.sh -t 1            # Tier 1 "Essentials" first (-n previews, -t 2 / -t 3 add more)
scripts/status.sh                   # progress and free space
scripts/serve.sh                    # Kiwix on http://127.0.0.1:8085 (serve.sh / serve.ps1)
```

Windows equivalents: `scripts\download.ps1 -Tier 1`, `scripts\status.ps1`, `scripts\serve.ps1`.
Reserve roughly 270 GB+ for the full corpus and 100 GB+ for the built index on a local SSD
(SMB/USB exFAT storage works poorly for SQLite FTS5 and LanceDB page access).

## 3. Build the RAG index

The embedder GGUF (`bge-small-en-v1.5-f16.gguf`) downloads automatically on first use;
you also need `llama-server` (llama.cpp Vulkan/ROCm/CPU binary — put it on `PATH`, in
`$ORACLE_HOME/tools/llama.cpp`, or set `ORACLE_LLAMA_SERVER`).

```bash
scripts/index.sh -t 1               # index Tier 1; run again for later tiers as they download
```

This writes `$ORACLE_HOME/index/oracle.db` and `$ORACLE_HOME/index/vectors/`. Re-running
the indexer incrementally skips already-indexed files.

## 4. Chat model backend (two supported modes)

### Mode A — Lemonade (Windows path; retired on the Linux host 2026-12-31)

Was the Linux default until 2026-12-31. To use it: `ORACLE_LLM_BACKEND=lemonade`
with `ORACLE_LLM_URL=http://127.0.0.1:13305/api/v1`. The Linux install
(`lemonade.service`, `~/.local/lemonade`, the 34 GB Q4_K_M GGUF) was removed;
the config JSONs are kept in `$ORACLE_HOME/local/lemonade-config/`.

1. Install Lemonade **2026.50.5+** (`qwen4exp` support needed for Qwen4).
2. Install a llama.cpp backend and pull a model via its REST API:
   ```bash
   curl -s -X POST http://127.0.0.1:13305/v1/install \
     -H 'Content-Type: application/json' -d '{"recipe":"llamacpp","backend":"vulkan"}'

   curl -s -X POST http://127.0.0.1:13305/v1/pull \
     -H 'Content-Type: application/json' -d '{"model_name":"Qwen3.6-35B-A3B-GGUF","recipe":"llamacpp"}'
   ```
   Optional Qwen4 Uncensored GGUF (from `OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF`):
   ```bash
   curl -s -X POST http://127.0.0.1:13305/v1/pull \
     -H 'Content-Type: application/json' -d '{
       "model_name":"user.Qwen4-35B-A3B-Uncensored","recipe":"llamacpp",
       "source":"huggingface",
       "checkpoints":{
         "main":"OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF:Q4_K_M",
         "mmproj":"OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF:mmproj-Qwen4-35B-A3B-Uncensored-BF16.gguf"
       },"labels":["chat","vision"],"size":34.4}'
   ```
3. Load the model (`POST http://127.0.0.1:13305/api/v1/load` with `{"model_name": ...}`).
   Oracle never triggers implicit loads in default (`model=oracle`) mode.
4. Set `LLM_MODELS` in `oracle/config.py` to the `model_name` IDs you want listed in the
   Open WebUI / classic picker (picker "Auto" uses whatever Lemonade currently has loaded).

### Mode B — strixite or any plain OpenAI-compatible server (default)

These are the built-in `oracle/config.py` defaults since 2026-12-31
(`ORACLE_LLM_URL=http://127.0.0.1:5300/v1`, OpenAI backend); the env vars below
remain for other servers or explicit pinning:
```bash
export ORACLE_LLM_BACKEND=openai
export ORACLE_LLM_URL=http://127.0.0.1:5300/v1     # any /v1 base URL ending without /chat/completions
export ORACLE_LLM_CTX=131072                       # context budget for prompts
export ORACLE_LLM_KEY=                             # optional Bearer key if the server requires one
```
In this mode Oracle queries `GET $ORACLE_LLM_URL/models` and calls `POST $ORACLE_LLM_URL/chat/completions`
without calling Lemonade's `/load` or `/health` router endpoints. Only the `oracle` model ID is
advertised on `/v1/models` (one model per backend — no redundant picker entries).
Lemonade-specific API keys are never sent to non-Lemonade backends.

### Example: strixite on AMD Strix Halo (Ryzen AI Max+, 64 GB)

Weights for [strixite](https://github.com/shawnshekari/strixite) are converted from the
original safetensors checkpoint on a host with ~115 GB free for the source (or convert on a
server and copy the ~34 GB output back):

1. Download source checkpoint: `OpenUncensored/Qwen4-35B-A3B-Uncensored` (`hf download ... --local-dir SRC`).
   *Note (strixite v0.8.0 converter):* this checkpoint's shard files contain 156 extra `.B` / `.s`
   "refusal basis" metadata tensors that are not listed in `model.safetensors.index.json` and that the
   v0.8.0 converter's unknown-tensor check rejects. They are **not needed at inference** (the ablation
   edit is already baked into the BF16 weights). Removing those 156 keys from each shard's safetensors
   JSON header — padded with spaces to preserve header byte length — brings the shard headers in
   line with the index and lets conversion proceed.
2. Convert weights + vision tower + 4-bit n-gram table (run inside the `ghcr.io/shawnshekari/strixite` image):
   ```bash
   convert_qwen4exp --src SRC --out OUT/Qwen4.q5 --git local \
     --layout exp_gu=q5g128,exp_down=q5g128,default=q8g128 --vision
   convert_ngram_table --src SRC --out OUT/ngram-full --git local
   transcode_ngram_table --in OUT/ngram-full/ngram.table --out OUT/ngram-s4 --dtype s4 --git local
   ```
   Also place the checkpoint's `tokenizer-compat/` and `generation_config.json` under
   `/models/Qwen4-35B-A3B/` (default `--tokenizer` / `--generation-config` paths) and run with
   `--weights .../weights.strixw --ngram .../ngram-s4/ngram.table --vision on --capacity 131072
   --total-slots 1 --low-memory adapt`.
3. On a 64 GB Strix Halo with a desktop running, reduce the BIOS UMA carveout to 512 MiB and set
   kernel parameters (`amdgpu.gttsize` in MiB):
   `amdgpu.gttsize=63488 ttm.pages_limit=16252928 amd_iommu=off`
   GTT is system memory shared with the CPU — shrinking the fixed VRAM carveout increases system
   RAM available for weights and KV cache. strixite benchmarks on Strix Halo 64 GB (5-bit experts,
   ~1.3k–2.5k tok/s prefill, ~55–66 tok/s decode) outperformed llama.cpp Vulkan Q4_K_M at all tested
   depths from 1k to 121k tokens.

## 5. Web UI and verification

```bash
scripts/web.sh                      # Oracle UI + RAG API on http://127.0.0.1:8090
scripts/openwebui.sh                # Open WebUI on http://127.0.0.1:8095 (talks to oracle-web)
scripts/doctor.sh                   # service/model/disk checks
scripts/battery.sh                  # structure retrieval checks (CORE)
```
systemd user unit templates are in `deploy/systemd/` (`scripts/backup.sh` makes/restores small
state archives of configs, `local/` lists, and Open WebUI data — never corpus or weights).
