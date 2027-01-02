# Measurement method

Fuitomètre answers one question: after a pseudonymization pipeline has run, how many documents still expose at least one annotated piece of data? It measures residual leakage; it does not pseudonymize or anonymize.

## Four steps

1. **Import.** A local folder is scanned recursively. TXT, DOCX (paragraphs and tables), PDF with an extractable text layer and EML are supported. Scanned PDFs, empty files, unreadable files and unsupported formats are listed in the manifest and in the annotation page instead of being silently dropped.
2. **Review and annotation.** A person reads the whole raw text first, with no highlighting, then corrects the proposals made by the Sas. The confirmed annotation becomes the reference. A document is counted only after explicit confirmation of the full review.
3. **Measurement.** The Sas is replayed locally on each reviewed document. A piece of annotated data counts as leaked as soon as at least one of its words remains readable in the produced text. A document counts as leaking as soon as one of its annotated data items is not entirely masked. A word of an annotated value that the tool adds elsewhere in its output also counts, unless the original text already had it outside the annotations. A French phone number is compared in its national form, whatever its written form (`06…`, `+33 6…`, `0033 6…`). When the output is not the masked text (empty, error message, unrelated text, including for a short document), no rate is computed.
4. **Report and purge.** The aggregated HTML and JSON report contains the leak rate, a 95% Wilson confidence interval, results by data type and by file format, additional indicators and the limitations. The JSONL export can also be fed to `python -m sas.banc --docs`. The purge command removes imported documents, annotations and exports; aggregated reports remain.

## Leak rate and confidence interval

The headline rate is:

```
documents with at least one leak / reviewed documents
```

It is reported with a 95% Wilson score confidence interval, which behaves better than the normal approximation on small samples and rates close to 0 or 1. The interval is displayed next to the rate and every per-format rate. A small sample therefore produces a wide interval, and the report states it explicitly.

## Per-type and per-format results

- **Per data type**: number of occurrences present, number not masked, and protection rate. This shows which categories, such as names or internal identifiers, still escape detection.
- **Per file format**: number of documents, number with a leak, leak rate and its Wilson interval. This shows whether extraction or formatting weakens masking.
- **Additional indicators**: annotated data count, unmasked data rate, useless maskings, exact restoration rate, blocked documents and documents with at least one doubtful-word alert.

## What counts as a leak

Only annotated direct data is counted. Indirect data such as salary, a rare job title, health information or context is not covered, even though it can enable re-identification. A document blocked by the Sas safety check stays in the denominator but is not counted as a leak, since nothing was sent. Useless maskings measure friction, not leakage.

## After a fix

Re-measuring on the same documents and measuring new documents do not answer the same question:

- **Same sample**: checks that the known leaks are fixed. A better result is not a general proof, because the tool was tuned on those very documents.
- **New sample, never used to correct the tool**: estimates the new rate, with its confidence interval. Fuitomètre cannot check that the sample was never used to correct the tool. Different fingerprints do not prove it either: adding or removing a document, or correcting an annotation, also changes the fingerprint. `comparer` therefore reads "different samples, overlap unknown" unless the person in charge declares `--nouvel-echantillon`, which is recorded as a declaration, not verified, and refused when the fingerprints are identical.

`comparer` reads the sample fingerprints and states which case applies. The `fuites` command lists the unmasked values locally with the same rule as the report; its file contains real values and stays in `donnees/`.

## Limitations

The report displays the limitations that apply to each run. In particular:

- The sample is the one provided and reviewed; it is not necessarily representative of the client's full document set.
- Human annotation remains imperfect. Reviewing the whole text limits omissions and boundary errors without eliminating them.
- Scanned PDFs are excluded and reported. Images, EML attachments, DOCX headers and footers are not extracted. A PDF with a partial text layer may look readable while hiding content.
- Extraction errors and empty files are excluded and reported, so the scope is the documents actually imported and reviewed.
- A value annotated with a single character (or with no word of two characters) is not evaluated by the leak rule, so it can never count as a leak. The report displays their number when there are any. The rule is unchanged.
- Results depend on the detection pack and detector version. They do not predict another pack, version or document batch.
- Pseudonymization is not anonymization. GDPR still applies. The report documents residual risk; it does not remove it and is not proof that no leak exists.
