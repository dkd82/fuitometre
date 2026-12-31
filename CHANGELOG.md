# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-31

### Changed

- Reports state the review mode (with or without Sas proposals) and how the sample was chosen (`importer --echantillon aleatoire|choisi|inconnu`), and flag a value annotated once but present elsewhere without annotation. `importer --sans-propositions` gives a blind review, recommended when the measured tool is the Sas.

### Security

- Workspace folders are created with mode 700 and the files written with mode 600 on Linux and macOS (on Windows they inherit the permissions of the parent folder, so keep the workspace under your own profile).
- `importer` and `annoter` warn when the workspace is in a OneDrive, Dropbox, iCloud, Google Drive or similar synchronized folder; `purger` states that it removes neither backups nor synchronized copies.
- The annotation server refuses any `Host` other than the loopback address with the right port, refuses foreign `Origin`s, and requires a random per-launch token (`#jeton=` in the printed address) on every API route.

## [0.1.2] - 2026-12-31

### Changed

- The French spaCy model moves to the optional `nlp` extra. A minimal install detects with rules only; the CLI warns and the report states the mode.

### Fixed

- Site: the sample report and benchmark pages carried an inline `<style>` blocked by the site's Content-Security-Policy (`style-src 'self'`); their styles are now external. Redirects behind the TLS proxy stay relative.

### Added

- Detection pack `finance`: account and RIB, BIC, contract, loan and client numbers, VAT number, contract dates.
- Detection packs `sante` and `juridique`; the data types of the chosen pack are offered in the annotation page even when none was detected.
- Site: English version (`/en/`), pilot assessment page priced on quote, public benchmark page with reproducible figures and caveats, hreflang and multilingual sitemap. `scripts/generer_pages_site.py` regenerates the sample report and the benchmark.
- Several annotators: `annoter --annotateur`, `accord` (word-level Cohen's kappa and entity F1), and `--reference NAME|union|intersection` for `rapport` and `exporter`. The report adds an agreement section and a limit when kappa is below 0.60.
- Connectors: `rapport --connecteur cmd:<command>` or `py:<module>:<function>` measures any masking tool with the same leak rule. Sas-only indicators are left out for external tools. Examples in `exemples/connecteurs/`.
- Optional local OCR for scanned PDFs: `importer --ocr` (extra `ocr`, Tesseract with French data). OCR documents are flagged in the manifest and the report.
- `annoter --hote` to listen on another interface inside a container, with a warning when it is not loopback.
- `Dockerfile.fuitometre` and a `docker` workflow that smoke-tests the image without network and pushes it to GHCR on release.
- `fuitometre[all]` extra.
- `fuitometre rapport --pdf`: PDF report with a validation block for the DPO (optional `reportlab`, `pip install "fuitometre[pdf]"`).
- `fuitometre rapport --dpia`: Markdown annex pre-filled for a data protection impact assessment, with explicit `[À COMPLÉTER]` fields.
- `fuitometre comparer`: compare two aggregated JSON reports over time, with a warning when the samples differ.
- Reports now carry the tool version, a SHA-256 fingerprint of the measured sample (no content) and prioritized recommendations, including a recommended sample size.

## [0.1.1] - 2026-12-30

### Added

- PyPI distribution metadata, console script `fuitometre` and GitHub trusted publishing workflow.
- Dependency on `fr-core-news-md` resolved from PyPI instead of a direct GitHub URL.

## [0.1.0] - 2026-12-30

Initial release of the local residual leak measurement tool.

### Added

- Canonical `fuitometre` package and CLI: `importer`, `annoter`, `exporter`, `rapport`, `purger` and `demo`.
- Local import of TXT, DOCX, text PDF and EML files, with scanned PDFs, empty files, unreadable files and unsupported formats reported explicitly.
- Local annotation page served on `127.0.0.1`, requiring full raw-text review before showing Sas proposals, with add, remove and retype actions.
- Strict review tracking: export and report refuse incomplete reviews unless `--partiel` is passed.
- JSONL export compatible with `python -m sas.banc --docs`.
- Aggregated HTML and JSON report for IT security and the DPO: leak rate, 95% Wilson confidence interval, results by data type and format, additional indicators and limitations, with no real values, file names or document identifiers.
- One-command fictitious demo and explicit purge command.
- Fictitious example corpus and sample report in `exemples/fuitometre/`.
- Static French showcase site in `site/` with Open Graph image, one-page annotator guide PDF and deployment configuration.
- Compatibility aliases for `python -m sas.mesure` and `sas.mesure.*`.
- French and English documentation, Apache-2.0 license and contribution files.

[Unreleased]: https://github.com/dkd82/fuitometre/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/dkd82/fuitometre/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/dkd82/fuitometre/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/dkd82/fuitometre/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/dkd82/fuitometre/releases/tag/v0.1.0
