# Measuring another masking tool

By default Fuitomètre replays the Sas on the reviewed documents. A connector lets it measure **any** masking, pseudonymization or DLP tool instead, with the same leak rule and the same report.

```bash
fuitometre rapport --espace ./espace --connecteur "cmd:python mon_masque.py"
fuitometre rapport --espace ./espace --connecteur "py:mon_module:masque"
```

## Connector kinds

| Specification | What it is |
|---|---|
| `sas` (default) | The Sas of this repository, with its pack. |
| `cmd:<command>` | A program that reads the text on its standard input and writes the masked text on its standard output, UTF-8. It is started without a shell, once per document, with a time limit (`--delai`, 60 s by default). |
| `py:<module>:<function>` | A Python function `f(texte: str) -> str`. The current folder is on the import path. |

Examples are in [`exemples/connecteurs/`](../exemples/connecteurs/): a naive command (`masque_simple.py`) and a Presidio adapter (`presidio_exemple.py`, not run by the test suite).

## What changes in the report

- The leak rule is the same: an annotated value leaks as soon as one of its words stays readable in the masked text.
- The report names the tool (program or function name only, never its arguments) and states in its limits that the result holds for that tool and configuration.
- Indicators that only exist for the Sas (useless maskings, exact restoration, blocked documents, alerts) are left out.

## Things to know

- **The connector must run locally.** Fuitomètre makes no network call, but a connector is code you choose: one that calls a remote service sends your documents to it.
- **Errors never print document text.** A failing connector is reported by exit code or time-out only.
- **Annotation proposals still come from the Sas.** They only help the reviewer, who first reads the raw text without any highlight. When measuring another tool, pay particular attention to what the proposals might have suggested or hidden.

## Measurement validity

The words of the tool's output are aligned with those of the original text, so a word only counts as a leak when it stays where an annotated value was. Case, accents, Unicode form, spacing and punctuation are ignored, and a value written differently (a phone number without spaces, an IBAN glued together, a name split over two lines) is still found.

An empty output, an error message or a text unrelated to the input makes the measurement **invalid**: `rapport` stops with "Mesure invalide" and computes no rate, instead of reporting "0 % leak". The check looks at the share of unannotated words that reach the output (below 50 % is invalid, judged only from 10 unannotated words).

The report shows that share, and for an external tool the unannotated words it modified or removed, as an estimate of useless maskings. A tool that replaces names with other names is not counted as leaking, unless its replacement reuses a real word of the original value.
