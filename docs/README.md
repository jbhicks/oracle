# Documentation

Index of every document in the repo. If a doc mentions a path that does not
resolve in a fresh clone, it is a runtime artifact: `$ORACLE_HOME/...` is
created by `bootstrap`/`download`, the chat weights are the `strixw`
conversion used by strixite (Linux default) or GGUFs pulled by Lemonade
(fallback), and `lemond.service` comes from the Lemonade package (see
"Pointers" below).

## Start here

| Doc | What it is |
|---|---|
| [../README.md](../README.md) | What Oracle is, architecture, quick start, tiers, services |
| [PLANNED.md](PLANNED.md) | Sources not yet automated (maps, field guides, models) and the sourcing rules |
| [HYDRATION.md](HYDRATION.md) | Rebuilding corpus, models and indexes from public sources (nothing binary in git) |
| [RESTORE_LINUX.md](RESTORE_LINUX.md) | Step-by-step runbook to rebuild on a fresh Linux install |
| [SHOWCASE.md](SHOWCASE.md) | What the library can do: numbers, sample answers, recent additions |
| [../deploy/systemd/README.md](../deploy/systemd/README.md) | systemd user units + the strixite Quadlet (web, Open WebUI, kiwix, indexer, inference server) |
| [../reference/critical-numbers.md](../reference/critical-numbers.md) | Vetted first-aid/water/dosage figures with primary-source URLs |

## Pointers

- **Repo paths** (`docs/...`, `scripts/...`, `oracle/...`, `deploy/...`,
  `manifest/...`, `reference/...`) resolve in a fresh clone.
- **Runtime paths** under `$ORACLE_HOME` (`corpus/`, `index/`, `models/`,
  `logs/`, `local/`, `venv/`, `tools/`) are created by
  `./bootstrap.sh` and `scripts/download.sh`, or restored with
  `scripts/backup.sh --restore`. See the ORACLE_HOME section of the
  [README](../README.md#oracle_home).
- **Model files** are not in the repo; the chat weights are the `strixw`
  conversion under `~/models/strix-infer/` (strixite, the Linux default) or
  GGUFs pulled by Lemonade (fallback), and the embedder GGUF is downloaded on
  demand into `$ORACLE_HOME/models/embed/`. See [HYDRATION.md](HYDRATION.md).
- **Lemonade files** (`config.json`, `recipe_options.json`,
  `user_models.json`, `lemond.service`) belong to the Lemonade fallback
  install, not this repo; `scripts/backup.sh` captures the config files.

## Keeping this index honest

When you add a document, add a row here. The docs use plain Markdown links;
there is no generated site, so the file paths are the site.
