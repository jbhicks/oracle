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
| Survivor Library (`survivorlibrary`, Kiwix zimit) | 205 GB | in `sources.csv` as tier 4 (opt-in). Pre-1920s practical books; overlaps Gutenberg T/S/Q. Download only after Core indexing shows the real index size and >= 250 GB stays free |
| Khan Academy (`khanacademy_en_all`) | 168 GB | mostly video; too big for the current disk budget |
| Gutenberg full English (`gutenberg_en_all`) | 206 GB | the useful LCC classes (Q R S T U V G H L C J K Z) are in the manifest instead |
| wikiHow | - | no longer published on download.kiwix.org |
| NLM DailyMed SPL bulk | about 5 GB zipped XML | ingest reads ZIM/PDF only; MedlinePlus + NHS medicines ZIMs cover consumer drug info; no DailyMed ZIM on download.kiwix.org |
| Meshtastic docs | small | docs site is Markdown/HTML, not ZIM/PDF; build a ZIM with zimit or add a Markdown reader to ingest; no Meshtastic ZIM on download.kiwix.org |
| NGA Bowditch (Pub 9, current) | 0.2 GB | done 2026-12-30: the 2024 edition (Vol 1+II, 1,365 pp) is in `books.csv` as `bowditch-2024-vol1/vol2` (tier 2, indexed). msi.nga.mil 503s scripts *and* the real browser (portal under maintenance), so the files came from a mirror of NGA's own PDFs (sizes match the published 175 MB / 33 MB); docinfo titles stamped. The 1977 DTIC edition remains in `books.csv` |
| ARRL band chart | small | done 2026-12-29: the 11x8 color chart is a real PDF download (`Hambands4_Color_11x8_5.pdf`, 1.1 MB); in `books.csv` as `arrl-hambands-chart` |
| CAWST, WEDC, ATTRA, FAO field guides | about 3 GB | mostly done 2026-12-30: FEMA P-2064/P-2143/CPG-101/EFFAK, ARC *Responding to Emergencies*, and 4 ATTRA guides are in `books.csv`; CAWST HWTS 2011 + 4 FAO guides were already in. Remaining: CAWST sourcebooks and WEDC source documents sit behind JS portals (washresources.cawst.org / wedc-knowledge.lboro.ac.uk) with no stable direct PDF URLs; one ATTRA link (equipment-and-tools) serves HTML |
| Hesperian books | - | personal-use only: kept in `$ORACLE_HOME/local/extra_sources.csv` (gitignored), never in the repo manifest |
| Models (GGUF) | 50 GB core | chat weights: `strixw` conversion for strixite (Linux default, `~/models/strix-infer/`) or GGUF via Lemonade/Hugging Face (fallback); embedder GGUF in `$ORACLE_HOME/models` |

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
