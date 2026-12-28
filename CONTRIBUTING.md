# Contributing

Thanks for helping. Two kinds of contributions are welcome: corpus/index
fixes and code fixes.

## Before you start

- Read [README.md](README.md) for the architecture and
  [docs/README.md](docs/README.md) for the documentation map.
- The manifest is the single source of truth for downloads:
  `manifest/sources.csv` (ZIMs) and `manifest/books.csv` (PDFs). Edit the CSV,
  not the scripts.
- Every script exists twice, `scripts/*.sh` and `scripts/*.ps1`, with the same
  flags and behavior. A change to one is a change to both.
- Paths come from `ORACLE_HOME`; never hard-code `C:\` or `/home/...`.

## Code

1. Set up a working tree and a venv:
   ```bash
   git clone https://github.com/jbhicks/oracle.git
   cd oracle
   ./bootstrap.sh
   ```
2. Make the change, run the relevant script (`doctor`, `battery`, the
   indexer on a small tier, ...), and check both script variants where you
   touched them.
3. If you touched Markdown, run `scripts/checkdocs.sh` (or
   `scripts/checkdocs.ps1`): it verifies every relative link and `#anchor` in
   the docs still resolves.
4. Open a pull request. Describe what you tested and on which OS.

## Corpus

Only add sources that are legitimately free: public domain, openly licensed,
or free downloads posted by the publisher. No shadow libraries, no DRM, no
borrow-only items. Hesperian and other personal-use-only material must never
be committed; keep it in `$ORACLE_HOME/local/extra_sources.csv` (gitignored).
The rules and the tier scheme are in [docs/PLANNED.md](docs/PLANNED.md).

## License

By contributing you agree that your code is licensed under [MIT](LICENSE) and
your documentation under [CC BY 4.0](LICENSE-DOCS).
