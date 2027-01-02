# Fuitomètre

[![CI](https://github.com/dkd82/fuitometre/actions/workflows/ci.yml/badge.svg)](https://github.com/dkd82/fuitometre/actions/workflows/ci.yml)
[![CodeQL](https://github.com/dkd82/fuitometre/actions/workflows/codeql.yml/badge.svg)](https://github.com/dkd82/fuitometre/actions/workflows/codeql.yml)
[![PyPI](https://img.shields.io/pypi/v/fuitometre.svg)](https://pypi.org/project/fuitometre/)
[![Licence : Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)

**La fuite ne se suppose pas, elle se mesure.**

English documentation: [README.md](README.md). Version française du dépôt.

Fuitomètre mesure, preuves à l'appui, ce qui s'échappe encore d'une chaîne de pseudonymisation, à commencer par le Sas. Le client importe ses documents sur sa machine, une personne relit et annote chaque texte, puis Fuitomètre produit un export JSONL, un rapport agrégé pour la DSI et le DPO, et une commande de purge. **Aucun document ne quitte la machine et aucun appel réseau n'est effectué.**

Fuitomètre ne vend pas de masqueur : il mesure celui que vous utilisez déjà. Le Sas, la passerelle de pseudonymisation réversible de ce dépôt, n'est qu'un exemple d'outil à mesurer.

Le dépôt contient aussi le Sas, la passerelle de pseudonymisation réversible qui sert de moteur et de cas d'usage historique.

## Démo fictive en une commande

```bash
python -m fuitometre demo
```

La commande génère un corpus strictement fictif (TXT, DOCX, PDF texte, EML et un PDF scanné), l'importe, simule la relecture humaine, écrit l'export et le rapport DSI/DPO dans `demo-fuitometre/`, puis affiche le résultat. Aucun document réel n'est demandé. Un rapport d'exemple est aussi fourni dans [`exemples/fuitometre/rapport-demo-fictif.html`](exemples/fuitometre/rapport-demo-fictif.html).

Pour explorer la page d'annotation sur cette démo :

```bash
python -m fuitometre annoter --espace demo-fuitometre
```

Pour supprimer la démo : `python -m fuitometre purger --espace demo-fuitometre --oui --tout`.

## Mesurer sur les documents d'un client

Installation par PyPI (Python 3.11 à 3.13) :

```bash
pip install "fuitometre[nlp,pdf]"       # modèle de langue français et rapport PDF
pip install "fuitometre[all]"           # avec l'OCR local (programme Tesseract requis)
pip install fuitometre                   # minimal : détection par règles seules
```

Sans l'extra `nlp`, la détection des noms de personnes repose sur les règles seules : l'outil l'indique et le rapport précise le mode, car le taux mesuré ne vaut que pour ce mode. L'OCR (`importer --ocr`) demande l'extra `ocr` et Tesseract avec les données françaises (`apt install tesseract-ocr tesseract-ocr-fra`) ; le texte reconnu peut contenir des erreurs de lecture, ce que le rapport signale.

### Docker

Une image avec le modèle de langue, l'OCR et le rapport PDF est construite depuis `Dockerfile.fuitometre` et publiée à chaque release sous `ghcr.io/dkd82/fuitometre`. Les documents et l'espace de travail sont montés depuis la machine ; utilisez `--network none` pour toutes les étapes sauf la page d'annotation.

```bash
docker run --rm --network none -v "$PWD/documents:/documents:ro" -v "$PWD/espace:/espace" \
  ghcr.io/dkd82/fuitometre importer --source /documents --espace /espace --ocr

# La page d'annotation demande un port publié, sur le loopback de la machine uniquement
docker run --rm -p 127.0.0.1:8765:8765 -v "$PWD/espace:/espace" \
  ghcr.io/dkd82/fuitometre annoter --espace /espace --hote 0.0.0.0

docker run --rm --network none -v "$PWD/espace:/espace" \
  ghcr.io/dkd82/fuitometre rapport --espace /espace --pdf --dpia
```

Depuis un clone du dépôt :

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Une fois installé, `fuitometre` et `python -m fuitometre` sont équivalents.

Déroulé local, sans aucun appel réseau :

```bash
# 1. Importer un dossier local (TXT, DOCX, PDF avec texte, EML ; sous-dossiers inclus)
python -m fuitometre importer --source /chemin/documents_client --espace ./espace-fuitometre

# 2. Annoter dans la page locale (127.0.0.1 uniquement) : http://127.0.0.1:8765/
python -m fuitometre annoter --espace ./espace-fuitometre

# 3. Exporter pour le banc, puis mesurer avec le banc existant
python -m fuitometre exporter --espace ./espace-fuitometre
python -m sas.banc --docs ./espace-fuitometre/donnees/export/annotes.jsonl \
  --sortie ./espace-fuitometre/rapports/banc.html

# 4. Rapport agrégé pour la DSI et le DPO (aucune valeur réelle)
python -m fuitometre rapport --espace ./espace-fuitometre

# 5. Tout supprimer à la fin (documents, annotations, exports ; les rapports agrégés restent)
python -m fuitometre purger --espace ./espace-fuitometre --oui
```

Sous Windows PowerShell, remplacez `./espace-fuitometre` par `.\espace-fuitometre`. Le déroulé est aussi décrit dans le [guide de l'annotateur](GUIDE-ANNOTATEUR.md).

### Ce que fait chaque étape

- **Import** : TXT, DOCX (paragraphes et tableaux), PDF contenant du texte et EML (en-têtes et corps texte ou HTML). Les PDF sans texte extractible sont signalés comme probablement scannés (OCR nécessaire) dans la sortie, le manifeste et la page d'annotation ; ils ne sont pas ignorés. Les fichiers vides, illisibles ou de format inconnu sont également signalés. Un corpus fictif est fourni dans `exemples/fuitometre/documents_fictifs/`.
- **Annotation** : la page impose de relire d'abord **tout le texte brut sans surlignage**, puis de corriger les propositions du Sas. On peut retirer un passage, changer son type ou sélectionner un oubli pour l'ajouter. Un document n'est compté qu'après confirmation explicite de la relecture intégrale ; l'export et le rapport refusent par défaut tant que des documents ne sont pas relus (`--partiel` pour l'assumer).
- **Export** : une ligne par document, au format attendu par `python -m sas.banc --docs` :
  `{"id":"doc-0001","texte":"...","format":"TXT","entites":[{"type":"PERSONNE","debut":12,"fin":25}]}`.
  Les identifiants sont anonymes et les positions sont en caractères, fin exclue. Le JSONL contient les textes réels : il reste dans `donnees/` et la purge le supprime.
- **Rapport** : `<espace>/rapports/rapport-fuitometre.html` (et son JSON agrégé) contient le taux de fuite avec intervalle de confiance de Wilson à 95 %, les résultats par type de donnée et par format, les indicateurs complémentaires et les limites. Il indique en limite le nombre de valeurs annotées d'un seul caractère, que la règle de fuite ne peut pas évaluer. Il ne contient **aucune valeur réelle, aucun identifiant de document, aucun nom de fichier ni exemple**. Le rapport du banc pour `--docs` est également sans valeurs réelles.
- **PDF, annexe AIPD et comparaison** : `rapport --pdf` écrit aussi un PDF avec bloc de validation (`pip install "fuitometre[pdf]"`) ; `rapport --dpia` écrit une annexe Markdown pour l'analyse d'impact, pré-remplie avec les agrégats et avec des champs `[À COMPLÉTER]` pour ce que seul le responsable de traitement peut renseigner. Chaque rapport porte une empreinte SHA-256 de l'échantillon mesuré (sans contenu), et `python -m fuitometre comparer --avant a.json --apres b.json` compare deux mesures en signalant les échantillons différents. L'annexe est un document de travail, pas un avis juridique.
- **Plusieurs annotateurs** : `annoter --annotateur NOM` permet à plusieurs personnes de relire le même échantillon ; `accord` donne leur kappa de Cohen et leur F1, et `rapport --reference NOM|union|intersection` choisit la référence. Voir le [guide de l'annotateur](docs/annotator-guide.md) (en anglais).
- **Autres outils de masquage** : `rapport --connecteur "cmd:<commande>"` ou `"py:<module>:<fonction>"` mesure n'importe quel outil de masquage avec la même règle de fuite et le même rapport, pas seulement le Sas. Voir [docs/connectors.md](docs/connectors.md) (en anglais). Le connecteur doit s'exécuter localement.
- **Liste des valeurs non masquées** : `fuites --espace … [--connecteur …]` écrit, pour le technicien, les valeurs restées lisibles (type, valeur, court contexte, document, et la cause seulement si elle est démontrable, sinon « à examiner »), regroupées par cas semblables avec une piste générique (dictionnaire, motif ou réglage). Elle applique exactement la règle du rapport, donc les totaux sont identiques, et ne modifie jamais votre outil. Le fichier **contient des valeurs réelles** : il reste dans `donnees/fuites/` avec un avertissement visible, n'entre jamais dans le rapport et est supprimé par `purger`. La console n'affiche que des compteurs. Sous Windows, le mode réservé au propriétaire (600) ne s'applique pas : le fichier hérite des droits du dossier parent et n'est pas forcément protégé ; gardez l'espace dans votre profil utilisateur.
- **Après correction** : (a) mesurer de nouveau le **même échantillon** pour vérifier que les fuites connues sont corrigées ; (b) mesurer un **nouvel échantillon, jamais utilisé pour corriger l'outil**, pour estimer le nouveau taux. Un meilleur résultat sur le même échantillon n'est jamais une preuve générale ; `comparer` dit ce que chaque cas permet de conclure. Des empreintes différentes ne prouvent pas un nouvel échantillon (ajouter ou retirer un document, ou corriger une annotation, change aussi l'empreinte) : par défaut le résultat indique « échantillons différents, recouvrement inconnu » et n'est jamais une preuve générale. `comparer --nouvel-echantillon` enregistre votre déclaration qu'aucun document n'a servi à corriger l'outil ; c'est une déclaration que l'outil ne peut pas vérifier, et elle est refusée si les empreintes sont identiques.
- **Purge** : `purger` supprime tout le dossier `donnees/` (documents importés, annotations, exports locaux). `--tout` supprime aussi `rapports/`. Sans `--oui`, la commande demande une confirmation explicite (ou refuse si elle n'est pas interactive). Un export enregistré hors de l'espace de travail doit être supprimé séparément.

L'outil n'utilise que des ressources locales (aucun CDN, aucune police distante, aucune télémétrie, aucun modèle externe) et la page d'annotation n'écoute que sur `127.0.0.1`. La lecture des PDF s'appuie sur `pypdf`.

L'ancien point d'entrée `python -m sas.mesure` et les imports `sas.mesure.*` restent disponibles comme alias de compatibilité vers `fuitometre`.

## Site vitrine

Le site `fuitometre.optidata-services.com` est un site statique sans cookie, sans traceur et sans ressource distante. Il vit dans `site/`.

```bash
# Prévisualisation locale
python -m http.server 8210 --directory site
# ou
docker compose up -d --build site

# Mise en ligne : voir le guide pas à pas
cat DEPLOIEMENT.md
```

Le site existe en français et en anglais (`site/en/`), avec une page de diagnostic pilote (tarif sur devis), une page sécurité et un benchmark public. Les pages de rapport (rapport d'exemple, benchmark) sont générées par `python scripts/generer_pages_site.py`, qui déplace leurs styles dans des fichiers CSS externes à cause de la Content-Security-Policy stricte.

Le guide de déploiement couvre la création du dépôt Git, l'enregistrement DNS, le déploiement VPS derrière Nginx et l'activation de HTTPS avec Certbot. L'image Open Graph est dans `site/assets/og-image.png`, le guide annotateur PDF dans `site/assets/guide-annotateur.pdf`, et le rapport d'exemple dans `site/assets/rapport-demo-fictif.html`.

## Identité

- Baseline : « La fuite ne se suppose pas, elle se mesure. »
- Logo et palette : [`assets/identite/`](assets/identite/), règles d'usage dans [`BRAND.md`](assets/identite/BRAND.md).
- Signature visuelle : une jauge dans une chambre de Sas, vert profond, menthe et ambre.

## Organisation du dépôt

```
fuitometre/        outil canonique : import, annotation, export, rapport, purge, démo
sas/               moteur Sas et alias de compatibilité sas.mesure
site/              site vitrine statique, sans cookie ni ressource distante
deploy/            configuration Nginx pour fuitometre.optidata-services.com
assets/identite/   logo, palette et captures de l'outil
exemples/          documents fictifs fournis et rapport d'exemple
scripts/           génération des exemples, du guide PDF et de l'image Open Graph
tests/             tests de bout en bout sur documents fictifs
```

Chaque module Python commence par un docstring décrivant son rôle. Les classes
et fonctions publiques documentent leurs arguments, leurs retours et les erreurs
qu'elles peuvent lever, à la manière de la bibliothèque Valora.

## Banc historique du Sas

```bash
python -m sas.banc                       # documents RH fictifs
python -m sas.banc --docs annotes.jsonl  # documents annotés
```

Format, une ligne par document (positions en caractères, fin exclue) :

```json
{"id": "1", "texte": "Bonjour Nadia", "entites": [{"type": "PERSONNE", "debut": 8, "fin": 13}]}
```

Le jeu `controle_2` a été écrit avant les corrections de la 0.2. Ses erreurs ont été lues depuis : la prochaine version devra être mesurée sur un nouveau jeu.

## La passerelle Sas

### Lancer la démo

```bash
docker compose up --build
```

Ouvrez http://localhost:8400. Sans LLM configuré, les réponses sont simulées et la démo fonctionne hors ligne.

Sans Docker (Python 3.11 à 3.13) :

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
SAS_DEMO=1 uvicorn sas.passerelle:app --port 8400
```

Sous Windows PowerShell : `.venv\Scripts\Activate.ps1`, puis `$env:SAS_DEMO="1"; uvicorn sas.passerelle:app --port 8400`.

### Brancher un LLM

Tout serveur compatible avec l'API OpenAI convient (vLLM, Ollama, LiteLLM, Mistral...). Dans un fichier `.env` :

```bash
SAS_UPSTREAM_URL=http://host.docker.internal:11434/v1
SAS_MODEL=nom-du-modele
SAS_UPSTREAM_KEY=
SAS_API_KEY=une-cle-longue-de-votre-choix
```

`SAS_API_KEY` protège l'accès au Sas. La page de démo n'envoie pas de clé : laissez ce champ vide pour l'utiliser.

Dans le code de votre application, seule l'adresse change :

```python
client = OpenAI(base_url="http://localhost:8400/v1", api_key="une-cle-longue-de-votre-choix")
```

### Valider les mots douteux

Le Sas signale les mots restés en clair qui pourraient être des noms. Avec `SAS_STRICT=1` (activé dans `compose.yaml`), la requête est retenue avec une erreur 422 qui liste ces mots. L'application la renvoie ensuite avec l'un de ces champs, que le Sas retire avant l'envoi au LLM :

```json
{"sas_masquer": ["perle"], "sas_accepter_doutes": true}
```

Avec `SAS_STRICT=0`, la requête part et l'en-tête `X-Sas-Doutes` donne le nombre de mots douteux.

### Comportement de la passerelle

- La table de correspondance existe en mémoire le temps de la requête. Rien n'est écrit sur disque.
- Le journal contient des comptes par type, jamais de valeurs.
- Images, fichiers, `response_format` et contenus inconnus sont refusés plutôt que transmis sans masquage.
- Les champs `user` et `metadata` sont retirés.
- Si un format vérifiable (IBAN, NIR, email, téléphone) subsiste après masquage, la requête est bloquée.

### Limites de la passerelle

- C'est de la pseudonymisation, pas de l'anonymisation : le RGPD continue de s'appliquer.
- Les données indirectes (salaire, santé, fonction rare) ne sont pas masquées.
- Des noms échappent au détecteur. Le contrôle final ne sait pas les repérer.
- Dans les outils, seules les descriptions sont masquées. N'écrivez pas de données personnelles dans les noms de champs.
- Pas encore de comptes utilisateurs, de HTTPS, d'audit de sécurité ni de test de charge.

### Adapter à un secteur

Packs fournis : `rh` (défaut), `finance` (numéros de compte et de RIB, BIC, numéros de contrat, de prêt et de client, TVA, dates de contrat), `sante` (dossier patient, RPPS/ADELI, FINESS, numéro d'assuré, dates de soins) et `juridique` (numéros de dossier et de pourvoi, barreau, RCS/SIREN, dates d'audience). Choisissez-en un avec `--pack sante` ; ses types de données sont proposés dans la page d'annotation même si aucun n'a été détecté. Ils détectent des identifiants, pas les faits médicaux ou juridiques, qui restent des données indirectes que Fuitomètre ne compte pas.

Copiez `sas/packs/rh.yaml`, changez le dictionnaire et les motifs, puis lancez avec `SAS_PACK=nom_du_fichier`.

## Tests

```bash
pip install pytest ruff
python -m pytest
ruff check fuitometre sas/mesure tests
```

## Choix du modèle

Le grand modèle spaCy (`fr_core_news_lg`) a été comparé au moyen (`md`) avec les règles de la 0.1. Il laissait fuir 73 documents sur 400 contre 28 sur l'ancien jeu de contrôle, et presque autant sur les formats difficiles (311 contre 316). Le moyen est donc conservé. GLiNER n'a pas été testé.

## Licences

Prénoms : Faker (MIT). Fréquences : wordfreq (code Apache 2.0, données CC BY-SA 4.0).

Vérifiez les licences des dépendances avant diffusion, en particulier celle du modèle spaCy `fr_core_news_md` (LGPL-LR).
