# Contributing to Fuitomètre

Fuitomètre is released under Apache-2.0 and grows through contributors. Contributions of code, documentation, tests, bug reports and anonymized feedback are welcome.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install pytest ruff
python -m pytest
```

If `pyproject.toml` is used in your environment:

```bash
pip install -e ".[dev]"
```

The asset generation scripts need two extra packages:

```bash
pip install reportlab Pillow
```

## Workflow

1. Browse issues and pick one, or open an issue to discuss a change first.
2. Fork the repository and work on a branch.
3. Open a pull request; a maintainer reviews it.

## Guidelines

- Keep the tool strictly local. Code under `fuitometre/` must not make network calls or import network clients.
- Never commit real documents, annotations, JSONL exports, `demo-fuitometre/` or `espace-fuitometre/`. Use fictitious documents only.
- Keep user-facing strings, reports and the showcase website in French. Code identifiers and English documentation stay in US English.
- Add or update tests for every behavior change. The test suite uses fictitious documents only.
- Prefer small, composable functions with docstrings describing arguments, return values and exceptions.
- Run `ruff check fuitometre sas/mesure tests scripts` and `python -m pytest` before opening a pull request.
- Report security issues privately through [SECURITY.md](SECURITY.md), never in a public issue.

## Reporting results

When you change detection rules, the measurement or the report, include the command you ran and the aggregated numbers in the pull request. Never paste real values from a client's documents.
