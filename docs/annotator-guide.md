# Annotator guide

**Read this before starting.** You review documents and mark the personal or confidential data they contain. These marks are the reference used to measure what the Sas still leaks. **The Sas proposes passages, but it can be wrong and, above all, miss some.** Your review of the whole text is essential. Fuitomètre then turns your work into a leak rate, a confidence interval and a report for IT security and the DPO.

French version: [`GUIDE-ANNOTATEUR.md`](../GUIDE-ANNOTATEUR.md).

## Before starting

- The tool runs on this machine only: no document is sent over the Internet.
- Documents and annotations stay in the local workspace. Do not copy them elsewhere.
- The JSONL export contains the real texts: do not send it. Only the aggregated IT/DPO report can be shared.
- Work only in the provided local page, without opening documents through another tool.

## What to mark

Mark every occurrence, even partial:

| Type | Examples |
|---|---|
| PERSONNE | name, first name, surname alone, initials, "Mme Durand", signature |
| EMAIL, TELEPHONE | email addresses, phone numbers |
| ADRESSE, VILLE | postal address, postal code and city |
| DATE_NAISSANCE | date of birth |
| NIR, IBAN, SIRET, CARTE | administrative, banking or professional numbers |
| MATRICULE, PROJET, CLIENT | internal identifiers, project or client names |
| AUTRE | other directly identifying data planned by the controller |

Do not mark ordinary words ("bonjour", "contrat", "service"), dates unrelated to a person, or indirect data (salary, job title, health, reason for absence). When in doubt about a word that is genuinely identifying, mark it and report it to the person in charge; for an ordinary word, do not mark it.

## Workflow in the local page

1. **Review the raw text.** On opening, the page shows **the whole text without highlighting**. Read it line by line, including lines that do not seem to contain data. Tick "J'ai relu tout le texte", then click "Continuer vers les propositions du Sas".
2. **Correct the proposals.** The full text appears again with the proposed passages:
   - **Remove**: click the highlighted passage, then "Retirer".
   - **Change type**: click the passage, choose the type, then "Changer le type".
   - **Add a missing item**: first choose the type in "Type pour un ajout", select the passage with the mouse, then click "Ajouter la sélection". If passages overlap, remove the old one first.
3. **Confirm and save.** Tick "Je confirme avoir relu tout le texte et vérifié chaque passage", then "Enregistrer et marquer relu". Any change unticks the confirmation: review and confirm again. A document not marked "Relu" is not counted.
4. **Continue** until all documents are reviewed. PDFs reported as probably scanned do not appear: the administrator must run OCR and import them again.

## Watch points

- **Do not limit yourself to highlighted passages**: a name, an email or a number may be in a sentence that was not proposed. That is precisely what the measurement is meant to count.
- Mark **every** occurrence of the same piece of data, not only the first one.
- Check boundaries: a first name alone, a surname alone or an address split over two lines counts.
- Do not edit the text: the page does not allow it; positions are recorded in characters.
- If you make a mistake, do not close the tab before noting the message and informing the person in charge.

## At the end

The person in charge exports the JSONL, produces the IT/DPO report, then runs the purge command from the README to remove imported documents, annotations and local exports. The aggregated report can be kept: it contains no real value.

## After a fix

`fuitometre fuites --espace …` (with the same `--connecteur` as `rapport`) writes a local list of the unmasked values, with a short context and a generic track for the technician. It contains real values: keep it on this machine, it is removed by the purge. On Windows the owner-only rights (mode 600) do not apply, so the file may not be protected from other accounts: keep the workspace in your own user profile. Once the tool is corrected:

1. **Same sample**: measure again to check that the known leaks are fixed. This does not prove that the rate went down in general, since the tool was tuned on those documents.
2. **New sample, never used to correct the tool**: measure it to estimate the new rate. Fuitomètre cannot check that the sample is really new: different fingerprints only say that something differs (a document added or removed, an annotation corrected). By default `comparer` reads "different samples, overlap unknown". With `comparer --nouvel-echantillon` you declare that no document served to correct the tool; the result states that it is a declaration, not checked, and the option is refused if the fingerprints are identical.

`comparer` states what each case allows to conclude.

## Several annotators

A leak rate is only as good as its reference. When two people review the same sample, Fuitomètre can show how much they agree.

```bash
# Each person reviews every document under their own name
fuitometre annoter --espace ./espace --annotateur marie
fuitometre annoter --espace ./espace --annotateur karim

# Agreement between the two (kappa and F1, aggregates only)
fuitometre accord --espace ./espace

# The measurement needs one reference: a person, the union or the intersection
fuitometre rapport --espace ./espace --reference union
```

- **Names**: 1 to 32 letters, digits, `_` or `-`. Without `--annotateur` the annotations keep their original location, so existing workspaces still work.
- **Same machine**: annotators work one after the other on the same workspace, each on their own copy of the annotations. Do not share a workspace on a network drive.
- **Reference**: with several annotators, `rapport` and `exporter` refuse to guess. `--reference NAME` uses one person's annotations. `union` counts any data marked by either person, which gives a more cautious (higher) leak rate. `intersection` keeps only what everyone marked, which can underestimate leaks. A document is counted only when every annotator involved has confirmed it.
- **Kappa**: Cohen's kappa is computed word by word, each word being labelled with the type of the entity covering it or "not annotated". The report reads it on the Landis and Koch scale (below 0.20 weak, up to 0.40 fair, 0.60 moderate, 0.80 substantial, above that almost perfect) and adds a limit when it is below 0.60. The F1 compares entities, with exact boundaries and with any overlap.
- **What the report shows**: counts and rates only, never a value, a document identifier or the annotators' corrections.

## Local server protection

`annoter` prints an address of the form `http://127.0.0.1:8765/#jeton=...`. Open that exact address: the token is random, valid for this launch only, kept by the browser tab and removed from the address bar. Without it every API route answers 401. The server also refuses any `Host` other than `127.0.0.1`, `localhost` or `[::1]` with the right port, and any foreign `Origin`, so another web page or machine cannot read or change your annotations.

With Docker (`--hote 0.0.0.0`), publish the same port number on the host loopback (`-p 127.0.0.1:8765:8765`): a different host port is refused by the `Host` check. The address with the token is printed in the container output.

## Files and purge

Fuitomètre creates the workspace folders readable by you only (mode 700, files 600) on Linux and macOS. On Windows it cannot set these rights: the folder inherits the permissions of its parent, so keep the workspace under your own user profile, not in a shared folder.

Keep the workspace out of folders synchronized by OneDrive, Dropbox, iCloud, Google Drive or similar: the documents would be copied to a remote service and its backups. The tool warns when it recognizes such a folder by its name.

`purger` deletes the imported documents, annotations and exports of the workspace. It does **not** delete system or cloud backups, synchronized copies, files you exported elsewhere, or your terminal history. Delete those separately.
