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
