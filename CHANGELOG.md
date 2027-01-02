# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2027-01-02

### Added

- `fuites` command: a local list of the values a masking tool left readable, for the technician. It accepts `--connecteur` like `rapport` and applies exactly the same leak rule (one shared function, a test checks the totals). Each leak gives its type, value, short context and document, and a cause only when it can be shown (no rule covers the value, partial detection, word added elsewhere, other written form), otherwise "to examine". Similar cases are grouped with a generic track (dictionary, pattern or setting); the tool is never modified. The file contains real values: it stays in `donnees/fuites/`, starts with a visible warning, is never read by the report and is removed by `purger`. The console and the logs show counters only.

### Security

- A Python connector (`py:module:function`) that raised an exception, or whose module failed to load, could show the message of that exception, which may quote a document, in the console of `rapport` (and of the new `fuites` command). This defect was present up to 0.2.1. The exception is now replaced by an error that only names the function and the type of the error, with no original message or trace. The command returns code 2 and renames the previous report or list (`-ANCIEN-`). Other unexpected errors of these two commands now show only the type of the error.

### Changed

- After a correction, the method is now: (a) same sample to check that the known leaks are fixed, (b) a new sample never used to correct, to estimate the new rate. Recommendations say so, and `comparer` states what each case allows to conclude; a better result on the same sample is never presented as a general proof.
- `comparer` no longer takes different fingerprints as proof of a new sample (adding or removing a document, or correcting an annotation, also changes the fingerprint): by default the result reads "different samples, overlap unknown" and is never a general proof. New option `--nouvel-echantillon`: the user declares that no document served to correct the tool; the result states it is a declaration not checked by the tool, and the option is refused when the fingerprints are identical.
- The `fuites` file is rendered safely (values and file names are escaped and kept on one line, so HTML, line breaks or a leading `=`, `+`, `-`, `@` cannot alter it), and its warning and the documentation say that the owner-only mode (600) does not apply on Windows.
- `fuites`: when a new measurement is refused or fails, the previous `fuites.md` and `fuites.json` are renamed with `-ANCIEN-<date>` in `donnees/fuites/`, like the report. Both files now carry the date, the measured tool and the fingerprint of the sample.
- `comparer`: when a fingerprint is missing, `preuve_generale` stays false even with `--nouvel-echantillon`; the result explains why and asks to measure again with the current version.
- The report counts the annotated values that the leak rule cannot evaluate (a single character) and shows them in its limits; the rule itself is unchanged.
- Pilot pages: "does not sell a masking tool" moved to "What this assessment is not"; the fingerprint item is split from the counter-measurement, which leaves the deliverables: the method keeps the explanation about the two samples, and an optional quote-based item (tuning help, then a counter-measurement on a new reviewed sample) sits under the price.
- README, guides and pilot page (French and English) state that Fuitomètre does not sell a masking tool and that the Sas is only an example.

## [0.2.1] - 2026-12-31

### Fixed

- A document with fewer than 10 unannotated words whose output has nothing to do with the original is now invalid (no rate, report refused) instead of counting as "no leak". When every word was annotated, an output made of ordinary words of its own is also invalid; a correctly masked output (`[PERSONNE_1]`) stays valid.
- A French phone number is recognized under all its written forms (`06…`, `+33 6…`, `+336…`, `0033 6…`, `+33 (0)6…`, with or without separators), in the annotation as in the output.
- A word of an annotated value that the tool adds somewhere else in its output (for example a surname at the end of the text) now counts as a leak, without counting homonyms already present in the original text.
- When a report is refused, the report files of an earlier run (HTML, JSON, PDF, DPIA annex) are renamed with `-ANCIEN-<date>` and the command says so, so that the old report cannot pass for the result.
- Site, French and English: the measurement step now says that the user's own masking tool is replayed, and presents the Sas as an example tool.

The public benchmark is unchanged: 68/400 documents with a leak (17.0 %), 146/400 with rules only.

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

[Unreleased]: https://github.com/dkd82/fuitometre/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/dkd82/fuitometre/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/dkd82/fuitometre/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/dkd82/fuitometre/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/dkd82/fuitometre/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/dkd82/fuitometre/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/dkd82/fuitometre/releases/tag/v0.1.0
