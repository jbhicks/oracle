# Oracle: offline emergency AI + reference library

Oracle is a local, fully offline assistant and searchable reference library for
emergency situations: an AI that answers questions from a curated corpus of
medical, survival, repair, engineering and general references on one machine,
with citations, plus a browsable Kiwix library that works with no AI at all.

Nothing leaves the machine and nothing needs the internet at use time. The repo
holds **only** configuration, scripts, source manifests and documentation: no
corpus files, no model weights, no personal-use material. Everything downloaded
lives under `ORACLE_HOME` (`~/oracle` on Linux, `C:\Oracle` on Windows).

It is built for one laptop (an ASUS ROG Flow Z13 with a Ryzen AI Max+ 395,
64 GB unified memory) but the same repo runs unchanged on Windows and Linux.

![Oracle web UI, CLASSIC tab: Pip-Boy style terminal with the loaded model stats and a query box](docs/img/web-classic.png)

## Status

Working system, running on Linux (Omarchy/Hyprland): corpus downloaded and
indexed, web UI, Open WebUI front end, Kiwix library and the local model all
served on the loopback interface. The Windows scripts are maintained twins of
the Linux ones. See [docs/MACHINE_STATE.md](docs/MACHINE_STATE.md) for the
current machine baseline.

## Documentation map

| Doc | What it is |
|---|---|
| [docs/README.md](docs/README.md) | Index of every document in the repo |
| [docs/PLANNED.md](docs/PLANNED.md) | Sources not yet automated (maps, field guides, models) |
| [docs/MACHINE_STATE.md](docs/MACHINE_STATE.md) | Hardware/software/paths baseline of a working install |
| [docs/HYDRATION.md](docs/HYDRATION.md) | Where data, models and indexes come from — rebuild from this repo alone |
| [docs/RESTORE_LINUX.md](docs/RESTORE_LINUX.md) | Step-by-step runbook to rebuild on a fresh Linux install |
| [deploy/systemd/README.md](deploy/systemd/README.md) | systemd user units + the strixite Quadlet (web, Open WebUI, kiwix, indexer, inference server) |
| [reference/critical-numbers.md](reference/critical-numbers.md) | Vetted first-aid/water/dosage figures with primary-source URLs |
| [AGENTS.md](AGENTS.md) | Internal: working agreements for AI agents on this repo |
| [docs/AGENT_BOARD.md](docs/AGENT_BOARD.md) | Internal: agent task board and project log |

## How it works

