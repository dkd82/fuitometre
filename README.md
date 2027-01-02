# Fuitomètre

[![CI](https://github.com/dkd82/fuitometre/actions/workflows/ci.yml/badge.svg)](https://github.com/dkd82/fuitometre/actions/workflows/ci.yml)
[![CodeQL](https://github.com/dkd82/fuitometre/actions/workflows/codeql.yml/badge.svg)](https://github.com/dkd82/fuitometre/actions/workflows/codeql.yml)
[![PyPI](https://img.shields.io/pypi/v/fuitometre.svg)](https://pypi.org/project/fuitometre/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)

**Leaks are not assumed, they are measured.**

Fuitomètre measures, with evidence, what still leaks from a pseudonymization pipeline, starting with the Sas. The client imports documents on their own machine, a person reviews and annotates every text, then Fuitomètre produces a JSONL export, an aggregated report for IT security and the DPO, and a purge command. **No document leaves the machine and no network call is made.**

Fuitomètre does not sell a masking tool: it measures the one you already use. The Sas, the reversible pseudonymization gateway in this repository, is only an example of a tool to measure.

The repository also contains the Sas, the reversible pseudonymization gateway used as the engine and historical use case.

French documentation: [README.fr.md](README.fr.md), [guide de l'annotateur](GUIDE-ANNOTATEUR.md), [déploiement](DEPLOIEMENT.md). English guides live in [`docs/`](docs/).

## Fictitious demo in one command

```bash
python -m fuitometre demo
```

The command generates a strictly fictitious corpus (TXT, DOCX, text PDF, EML and a scanned PDF), imports it, simulates human review, writes the export and the IT/DPO report in `demo-fuitometre/`, then prints the result. No real document is requested. A sample report is also provided in [`exemples/fuitometre/rapport-demo-fictif.html`](exemples/fuitometre/rapport-demo-fictif.html).

To explore the annotation page on this demo:

```bash
python -m fuitometre annoter --espace demo-fuitometre
```

To remove the demo: `python -m fuitometre purger --espace demo-fuitometre --oui --tout`.

## Measuring on a client's documents

Installation (Python 3.11 to 3.13):

```bash
pip install "fuitometre[nlp,pdf]"       # French language model and PDF report
pip install "fuitometre[all]"           # also the local OCR (needs the Tesseract program)
pip install fuitometre                   # minimal: detection by rules only
```

Without the `nlp` extra, person-name detection relies on rules only; the tool warns about it and the report states the mode, because the measured rate only holds for that mode. The OCR (`importer --ocr`) needs the `ocr` extra and Tesseract with French data (`apt install tesseract-ocr tesseract-ocr-fra`); OCR text may contain reading errors, so the report flags it.

### Docker

An image with the language model, OCR and PDF report is built from `Dockerfile.fuitometre` and published on release as `ghcr.io/dkd82/fuitometre`. Documents and workspace are mounted from the host; use `--network none` for every step except the annotation page.

```bash
docker run --rm --network none -v "$PWD/documents:/documents:ro" -v "$PWD/espace:/espace" \
  ghcr.io/dkd82/fuitometre importer --source /documents --espace /espace --ocr

# The annotation page needs a published port, on the host loopback only
docker run --rm -p 127.0.0.1:8765:8765 -v "$PWD/espace:/espace" \
  ghcr.io/dkd82/fuitometre annoter --espace /espace --hote 0.0.0.0

docker run --rm --network none -v "$PWD/espace:/espace" \
  ghcr.io/dkd82/fuitometre rapport --espace /espace --pdf --dpia
```

From a clone of the repository:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Once installed, `fuitometre` and `python -m fuitometre` are equivalent.

Local workflow, with no network call:

```bash
# 1. Import a local folder (TXT, DOCX, PDF with text, EML; subfolders included)
python -m fuitometre importer --source /path/client_documents --espace ./espace-fuitometre

# 2. Annotate in the local page (127.0.0.1 only): http://127.0.0.1:8765/
python -m fuitometre annoter --espace ./espace-fuitometre

# 3. Export for the benchmark, then measure with the existing benchmark
python -m fuitometre exporter --espace ./espace-fuitometre
python -m sas.banc --docs ./espace-fuitometre/donnees/export/annotes.jsonl \
  --sortie ./espace-fuitometre/rapports/banc.html

# 4. Aggregated report for IT security and the DPO (no real values)
python -m fuitometre rapport --espace ./espace-fuitometre

# 5. Remove everything at the end (documents, annotations, exports; aggregated reports remain)
python -m fuitometre purger --espace ./espace-fuitometre --oui
```

On Windows PowerShell, replace `./espace-fuitometre` with `.\espace-fuitometre`. The workflow is also described in the [annotator guide](docs/annotator-guide.md).

### What each step does

- **Import**: TXT, DOCX (paragraphs and tables), PDF with text and EML (headers and text or HTML body). PDFs without extractable text are reported as probably scanned (OCR required) in the output, the manifest and the annotation page; they are not silently ignored. Empty, unreadable or unknown files are also reported. A fictitious corpus is provided in `exemples/fuitometre/documents_fictifs/`.
- **Annotation**: the page requires reading **the entire raw text without highlighting** first, then correcting the Sas proposals. A passage can be removed, retyped or added when the Sas missed it. A document is counted only after explicit confirmation of the full review; export and report refuse by default until all documents are reviewed (`--partiel` to accept partial results).
- **Export**: one line per document, in the format expected by `python -m sas.banc --docs`:
  `{"id":"doc-0001","texte":"...","format":"TXT","entites":[{"type":"PERSONNE","debut":12,"fin":25}]}`.
  Identifiers are anonymous and positions are in characters, end excluded. The JSONL contains the real texts: it stays in `donnees/` and is removed by purge.
- **Report**: `<workspace>/rapports/rapport-fuitometre.html` (and its aggregated JSON) contains the leak rate with a 95% Wilson confidence interval, results by data type and by format, additional indicators and limitations. It lists as a limit the number of annotated values of a single character, which the leak rule cannot evaluate. It contains **no real value, no document identifier, no file name and no example**. The benchmark report for `--docs` also contains no real values.
- **PDF, DPIA annex and comparison**: `rapport --pdf` also writes a PDF with a validation block (`pip install "fuitometre[pdf]"`); `rapport --dpia` writes a Markdown annex for a data protection impact assessment, pre-filled with the aggregates and with `[À COMPLÉTER]` fields for what only the controller can state. Every report carries a SHA-256 fingerprint of the measured sample (no content), and `python -m fuitometre comparer --avant a.json --apres b.json` compares two measurements, warning when the samples differ. The annex is a working document, not legal advice.
- **Several annotators**: `annoter --annotateur NAME` lets several people review the same sample; `accord` gives their Cohen's kappa and F1, and `rapport --reference NAME|union|intersection` picks the reference. See the [annotator guide](docs/annotator-guide.md).
- **List of unmasked values**: `fuites --espace … [--connecteur …]` writes, for the technician, the values left readable (type, value, short context, document, and the cause only when it can be shown, otherwise "to examine"), grouped by similar cases with a generic track (dictionary, pattern or setting). It applies exactly the rule of the report, so the totals are identical, and never changes your tool. The file **contains real values**: it stays in `donnees/fuites/` with a visible warning, is never used by the report and is deleted by `purger`. The console shows counters only. On Windows the owner-only mode (600) does not apply: the file inherits the permissions of its parent folder and may not be protected, so keep the workspace under your own user profile.
- **After a fix**: (a) measure the **same sample** again to check that the known leaks are fixed; (b) measure a **new sample, never used to correct the tool**, to estimate the new rate. A better result on the same sample is never a general proof; `comparer` says what each case allows to conclude. Different fingerprints do not prove a new sample (adding or removing a document, or correcting an annotation, also changes the fingerprint): by default the result reads "different samples, overlap unknown" and is never a general proof. `comparer --nouvel-echantillon` records your declaration that no document served to correct the tool; it is a declaration the tool cannot check, and it is refused when the fingerprints are identical.
- **Other masking tools**: `rapport --connecteur "cmd:<command>"` or `"py:<module>:<function>"` measures any masking tool with the same leak rule and report, not only the Sas. See [docs/connectors.md](docs/connectors.md). The connector must run locally.
- **Purge**: `purger` removes the whole `donnees/` folder (imported documents, annotations, local exports). `--tout` also removes `rapports/`. Without `--oui`, the command asks for explicit confirmation (or refuses when not interactive). An export saved outside the workspace must be deleted separately.

The tool uses local resources only (no CDN, no remote font, no telemetry, no external model) and the annotation page listens on `127.0.0.1` only. PDF reading relies on `pypdf`.

The legacy entry point `python -m sas.mesure` and the `sas.mesure.*` imports remain available as compatibility aliases to `fuitometre`.

## Static website

The website `fuitometre.optidata-services.com` is a static site with no cookie, no tracker and no remote resource. It lives in `site/`.

```bash
# Local preview
python -m http.server 8210 --directory site
# or
docker compose up -d --build site

# Deployment: see the step-by-step guide
cat docs/deployment.md
```

The site has French and English versions (`site/en/`), a pilot assessment page (priced on quote), a security page and a public benchmark. The report pages (sample report, benchmark) are generated by `python scripts/generer_pages_site.py`, which moves their styles to external CSS because of the strict Content-Security-Policy.

The deployment guide covers Git repository setup, DNS, VPS deployment behind Nginx and HTTPS activation with Certbot. The Open Graph image is in `site/assets/og-image.png`, the one-page annotator guide PDF in `site/assets/guide-annotateur.pdf`, and the sample report in `site/assets/rapport-demo-fictif.html`.

## Identity

- Tagline: « La fuite ne se suppose pas, elle se mesure. » (Leaks are not assumed, they are measured.)
- Logo and palette: [`assets/identite/`](assets/identite/), usage rules in [`BRAND.md`](assets/identite/BRAND.md).
- Visual signature: a gauge inside a Sas chamber, deep green, mint and amber.

## Repository layout

```
fuitometre/        canonical tool: import, annotation, export, report, purge, demo
sas/               Sas engine and sas.mesure compatibility aliases
site/              static showcase website, no cookie or remote resource
deploy/            Nginx configuration for fuitometre.optidata-services.com
assets/identite/   logo, palette and screenshots of the tool
exemples/          provided fictitious documents and sample report
scripts/           generation of the examples, PDF guide and Open Graph image
docs/              English documentation (method, annotator guide, deployment)
tests/             end-to-end tests on fictitious documents
```

Every Python module starts with a docstring describing its purpose. Public classes and functions document their arguments, return values and exceptions, following the Valora library style. The product UI, reports and client-facing guides remain in French.

## Historical Sas benchmark

```bash
python -m sas.banc                       # fictitious HR documents
python -m sas.banc --docs annotes.jsonl  # annotated documents
```

Format, one line per document (positions in characters, end excluded):

```json
{"id": "1", "texte": "Bonjour Nadia", "entites": [{"type": "PERSONNE", "debut": 8, "fin": 13}]}
```

The `controle_2` dataset was written before the 0.2 fixes. Its errors have since been read: the next version must be measured on a new dataset.

## The Sas gateway

### Run the demo

```bash
docker compose up --build
```

Open http://localhost:8400. Without a configured LLM, responses are simulated and the demo works offline.

Without Docker (Python 3.11 to 3.13):

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
SAS_DEMO=1 uvicorn sas.passerelle:app --port 8400
```

On Windows PowerShell: `.venv\Scripts\Activate.ps1`, then `$env:SAS_DEMO="1"; uvicorn sas.passerelle:app --port 8400`.

### Connect an LLM

Any server compatible with the OpenAI API works (vLLM, Ollama, LiteLLM, Mistral...). In a `.env` file:

```bash
SAS_UPSTREAM_URL=http://host.docker.internal:11434/v1
SAS_MODEL=nom-du-modele
SAS_UPSTREAM_KEY=
SAS_API_KEY=une-cle-longue-de-votre-choix
```

`SAS_API_KEY` protects access to the Sas. The demo page sends no key: leave this field empty to use it.

In your application code, only the address changes:

```python
client = OpenAI(base_url="http://localhost:8400/v1", api_key="une-cle-longue-de-votre-choix")
```

### Review doubtful words

The Sas reports words left in clear text that could be names. With `SAS_STRICT=1` (enabled in `compose.yaml`), the request is held with a 422 error listing those words. The application then sends it again with one of these fields, which the Sas removes before sending to the LLM:

```json
{"sas_masquer": ["perle"], "sas_accepter_doutes": true}
```

With `SAS_STRICT=0`, the request is sent and the `X-Sas-Doutes` header gives the number of doubtful words.

### Gateway behavior

- The mapping table lives in memory for the duration of the request. Nothing is written to disk.
- The log contains counts per type, never values.
- Images, files, `response_format` and unknown content are refused rather than forwarded unmasked.
- The `user` and `metadata` fields are removed.
- If a verifiable format (IBAN, NIR, email, phone) remains after masking, the request is blocked.

### Gateway limitations

- This is pseudonymization, not anonymization: GDPR still applies.
- Indirect data (salary, health, rare job title) is not masked.
- Some names escape the detector. The final check cannot spot them.
- In tools, only descriptions are masked. Do not put personal data in field names.
- No user accounts, HTTPS, security audit or load test yet.

### Adapt to a sector

Ready-made packs: `rh` (default), `finance` (account and RIB numbers, BIC, contract, loan and client numbers, VAT number, contract dates), `sante` (patient file, RPPS/ADELI, FINESS, insured number, care dates) and `juridique` (case and appeal numbers, bar and RCS/SIREN numbers, hearing dates). Pick one with `--pack sante`; its data types are offered in the annotation page even if none was detected. They detect identifiers, not medical or legal facts, which remain indirect data that Fuitomètre does not count.

Copy `sas/packs/rh.yaml`, change the dictionary and patterns, then run with `SAS_PACK=filename`.

## Tests

```bash
pip install pytest ruff
python -m pytest
ruff check fuitometre sas/mesure tests scripts
```

## Model choice

The large spaCy model (`fr_core_news_lg`) was compared with the medium one (`md`) using the 0.1 rules. It leaked 73 documents out of 400 versus 28 on the old control set, and almost as many on difficult formats (311 versus 316). The medium model is therefore kept. GLiNER was not tested.

## Licenses

The project is released under the [Apache License 2.0](LICENSE). First names: Faker (MIT). Frequencies: wordfreq (Apache 2.0 code, CC BY-SA 4.0 data).

Check dependency licenses before distribution, especially the spaCy model `fr_core_news_md` (LGPL-LR).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). For citation metadata, see [CITATION.cff](CITATION.cff). Changes are tracked in [CHANGELOG.md](CHANGELOG.md).
