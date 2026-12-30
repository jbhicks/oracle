# Oracle showcase — what the library can do

Oracle is a fully offline reference library + RAG assistant for the Z13
(Strix Halo): ~6,400 curated books and manuals, 127 bulk sources (Wikipedia,
WHO, iFixit, Zimgit, …), a 131k-context local LLM, US basemaps and routing —
all on local disks, no CDN, no cloud. Ask it anything and it answers from the
library with cited sources, at ~60–70 tok/s on the GPU.

## The numbers

| | |
|---|---|
| Curated books/manuals ([books.csv](../manifest/books.csv)) | 6,332 PDFs, 61 GB — agriculture, education, manuals, medical, radio, survival, repair, maps |
| Bulk sources ([sources.csv](../manifest/sources.csv)) | 127 ZIMs/datasets, 415 GB — Wikipedia (incl. medicine maxi), WHO, iFixit, Zimgit (knots, water, food, first aid), Project Gutenberg classes, eEWB, … |
| Corpus | 271 GB on the Ventoy USB NVMe (`~/oracle/corpus`) |
| Index | ~121 GB / ~36.3M chunks on the OS NVMe: 21.3M dense vectors (LanceDB + ANN index) for every content source, plus ~15M keyword-only chunks by design (`EMBED_POLICY`: 10.8M wiktionary entries, lead-section vectors for wikisource/wikipedia) — SQLite FTS5 covers all of them |
| Language model | `strixite/qwen4` — 35B MoE, 131,072 ctx, GPU, 1 slot, 60–70 tok/s |
| Embedder | `bge-small-en-v1.5` on GPU (llama-server, `:8091`) |
| Maps | Protomaps US basemap z0–z15 (13.5M tiles) + Valhalla car/bike/foot routing, served in the web UI at `/map` |

## Try it

```bash
# web UI (chat + sources + map):  http://127.0.0.1:8090
curl -s "http://127.0.0.1:8090/api/ask?q=How+do+I+set+up+a+Meshtastic+node%3F&k=5"

# Open WebUI front end:           http://127.0.0.1:8095
# Kiwix ZIM browser:              http://127.0.0.1:8085
# OpenAI-compatible endpoint:     http://127.0.0.1:8090/v1  (models, chat/completions)
```

Services: `oracle-web` (8090), `oracle-openwebui` (8095), `oracle-kiwix`
(8085), `strixite` (5300), `oracle-maps` (8096), `valhalla` (8002) — all
user systemd/Quadlet units; everything loopback except strixite (LAN).

## Sample answers (live spot-checks, 2026-12-30)

**"How do I set up a Meshtastic node with a LoRa antenna and flash the
firmware?"** — ranks the Meshtastic docs first (HELTEC MeshPocket specs,
Mesh Node, *Building Meshtastic Firmware*), synthesizes a node-selection +
flash guide with citations. *69.9 tok/s.*

**"CAWST rainwater harvesting first flush diverter"** — top hits are the CAWST
Rainwater Harvesting Trainer Manual (2011) chapters plus CCAT/appropedia
catchment design; the answer quotes the manual's first-flush appendix.
*66.4 tok/s.*

**"American practical navigator — longitude by lunar distances"** *(Bowditch
2024 spot-check)* — Vol I/II of NGA Pub. No. 9 rank 1–5 as `official`.
*67.8 tok/s.*

Every answer carries per-source provenance (`official` / `curated` /
`encyclopedic` / `community`), and ranking mildly favors official manuals
and curated references on near-ties.

## What landed recently (2026-12-30 batch)

- **NGA Bowditch 2024** (Pub. No. 9, Vols I+II, 1,365 pp) — sourced from a
  mirror of NGA's own PDFs after msi.nga.mil 503'd scripts *and* the browser;
  docinfo titles stamped; indexed and ranked.
- **CAWST WASH manuals ×8** — direct PDF URLs scraped from the Sanity CMS
  portal (HWTS planning + trainer manual, safe chlorination, FALI slow-sand
  filter, rainwater harvesting, latrine program design, faecal sludge
  management, water quality); 5 are the fr/es editions CAWST serves today.
- **Meshtastic docs** — ingest grew a Markdown reader (`extract.md_doc`);
  `oracle/meshdocs.py` bundles the project's 341 Docusaurus pages into one
  indexable corpus file. The same reader then carried:
- **DailyMed SPL** — `oracle/spldocs.py` unpacks the NLM/FDA SPL release zips
  (HL7 CDA XML, ~12k labels per 3.2 GB part) into text bundles; the full
  human release (12 OTC + 6 Rx parts) becomes ~500 MB of drug-label text the
  indexer reads like any other source.
- **US maps + routing** in the web UI (Protomaps + Valhalla; OSRM didn't fit
  this host).
- **ANN vector index** on the LanceDB table (latency/recall benchmarked),
  provenance-weighted ranking, code-review fix list.

## Offline-first & portable

Everything above works with the network unplugged: corpus on the Ventoy USB
NVMe, index + maps on the OS NVMe, models local. The Ventoy drive also
carries a self-contained payload (index + vectors + restore notes) so the
whole library rides along or restores onto a fresh machine — see
[RESTORE_LINUX.md](RESTORE_LINUX.md) and the deferred-items ledger in
[PLANNED.md](PLANNED.md).