| Layer | Choice |
|---|---|
| Inference server | [strixite](https://github.com/shawnshekari/strixite) podman Quadlet on Linux (OpenAI API on `:5300` (loopback + LAN)); [Lemonade](https://lemonade-server.ai) over llama.cpp on Windows |
| Chat model | Qwen4-35B-A3B-Uncensored (5-bit) served by strixite; the picker list is `LLM_MODELS` in `oracle/config.py` |
| Library reader | [Kiwix](https://kiwix.org) (`kiwix-serve`) over ZIM files: browsable with no AI |
| Retrieval (RAG) | `oracle/` Python package: SQLite FTS5 (BM25) + LanceDB vectors, fused with reciprocal-rank fusion |
| Embeddings | `bge-small-en-v1.5` (384-d) on the GPU via `llama-server --embedding`, CPU fallback through fastembed |
| Chat UI | Built-in web page on 8090, with embedded [Open WebUI](https://github.com/open-webui/open-webui) on 8095 |
| Fine-tuning | Not used: retrieval is citable, updatable and cheap |

The pipeline:

```
ZIM / PDF corpus
      │  extract (libzim for ZIM, PyMuPDF for PDF, with page numbers)
      ▼
  documents ── chunk by heading (~560 tokens target, 12% overlap)
      │
      ├──► SQLite FTS5 (BM25 keyword index)
      └──► bge-small embeddings ──► LanceDB (cosine vectors)

question ──► BM25 top 40 + vector top 40
      │
      ▼
  reciprocal-rank fusion (+ provenance weights, VERIFIED pins)
      │
      ▼
  top passages ──► chat model (strixite) ──► answer with [n] citations
```

Every answer cites its source and page. When no passage matches, Oracle says
"The library doesn't cover this." without calling the model.

## Quick start

Prerequisites: Python 3.12, git, and (recommended) `aria2c`. `bootstrap.sh`
installs what is missing with sudo on Debian/Ubuntu-style systems.

Linux (bash):

```bash
git clone https://github.com/jbhicks/oracle.git ~/oracle/repo
cd ~/oracle/repo
./bootstrap.sh                      # folders + aria2/python3/git + kiwix-tools
scripts/download.sh -t 1            # Essentials first; -n previews, -t 2/3 adds more
scripts/status.sh                  # progress, speed, free space
scripts/serve.sh                   # Kiwix library on http://127.0.0.1:8085
scripts/index.sh -t 1              # build the RAG index (starts the embedder on 8091)
scripts/ask.sh how do I make water safe to drink
scripts/web.sh                     # web UI on http://127.0.0.1:8090
```

Windows (PowerShell):

```powershell
git clone https://github.com/jbhicks/oracle.git C:\Oracle\repo; cd C:\Oracle\repo
.\bootstrap.ps1
.\scripts\download.ps1 -Tier 1
.\scripts\status.ps1
.\scripts\serve.ps1
.\scripts\index.ps1 -Tier 1
.\scripts\ask.ps1 how do I make water safe to drink
.\scripts\web.ps1
```

Every script exists twice (`scripts/*.sh` and `scripts/*.ps1`) with the same
flags and behavior. Paths come from `ORACLE_HOME`; nothing hard-codes `C:\`.

## ORACLE_HOME

All data lives under `ORACLE_HOME`, never inside the repo:

| OS | Default | Override |
|---|---|---|
| Linux | `~/oracle` | `export ORACLE_HOME=/srv/oracle` |
| Windows | `C:\Oracle` | `$env:ORACLE_HOME = 'D:\Oracle'` (or `bootstrap.ps1 -Persist`) |

```
$ORACLE_HOME/corpus/<category>/   downloaded ZIMs and PDFs (medical, survival, repair, ...)
$ORACLE_HOME/logs/               download.log, index.log, service logs
$ORACLE_HOME/models/             embedder GGUF (strixite weights: models/strix-infer/)
$ORACLE_HOME/index/              oracle.db (chunks + FTS5) and vectors/ (LanceDB)
$ORACLE_HOME/venv/               Python venv for oracle/
$ORACLE_HOME/tools/              portable kiwix-tools (and optional llama.cpp)
$ORACLE_HOME/local/              personal-use-only lists, extra sources (gitignored)
```

## Download tiers

`manifest/sources.csv` (Kiwix ZIMs) and `manifest/books.csv` (curated PDFs) are
the single source of truth; edit the CSV, not the scripts.

| Tier | Name | Rough size | Contents |
|---|---|---|---|
| 1 | Essentials | ~15 GB | Reference ZIMs and manuals |
| 2 | Core | +~125 GB | Core medical/engineering PDFs |
| 3 | Library | +~128 GB | ~6,000 public-domain/open books and manuals, more ZIMs |
| 4 | Archive | opt-in | Huge archives (e.g. Survivor Library, 205 GB) |

Downloads are resumable, check free space first (default floor: 100 GB), and
verify the SHA-256 published by the mirror. After a run,
`scripts/verify_books.sh -q` checks that PDFs open and quarantines
distribution-restricted manuals to `$ORACLE_HOME/local/quarantine/`.

## Using the library

```bash
scripts/index.sh -t 1                 # index Essentials once
scripts/index.sh -w 10 -b            # keep indexing new downloads in the background
scripts/index.sh -s                  # per-source progress, chunk counts, index size
scripts/ask.sh <question>             # cited answer in the terminal
scripts/web.sh                       # http://127.0.0.1:8090 (CHAT tab, RAG sources panel, CLASSIC tab)
```

Indexing is incremental and resumable: each source keeps a cursor, a killed run
resumes where it stopped, and files still downloading (`.aria2`/`.part`) are
skipped.

The web server also speaks the OpenAI API: `GET /v1/models` and
`POST /v1/chat/completions` (streaming or not), so any OpenAI-compatible client
can point at `http://127.0.0.1:8090/v1` with no key. Open WebUI on
`http://127.0.0.1:8095` is the ChatGPT-style front end; pick the `oracle` model.

`reference/critical-numbers.md` holds verified first-aid, water, dosage and
safety figures with their primary-source URLs and the date checked. Matching
questions get that section pinned first in the answer context. It is indexed
first, and can be re-indexed on its own with `scripts/index.sh -r`.

## Services and ports

| Port | Bind | Service |
|---|---|---|
| 5300 | `0.0.0.0` (loopback + LAN) | strixite inference server (OpenAI API; default on Linux; ufw LAN subnet rule, see deploy/systemd/README.md) |
| 13305 | `0.0.0.0` (LAN, no key by default) | Lemonade REST/OpenAI API — Windows path; retired on the Linux host (2026-12-31) |
| 8090 | `127.0.0.1` | Oracle web UI (`oracle.web`) |
| 8091 | `127.0.0.1` | Embedder (`llama-server --embedding`) |
| 8095 | `127.0.0.1` | Open WebUI |
| 8085 | `127.0.0.1` | kiwix-serve |

On Linux the long-running pieces are systemd **user** units in
`deploy/systemd/`; the inference server (strixite) is a Quadlet container unit
shipped alongside them, with an autostart wrapper and an oracle-web drop-in —
see [its README](deploy/systemd/README.md). The indexer is deliberately not
autostarted (it is heavy); start it by hand after login.

## Restore, move or rebuild

The full runbook is [docs/RESTORE_LINUX.md](docs/RESTORE_LINUX.md) and the
machine baseline is [docs/MACHINE_STATE.md](docs/MACHINE_STATE.md). Short
version:

```bash
git clone https://github.com/jbhicks/oracle.git ~/oracle/repo && cd ~/oracle/repo && ./bootstrap.sh
scripts/backup.sh --restore /path/to/oracle-state-....tar.gz   # small state: local lists, Open WebUI DB, model configs
scripts/index.sh -w 10 -b                                      # corpus from the manifests, index rebuilt
# user units + the strixite inference server (full install in deploy/systemd/README.md)
mkdir -p ~/.config/systemd/user ~/.config/containers/systemd
cp deploy/systemd/oracle-*.service deploy/systemd/strixite-autostart.service ~/.config/systemd/user/
cp -r deploy/systemd/oracle-web.service.d ~/.config/systemd/user/
cp deploy/systemd/strixite.container ~/.config/containers/systemd/
systemctl --user daemon-reload
systemctl --user enable --now strixite-autostart oracle-index oracle-kiwix oracle-web oracle-openwebui
sudo loginctl enable-linger "$USER"
scripts/doctor.sh --strict
```

The corpus re-downloads from the manifests; the chat weights are the `strixw`
conversion of the Qwen4 checkpoint (see [docs/HYDRATION.md](docs/HYDRATION.md))
and the embedder GGUF downloads on first use. `scripts/backup.sh` captures the
small non-git state; corpus, index and models are opt-in.

## Portability rules

- Paths come from `ORACLE_HOME`; scripts never hard-code `C:\`.
- Cross-platform tools only: strixite or Lemonade/llama.cpp, kiwix-serve, Python, aria2.
- WSL is not used. Windows runs natively; Linux is a native dual boot / install.
- The manifest is the single source of truth for both script families.
- Oracle web/OWUI/kiwix/embedder bind to `127.0.0.1`. The shipped strixite Quadlet
  publishes `:5300` on `0.0.0.0` for LAN use (owner-approved), restricted to the LAN
  subnet by ufw; Lemonade (the Windows path) can likewise use `13305` by subnet rule.

## Roadmap and considered ideas

Not yet implemented, kept here so the plan is visible:
voice in/out (whisper.cpp + Piper), map packs (Protomaps/OSM), and alternative
models for specific jobs (image-capable medical models, larger/smaller chat
models). See [docs/PLANNED.md](docs/PLANNED.md) for the source side of this.

## Repo layout

```
manifest/            sources.csv, books.csv: the source of truth for downloads
scripts/             every script twice: .sh (Linux) and .ps1 (Windows)
oracle/              RAG code: extract -> chunk -> embed -> store -> query -> web
reference/           vetted critical-numbers.md
docs/                project documentation (index in docs/README.md)
deploy/systemd/      user units for Linux autostart
openwebui-theme/     CSS/JS skin for the embedded Open WebUI
bootstrap.sh/.ps1    top-level entry points
requirements.txt     Python deps for oracle/ (installed into $ORACLE_HOME/venv)
```

## Legal and license

Only public-domain government works, openly licensed content (CC, Wikimedia)
and files publishers offer free are used. Hesperian guides are personal-use
copies kept in `$ORACLE_HOME/local` lists and are never committed or
redistributed. See [docs/PLANNED.md](docs/PLANNED.md) for the sourcing rules.

Code is licensed under [MIT](LICENSE); documentation and the reference material
are licensed under [CC BY 4.0](LICENSE-DOCS).

Medical and dosage answers are reference aids, not diagnosis. Follow local
officials in an emergency.
