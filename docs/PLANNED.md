# Planned sources (not yet automated)

Automated so far: everything in [manifest/sources.csv](../manifest/sources.csv)
(Kiwix ZIMs) and [manifest/books.csv](../manifest/books.csv) (curated
book/manual PDFs, see "Library" below).
[`scripts/download.ps1 -Tier 3`](../scripts/download.ps1) /
[`download.sh -t 3`](../scripts/download.sh) fetches both; `-Tier 4` adds the
huge opt-in archives.

## Still manual or deferred

| Item | Rough size | Why not automated yet |
|---|---|---|
| Protomaps US basemap z0-z15 | 17 GB | done 2026-12-29: `pmtiles extract` (go-pmtiles v1.31.2, `~/oracle-maintenance/bin`) from planet build `20261229.pmtiles` with a Natural Earth 10m USA border polygon; 13.5M tiles at `$ORACLE_HOME/maps/us.pmtiles` (symlink to the OS drive); served by `oracle-maps.service` on `127.0.0.1:8096` and wired into the web UI at `/map` (2026-12-30) |
| OSM US routing (Valhalla) | 20 GB tiles + 20 GB tar + 12 GB pbf | done 2026-12-30: OSRM full-US extract does not fit this 62 GB host (needs >70 GB RAM+swap; killed at the cgroup cap), so the US was built with Valhalla instead: geofabrik `us-latest.osm.pbf` → `valhalla_build_tiles` (car/bike/foot/pedestrian profiles, admins + timezones; no elevation). Tiles at `$ORACLE_HOME/maps/valhalla/` (symlink to the OS drive); served on `127.0.0.1:8002` by the `valhalla` Quadlet. Rebuilds from the pbf take ~90 min; keep the pbf for that. Both are exposed in the web UI at `/map`: same-origin tile and route proxies in `oracle/web.py`, MapLibre GL vendored in-repo (no CDN) |
| Survivor Library (`survivorlibrary`, Kiwix zimit) | 205 GB | in `sources.csv` as tier 4 (opt-in). Pre-1920s practical books; overlaps Gutenberg T/S/Q. Disk math recomputed 2026-12-30: corpus lives on Ventoy (466 GB, **72 GB free**, 119 GB of it stale USB-payload index copies) and the index on the OS drive (725 GB, **194 GB free**, 102 GB of it a stale pre-Dec-28 `Oracle/index` copy superseded by `linux-index`). The live index is ~121 GB for 36.3M chunks and grows only ~10-25 GB per big ZIM (ZIM photos/images don't become chunks). So the ZIM file itself is the constraint: 205 GB fits nowhere as-is; deleting the stale `Oracle/index` copy lifts the OS drive to ~296 GB free and makes it fit with ~75-90 GB left after index growth. Khan Academy (168 GB) fits the OS drive as-is but leaves ~26 GB; Gutenberg (206 GB) has the same problem as SL. The old ">= 250 GB stays free" rule is unreachable on the current layout on every drive — owner decision |
| Khan Academy (`khanacademy_en_all`) | 168 GB | mostly video; too big for the current disk budget |
| Gutenberg full English (`gutenberg_en_all`) | 206 GB | the useful LCC classes (Q R S T U V G H L C J K Z) are in the manifest instead |
| wikiHow | - | no longer published on download.kiwix.org |
| NLM DailyMed SPL bulk | ~58 GB of zips (18 parts) | done 2026-12-30: the zips are ~3.2 GB each because product photos dominate — not 5 GB total. `oracle/spldocs.py` reads each label's HL7 CDA XML (product name from `<subject>//name`, section title+text, SPL boilerplate dropped) and bundles ~12k labels into one `corpus/md/dailymed-*.md` (~28 MB of text per part); `scripts/dailymed_spl.sh\|.ps1` fetch+bundle+append books.csv rows (`dailymed-otcp1..12`, `dailymed-rxp1..6`, tier 3, medical, US gov public domain). Ingest reads the `.md` like any other source (same reader as Meshtastic) |
| Meshtastic docs | small | done 2026-12-30: ingest grew a Markdown reader (`extract.md_doc`; `.md` accepted by discover/index); `oracle/meshdocs.py` + `scripts/meshtastic_docs.sh\|.ps1` sparse-clone meshtastic/meshtastic and bundle its 341 Docusaurus pages into `corpus/md/meshtastic-docs.md` (1,461 chunks, books.csv `meshtastic-docs`, tier 2, provenance `curated`) |
| NGA Bowditch (Pub 9, current) | 0.2 GB | done 2026-12-30: the 2024 edition (Vol 1+II, 1,365 pp) is in `books.csv` as `bowditch-2024-vol1/vol2` (tier 2, indexed). msi.nga.mil 503s scripts *and* the real browser (portal under maintenance), so the files came from a mirror of NGA's own PDFs (sizes match the published 175 MB / 33 MB); docinfo titles stamped. The 1977 DTIC edition remains in `books.csv` |
| ARRL band chart | small | done 2026-12-29: the 11x8 color chart is a real PDF download (`Hambands4_Color_11x8_5.pdf`, 1.1 MB); in `books.csv` as `arrl-hambands-chart` |
| CAWST, WEDC, ATTRA, FAO field guides | about 3 GB | mostly done 2026-12-30: FEMA P-2064/P-2143/CPG-101/EFFAK, ARC *Responding to Emergencies*, and 4 ATTRA guides are in `books.csv`; CAWST HWTS 2011 + 4 FAO guides were already in. CAWST done 2026-12-30: the Sanity portal yields direct PDF URLs (`cdn.sanity.io/files/r8bm187e/production/<hash>.pdf`) scraped from each resource page — 8 core manuals (HWTS planning, trainer manual, safe chlorination, FALI slow-sand filter, rainwater harvesting, latrine program design, faecal sludge, water quality) are in `books.csv` as `cawst-*` (survival, tier 3; 5 are the fr/es editions CAWST serves today, docinfo titles stamped). WEDC deferred: wedc-knowledge.lboro.ac.uk is down (curl 000 on HTTP/1.1 and HTTP/2, real-browser navigation times out, Wayback rate-limited) and its one file we needed — CAWST HWTS 2011 EN — is already local; retry when the host returns. One ATTRA link (equipment-and-tools) still serves HTML |
| Hesperian books | - | personal-use only: kept in `$ORACLE_HOME/local/extra_sources.csv` (gitignored), never in the repo manifest |
| Models (GGUF) | 50 GB core | chat weights: `strixw` conversion for strixite (Linux default, `~/models/strix-infer/`); the Lemonade GGUF fallback was retired 2026-12-31 (re-download via Hugging Face if ever needed); embedder GGUF in `$ORACLE_HOME/models` |

## Library ([manifest/books.csv](../manifest/books.csv))

Same columns as [sources.csv](../manifest/sources.csv). `id` equals the file
stem (files land in `corpus/<category>/lib/<id>.pdf` under `ORACLE_HOME`), and
`sha256_url` may hold an inline `md5:<hex>`. Rules used to
build it, so it can be extended the same way:

- Only legitimately free material: public domain (US government, pre-1927), openly licensed
  (OpenStax, Connexions, CK-12, Kuphaldt), or free downloads posted by the publisher (WHO, MSF,
  ICRC, Organic Seed Alliance). archive.org items only when they are normal downloads (no
  borrow-only / lending items, no DRM). No shadow libraries.
- Military manuals: topic filter keeps medical, survival, engineering, construction, power,
  water, sanitation, maps, radio and similar; tactical/weapons manuals are left out. After a
  download run, [`scripts/verify_books.ps1 -Quarantine`](../scripts/verify_books.ps1)
  (`verify_books.sh -q`) moves anything
  whose first pages say "distribution authorized to ... only", "Distribution B-F", FOUO, etc.
  to `$ORACLE_HOME/local/quarantine/`, and flags PDFs that fail to open.
- Tier 2 = core references (WHO/MSF/ICRC, Army/Navy medical handbooks, NEETS, Lessons in
  Electric Circuits, key survival/engineering manuals) so they index early; tier 3 = bulk sets
  (USDA Farmers' Bulletins and Yearbooks, Navy NAVPERS training courses, Army/opentextbook
  manuals, OpenStax, pre-1927 trade books).
