"""Local measurement workspace: import, annotations, JSONL export and purge.

All real data (extracted texts, annotations, exports) stays under
``<espace>/donnees``. Aggregated reports are written under ``<espace>/rapports``
and contain no real value.

The module exposes the full lifecycle of a workspace:
:func:`importer_dossier` creates the documents and the Sas proposals,
:func:`lister_documents`, :func:`charger_document` and
:func:`enregistrer_annotation` serve the local page,
:func:`exporter_jsonl` produces the benchmark format and :func:`purger_espace`
deletes the real data at the end of the measurement.

Example:
    >>> manifeste = importer_dossier("documents_client", "espace-fuitometre")
    >>> document = charger_document("espace-fuitometre", "doc-0001")
    >>> enregistrer_annotation("espace-fuitometre", "doc-0001", document["entites"], True)
"""
from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from sas.detection import Detecteur

from .extraction import (
    ErreurExtraction,
    extraire_document,
    format_fichier,
)

DOSSIER_DONNEES = "donnees"
DOSSIER_RAPPORTS = "rapports"
SOUS_DOCUMENTS = "documents"
SOUS_ANNOTATIONS = "annotations"
SOUS_EXPORT = "export"
SOUS_FUITES = "fuites"
FICHIER_MANIFESTE = "manifeste.json"
EXPORT_DEFAUT = "annotes.jsonl"

TYPES_ANNOTATION = [
    "PERSONNE",
    "EMAIL",
    "TELEPHONE",
    "ADRESSE",
    "DATE_NAISSANCE",
    "NIR",
    "IBAN",
    "SIRET",
    "CARTE",
    "VILLE",
    "MATRICULE",
    "PROJET",
    "CLIENT",
    "AUTRE",
]
ECHANTILLONS = ("aleatoire", "choisi", "inconnu")
MOTIF_TYPE = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")


class ErreurMesure(Exception):
    """Functional error intended to be shown as is to the user."""


class EspaceOccupe(ErreurMesure):
    """The workspace already contains an import and must be reset or replaced."""


class EspaceVide(ErreurMesure):
    """No import manifest was found in the workspace."""


class DocumentIntrouvable(ErreurMesure):
    """The requested document identifier does not exist or is not valid."""


class AnnotationInvalide(ErreurMesure):
    """The supplied entities violate the expected format or overlap."""


class ExportIncomplet(ErreurMesure):
    """Some imported documents have not yet been reviewed before export or report."""

    def __init__(self, restants: list[str]):
        """Store the unreviewed identifiers and build a readable message."""
        self.restants = restants
        super().__init__(
            f"{len(restants)} document(s) ne sont pas encore relus : "
            + ", ".join(restants[:10])
            + ("..." if len(restants) > 10 else "")
        )


class PurgeNonConfirmee(ErreurMesure):
    """The purge was requested without explicit confirmation."""


class AucunDocumentImportable(ErreurMesure):
    """The source folder contains no usable document."""


def maintenant() -> str:
    """Return the current UTC timestamp in ISO 8601 format, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def espace_resolu(espace: str | Path) -> Path:
    """Resolve and normalize the absolute path of a workspace."""
    return Path(espace).expanduser().resolve()


def dossier_donnees(espace: str | Path) -> Path:
    """Return the folder that contains all the real data of the workspace."""
    return espace_resolu(espace) / DOSSIER_DONNEES


def dossier_rapports(espace: str | Path) -> Path:
    """Return the aggregated reports folder, which can be kept safely."""
    return espace_resolu(espace) / DOSSIER_RAPPORTS


def chemin_manifeste(espace: str | Path) -> Path:
    """Return the path of the workspace import manifest."""
    return dossier_donnees(espace) / FICHIER_MANIFESTE


def _lire_json(chemin: Path):
    """Read a UTF-8 encoded JSON file."""
    return json.loads(chemin.read_text(encoding="utf-8"))


def creer_dossier_prive(dossier: Path) -> None:
    """Create a folder and its missing parents readable by the owner only (mode 700).

    Folders that already exist are left as they are. On Windows the folder inherits
    the permissions of its parent, so keep the workspace under your own profile.
    """
    manquants = []
    courant = dossier
    while not courant.exists():
        manquants.append(courant)
        courant = courant.parent
    for chemin in reversed(manquants):
        chemin.mkdir(exist_ok=True)
        if os.name != "nt":
            chemin.chmod(0o700)


def proteger_fichier(chemin: Path) -> None:
    """Make a file readable and writable by its owner only (mode 600), except on Windows."""
    if os.name != "nt":
        chemin.chmod(0o600)


def _ecrire_json(chemin: Path, donnees) -> None:
    """Write a UTF-8 JSON atomically by replacing the file in a single step."""
    _ecrire_texte(chemin, json.dumps(donnees, ensure_ascii=False, indent=2) + "\n")


def _ecrire_texte(chemin: Path, texte: str) -> None:
    """Write a UTF-8 text file atomically, readable by its owner only."""
    creer_dossier_prive(chemin.parent)
    temporaire = chemin.with_name(f".{chemin.name}.{uuid.uuid4().hex}.tmp")
    temporaire.write_text(texte, encoding="utf-8")
    proteger_fichier(temporaire)
    os.replace(temporaire, chemin)


SYNCHRONISES = ("onedrive", "dropbox", "icloud", "google drive", "googledrive", "nextcloud", "pcloud", "sync.com",
                "mobile documents", "cloudstorage", "box sync", "tresorit", "owncloud")


def avertissement_synchronisation(espace: str | Path) -> str | None:
    """Warn when the workspace sits in a folder that a cloud service synchronizes.

    The check is on the names of the folders of the path (OneDrive, Dropbox, iCloud,
    Google Drive, Nextcloud...). It cannot see a synchronization set up under another name.

    Returns:
        A sentence for the user, or ``None`` when no synchronized folder is recognized.
    """
    parties = [p.casefold() for p in Path(str(espace).replace("\\", "/")).expanduser().parts]
    for partie in parties:
        if any(partie.startswith(nom) for nom in SYNCHRONISES):
            return (
                "ATTENTION : cet espace de travail est dans un dossier synchronisé (OneDrive, Dropbox, iCloud, Google "
                "Drive ou équivalent). Vos documents et annotations y seraient copiés vers un service distant et "
                "dans ses sauvegardes, hors du contrôle de Fuitomètre. Choisissez un dossier local non synchronisé."
            )
    return None


def lire_manifeste(espace: str | Path, exiger: bool = True) -> dict:
    """Read and validate the import manifest of a workspace.

    Arguments:
        espace: Working folder to read.
        exiger: Raise an error if the manifest is missing instead of returning an empty dictionary.

    Returns:
        Manifest containing the list of documents and the flagged files.

    Raises:
        EspaceVide: If no import exists and ``exiger`` is true.
        ErreurMesure: If the manifest is unreadable or has an invalid structure.
    """
    chemin = chemin_manifeste(espace)
    if not chemin.exists():
        if exiger:
            raise EspaceVide(
                f"Aucun import trouvé dans {espace_resolu(espace)}. "
                "Lancez d'abord : python -m fuitometre importer --source <dossier> --espace <espace>"
            )
        return {}
    try:
        manifeste = _lire_json(chemin)
    except (OSError, ValueError) as e:
        raise ErreurMesure(f"Manifeste illisible : {chemin} ({type(e).__name__}).") from e
    if not isinstance(manifeste, dict) or not isinstance(manifeste.get("documents"), list):
        raise ErreurMesure(f"Manifeste invalide : {chemin}.")
    return manifeste


def _chemin_document(espace: str | Path, doc_id: str) -> Path:
    """Return the document path after validating its identifier."""
    if not re.fullmatch(r"doc-\d{4,}", str(doc_id)):
        raise DocumentIntrouvable(f"Identifiant de document invalide : {doc_id!r}.")
    return dossier_donnees(espace) / SOUS_DOCUMENTS / f"{doc_id}.json"


ANNOTATEUR_DEFAUT = "defaut"
MOTIF_ANNOTATEUR = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")


class ReferenceAmbigue(ErreurMesure):
    """Several annotators reviewed documents and no reference was chosen."""

    def __init__(self, annotateurs: list[str]):
        super().__init__(
            "Plusieurs annotateurs ont relu des documents (" + ", ".join(annotateurs) + "). "
            "Choisissez la référence avec --reference NOM, union ou intersection."
        )


def normaliser_annotateur(nom: str | None) -> str:
    """Validate an annotator name and return its label (``defaut`` when none is given).

    Raises:
        ErreurMesure: If the name has characters other than letters, digits, ``_`` and ``-``.
    """
    if nom in (None, "", ANNOTATEUR_DEFAUT):
        return ANNOTATEUR_DEFAUT
    if not MOTIF_ANNOTATEUR.fullmatch(str(nom)):
        raise ErreurMesure("Nom d'annotateur invalide : 1 à 32 lettres, chiffres, « _ » ou « - ».")
    return str(nom)


def _chemin_annotation(espace: str | Path, doc_id: str, annotateur: str | None = None) -> Path:
    """Return the annotation path after validating the document identifier and the annotator.

    The default annotator keeps the original location, so that existing workspaces still work.
    """
    if not re.fullmatch(r"doc-\d{4,}", str(doc_id)):
        raise DocumentIntrouvable(f"Identifiant de document invalide : {doc_id!r}.")
    nom = normaliser_annotateur(annotateur)
    base = dossier_donnees(espace) / SOUS_ANNOTATIONS
    return base / f"{doc_id}.json" if nom == ANNOTATEUR_DEFAUT else base / nom / f"{doc_id}.json"


def _meta_document(manifeste: dict, doc_id: str) -> dict:
    """Find the metadata of a document in the manifest."""
    for meta in manifeste["documents"]:
        if meta.get("id") == doc_id:
            return meta
    raise DocumentIntrouvable(f"Document inconnu : {doc_id}.")


def _est_dans(chemin: Path, dossier: Path) -> bool:
    """Indicate whether a path lies inside a given folder."""
    try:
        chemin.resolve().relative_to(dossier.resolve())
        return True
    except (ValueError, OSError):
        return False


def _types_autorises(manifeste: dict, document: dict | None = None) -> set[str]:
    """Build the set of entity types accepted for an import."""
    types = set(TYPES_ANNOTATION)
    types.update(manifeste.get("types_proposes") or [])
    for e in (document or {}).get("propositions") or []:
        if isinstance(e, dict) and isinstance(e.get("type"), str):
            types.add(e["type"])
    return types


def normaliser_entites(entites, longueur: int, types_autorises: set[str] | None = None) -> list[dict]:
    """Validate and sort entities. Reject positions outside the text and overlaps.

    Arguments:
        entites: List of dictionaries ``{"type", "debut", "fin"}``.
        longueur: Length of the annotated text, in characters.
        types_autorises: Accepted types, or ``None`` for the default types.

    Returns:
        Normalized entities sorted by position, positions in characters with an excluded end.

    Raises:
        AnnotationInvalide: If an entity is malformed, outside the text, of an
            unknown type or if two entities overlap.
    """
    if not isinstance(entites, list):
        raise AnnotationInvalide("« entites » doit être une liste.")
    propres: list[dict] = []
    autorises = types_autorises or set(TYPES_ANNOTATION)
    for i, entite in enumerate(entites):
        if not isinstance(entite, dict):
            raise AnnotationInvalide(f"Entité {i + 1} : objet attendu.")
        typ = entite.get("type")
        if not isinstance(typ, str):
            raise AnnotationInvalide(f"Entité {i + 1} : type manquant.")
        typ = typ.strip().upper().replace(" ", "_")
        if not MOTIF_TYPE.match(typ):
            raise AnnotationInvalide(f"Entité {i + 1} : type invalide.")
        if typ not in autorises:
            raise AnnotationInvalide(
                f"Entité {i + 1} : type inconnu « {typ} ». Types acceptés : {', '.join(sorted(autorises))}."
            )
        debut, fin = entite.get("debut"), entite.get("fin")
        if isinstance(debut, bool) or isinstance(fin, bool) or not isinstance(debut, int) or not isinstance(fin, int):
            raise AnnotationInvalide(f"Entité {i + 1} : positions entières attendues.")
        if not (0 <= debut < fin <= longueur):
            raise AnnotationInvalide(
                f"Entité {i + 1} : positions hors texte ({debut}, {fin}) pour une longueur de {longueur}."
            )
        propres.append({"type": typ, "debut": debut, "fin": fin})
    propres.sort(key=lambda e: (e["debut"], e["fin"], e["type"]))
    for precedent, courant in itertools.pairwise(propres):
        if courant["debut"] < precedent["fin"]:
            raise AnnotationInvalide(
                f"Chevauchement entre [{precedent['debut']}, {precedent['fin']}) et "
                f"[{courant['debut']}, {courant['fin']})."
            )
    return propres


def _detecter_propositions(texte: str, detecteur: Detecteur) -> tuple[list[dict], list[str]]:
    """Run the detector and convert its entities into normalized proposals."""
    try:
        brutes = detecteur.detecte(texte)
    except Exception as e:  # noqa: BLE001 - the document remains importable, the problem is reported
        return [], [f"Propositions indisponibles ({type(e).__name__})."]
    propositions = []
    for e in brutes:
        if 0 <= e.debut < e.fin <= len(texte):
            propositions.append({"type": e.type, "debut": e.debut, "fin": e.fin})
    try:
        return normaliser_entites(propositions, len(texte)), []
    except AnnotationInvalide:
        return [], ["Propositions écartées : elles se chevauchaient ou sortaient du texte."]


def _liste_fichiers(source: Path, espace: Path) -> list[Path]:
    """List the files of the source folder without entering the workspace or reading Office locks."""
    fichiers: list[Path] = []
    for chemin in sorted(source.rglob("*"), key=lambda p: p.relative_to(source).as_posix().casefold()):
        if not chemin.is_file():
            continue
        if _est_dans(chemin, espace):
            continue
        if chemin.name.startswith("~$"):
            continue
        fichiers.append(chemin)
    return fichiers


def importer_dossier(
    source: str | Path,
    espace: str | Path,
    pack: str = "rh",
    remplacer: bool = False,
    detecteur: Detecteur | None = None,
    ocr: bool = False,
    propositions: bool = True,
    echantillon: str = "inconnu",
) -> dict:
    """Import a local folder and create the Sas proposals for each document.

    Unsupported, empty, unreadable or probably scanned files are not imported
    as annotatable documents: they are listed in the manifest with their
    reason.

    Arguments:
        source: Local folder containing the documents to measure.
        espace: Working folder to create or reset.
        pack: Sas detection pack (``rh`` by default or a YAML file).
        remplacer: Allow deleting an existing import in the workspace.
        detecteur: Already loaded detector instance, or ``None`` to create one.
        ocr: Read PDFs without a text layer with the optional local OCR.
        propositions: ``False`` shows the annotators no proposal (blind review), which keeps
            the Sas out of the reference when the Sas is the tool measured.
        echantillon: How the sample was chosen: ``aleatoire``, ``choisi`` (picked by a person)
            or ``inconnu``. It is stated in the report.

    Returns:
        Import manifest, with the selected documents and the flagged files.

    Raises:
        ErreurMesure: If the source folder is invalid or lies inside the tool data.
        EspaceOccupe: If the workspace already contains data without ``remplacer``.
        AucunDocumentImportable: If no file in the folder is usable.
    """
    if echantillon not in ECHANTILLONS:
        raise ErreurMesure(f"Choix d'échantillon inconnu : {echantillon}. Valeurs possibles : {', '.join(ECHANTILLONS)}.")
    source = Path(source).expanduser().resolve()
    if not source.exists():
        raise ErreurMesure(f"Dossier source introuvable : {source}")
    if not source.is_dir():
        raise ErreurMesure(f"La source n'est pas un dossier : {source}")
    if _est_dans(source, espace_resolu(espace) / DOSSIER_DONNEES):
        raise ErreurMesure("Le dossier source ne peut pas être le dossier de données de l'outil.")

    donnees = dossier_donnees(espace)
    ancien = {}
    if chemin_manifeste(espace).exists():
        ancien = lire_manifeste(espace)
    if donnees.exists() and any(donnees.iterdir()) and not remplacer and (ancien.get("documents") or not ancien):
        raise EspaceOccupe(
            f"L'espace {espace_resolu(espace)} contient déjà des données. "
            "Relancez avec --remplacer pour repartir de zéro, ou utilisez un autre --espace."
        )

    fichiers = _liste_fichiers(source, espace_resolu(espace))
    supports = [f for f in fichiers if format_fichier(f) is not None]
    if not supports:
        raise AucunDocumentImportable(
            "Aucun fichier TXT, DOCX, PDF ou EML trouvé dans le dossier source."
        )

    if donnees.exists():
        shutil.rmtree(donnees)
    for sous in (SOUS_DOCUMENTS, SOUS_ANNOTATIONS, SOUS_EXPORT):
        creer_dossier_prive(donnees / sous)

    if detecteur is None:
        detecteur = Detecteur(pack)

    manifeste = {
        "version": 1,
        "cree": maintenant(),
        "source": str(source),
        "pack": detecteur.pack,
        "mode_detection": detecteur.mode,
        "propositions": bool(propositions),
        "echantillon": echantillon,
        "types_proposes": [],
        "documents": [],
        "scannes": [],
        "vides": [],
        "erreurs": [],
        "ignores": [],
    }
    types_proposes: set[str] = set(getattr(detecteur, "types_pack", []))
    numero = 0
    for chemin in fichiers:
        relatif = chemin.relative_to(source).as_posix()
        fmt = format_fichier(chemin)
        if fmt is None:
            manifeste["ignores"].append({"source": relatif, "raison": "Format non pris en charge."})
            continue
        try:
            resultat = extraire_document(chemin, ocr=ocr)
        except ErreurExtraction as e:
            manifeste["erreurs"].append({"source": relatif, "format": fmt, "raison": str(e)})
            continue
        except Exception as e:  # noqa: BLE001 - exotic file: keep going and report it
            manifeste["erreurs"].append({"source": relatif, "format": fmt, "raison": f"Erreur inattendue ({type(e).__name__})."})
            continue

        if resultat.scanne:
            manifeste["scannes"].append({
                "source": relatif,
                "format": fmt,
                "raison": "Aucun texte extractible : PDF probablement scanné (OCR nécessaire).",
                "pages": resultat.pages,
            })
            continue

        texte = resultat.texte
        if not texte.strip():
            manifeste["vides"].append({"source": relatif, "format": fmt, "raison": "Aucun texte extractible."})
            continue

        numero += 1
        doc_id = f"doc-{numero:04d}"
        if propositions:
            liste_propositions, avertissements = _detecter_propositions(texte, detecteur)
        else:
            liste_propositions, avertissements = [], []
        types_proposes.update(e["type"] for e in liste_propositions)
        document = {
            "id": doc_id,
            "format": fmt,
            "source": relatif,
            "texte": texte,
            "propositions": liste_propositions,
            "pages": resultat.pages,
            "pages_vides": resultat.pages_vides,
            "ocr": resultat.ocr,
            "cree": maintenant(),
        }
        annotation = {
            "id": doc_id,
            "relu": False,
            "entites": liste_propositions,
            "modifie": None,
        }
        _ecrire_json(_chemin_document(espace, doc_id), document)
        _ecrire_json(_chemin_annotation(espace, doc_id), annotation)
        manifeste["documents"].append({
            "id": doc_id,
            "format": fmt,
            "source": relatif,
            "caracteres": len(texte),
            "pages": resultat.pages,
            "pages_vides": resultat.pages_vides,
            "ocr": resultat.ocr,
            "nb_propositions": len(liste_propositions),
            "avertissements": avertissements,
        })

    manifeste["types_proposes"] = sorted(types_proposes)
    manifeste["termine"] = maintenant()
    _ecrire_json(chemin_manifeste(espace), manifeste)
    return manifeste


def lister_documents(espace: str | Path, annotateur: str | None = None) -> list[dict]:
    """List the imported documents with their review status and entity count for one annotator."""
    manifeste = lire_manifeste(espace)
    resultat = []
    for meta in manifeste["documents"]:
        doc_id = meta["id"]
        annotation = lire_annotation(espace, doc_id, annotateur)
        resultat.append({
            **meta,
            "relu": bool(annotation.get("relu")),
            "nb_entites": len(annotation.get("entites") or []),
            "modifie": annotation.get("modifie"),
        })
    return resultat


def lire_document(espace: str | Path, doc_id: str) -> dict:
    """Read the text, format and proposals stored for a document."""
    manifeste = lire_manifeste(espace)
    _meta_document(manifeste, doc_id)
    chemin = _chemin_document(espace, doc_id)
    if not chemin.exists():
        raise DocumentIntrouvable(f"Fichier de document manquant : {doc_id}.")
    try:
        return _lire_json(chemin)
    except (OSError, ValueError) as e:
        raise ErreurMesure(f"Document illisible : {doc_id}.") from e


def lire_annotation(espace: str | Path, doc_id: str, annotateur: str | None = None) -> dict:
    """Read the annotation of a document for one annotator.

    A named annotator who has not saved anything yet starts from the Sas
    proposals, like the default annotator does after the import.
    """
    manifeste = lire_manifeste(espace)
    _meta_document(manifeste, doc_id)
    chemin = _chemin_annotation(espace, doc_id, annotateur)
    if not chemin.exists():
        initiales = []
        if normaliser_annotateur(annotateur) != ANNOTATEUR_DEFAUT:
            initiales = list(lire_document(espace, doc_id).get("propositions") or [])
        return {"id": doc_id, "relu": False, "entites": initiales, "modifie": None}
    try:
        annotation = _lire_json(chemin)
    except (OSError, ValueError) as e:
        raise ErreurMesure(f"Annotation illisible : {doc_id}.") from e
    if not isinstance(annotation, dict):
        raise ErreurMesure(f"Annotation invalide : {doc_id}.")
    annotation.setdefault("id", doc_id)
    annotation.setdefault("relu", False)
    annotation.setdefault("entites", [])
    annotation.setdefault("modifie", None)
    return annotation


def charger_document(espace: str | Path, doc_id: str, annotateur: str | None = None) -> dict:
    """Assemble the complete data of a document for the annotation page.

    Returns:
        Text, format, source, Sas proposals, retained entities and review
        status, ready to be returned as JSON.
    """
    manifeste = lire_manifeste(espace)
    meta = _meta_document(manifeste, doc_id)
    document = lire_document(espace, doc_id)
    annotation = lire_annotation(espace, doc_id, annotateur)
    annotation.pop("_format", None)
    return {
        "id": doc_id,
        "format": meta.get("format", document.get("format")),
        "source": meta.get("source", document.get("source")),
        "texte": document["texte"],
        "propositions": document.get("propositions") or [],
        "entites": annotation.get("entites") or [],
        "relu": bool(annotation.get("relu")),
        "modifie": annotation.get("modifie"),
        "pages": document.get("pages"),
        "pages_vides": document.get("pages_vides", 0),
    }


def enregistrer_annotation(
    espace: str | Path, doc_id: str, entites, relu: bool, annotateur: str | None = None,
) -> dict:
    """Validate and save the corrected annotation of a document.

    Arguments:
        espace: Working folder of the import.
        doc_id: Identifier of the document to annotate.
        entites: Entities retained by the annotator.
        relu: True only after a complete review and explicit confirmation.
        annotateur: Name of the annotator, or ``None`` for the default one.

    Returns:
        Saved annotation, completed with the display information of the document.

    Raises:
        AnnotationInvalide: If ``relu`` is not a boolean or if the entities are invalid.
        DocumentIntrouvable: If the document does not belong to the workspace.
    """
    if not isinstance(relu, bool):
        raise AnnotationInvalide("« relu » doit être un booléen.")
    manifeste = lire_manifeste(espace)
    meta = _meta_document(manifeste, doc_id)
    document = lire_document(espace, doc_id)
    texte = document["texte"]
    propres = normaliser_entites(entites, len(texte), _types_autorises(manifeste, document))
    annotation = {
        "id": doc_id,
        "relu": relu,
        "entites": propres,
        "modifie": maintenant(),
    }
    _ecrire_json(_chemin_annotation(espace, doc_id, annotateur), annotation)
    return {
        **annotation,
        "format": meta.get("format"),
        "source": meta.get("source"),
        "texte": texte,
        "propositions": document.get("propositions") or [],
        "pages": document.get("pages"),
        "pages_vides": document.get("pages_vides", 0),
    }


def resume_annotations(espace: str | Path, annotateur: str | None = None) -> dict:
    """Summarize the review progress and the items flagged during import.

    Returns:
        Total, number of reviewed and remaining documents, formats, skipped
        files, available types and status of each document.
    """
    manifeste = lire_manifeste(espace)
    documents = lister_documents(espace, annotateur)
    relus = sum(1 for d in documents if d["relu"])
    formats = Counter(d["format"] for d in documents)
    types = set(TYPES_ANNOTATION)
    types.update(manifeste.get("types_proposes") or [])
    for d in documents:
        doc = lire_document(espace, d["id"])
        for e in doc.get("propositions") or []:
            if isinstance(e.get("type"), str):
                types.add(e["type"])
    return {
        "total": len(documents),
        "relus": relus,
        "restants": len(documents) - relus,
        "formats": dict(sorted(formats.items())),
        "scannes": manifeste.get("scannes") or [],
        "vides": manifeste.get("vides") or [],
        "erreurs": manifeste.get("erreurs") or [],
        "ignores": manifeste.get("ignores") or [],
        "pack": manifeste.get("pack"),
        "mode_detection": manifeste.get("mode_detection"),
        "annotateur": normaliser_annotateur(annotateur),
        "types": sorted(types),
        "documents": documents,
    }


def annotateurs_actifs(espace: str | Path) -> list[str]:
    """Annotators who have confirmed the review of at least one document.

    Returns:
        Sorted labels; the default annotator is ``defaut``.
    """
    manifeste = lire_manifeste(espace)
    base = dossier_donnees(espace) / SOUS_ANNOTATIONS
    candidats = {ANNOTATEUR_DEFAUT}
    if base.is_dir():
        candidats.update(d.name for d in base.iterdir() if d.is_dir() and MOTIF_ANNOTATEUR.fullmatch(d.name))
    actifs = []
    for nom in sorted(candidats):
        if any(lire_annotation(espace, meta["id"], nom).get("relu") for meta in manifeste["documents"]):
            actifs.append(nom)
    return actifs


def _fusionner(listes: list[list[dict]], mode: str) -> list[dict]:
    """Combine the entities of several annotators into one reference.

    ``union`` keeps every annotated span, merging overlapping ones; ``intersection``
    keeps the spans of the first annotator that every other annotator also marked
    (overlapping, same type).
    """
    if mode == "intersection":
        premiere, autres = listes[0], listes[1:]
        return [
            e for e in premiere
            if all(any(o["type"] == e["type"] and o["debut"] < e["fin"] and e["debut"] < o["fin"] for o in autre)
                   for autre in autres)
        ]
    toutes = sorted((e for liste in listes for e in liste), key=lambda e: (e["debut"], e["fin"]))
    fusion: list[dict] = []
    for e in toutes:
        if fusion and e["debut"] < fusion[-1]["fin"]:
            courant = fusion[-1]
            if e["fin"] - e["debut"] > courant["_longueur"]:
                courant["type"], courant["_longueur"] = e["type"], e["fin"] - e["debut"]
            courant["fin"] = max(courant["fin"], e["fin"])
        else:
            fusion.append({**e, "_longueur": e["fin"] - e["debut"]})
    return [{k: v for k, v in e.items() if k != "_longueur"} for e in fusion]


def resoudre_reference(espace: str | Path, reference: str | None) -> tuple[str, list[str]]:
    """Decide whose annotations serve as the reference of the measurement.

    Arguments:
        espace: Working folder.
        reference: ``None`` (the only annotator), an annotator name, ``union`` or ``intersection``.

    Returns:
        The mode (``annotateur``, ``union`` or ``intersection``) and the annotators involved.

    Raises:
        ReferenceAmbigue: If several annotators reviewed documents and none was chosen.
        ErreurMesure: If ``union`` or ``intersection`` is asked with fewer than two annotators.
    """
    actifs = annotateurs_actifs(espace)
    if reference in (None, ""):
        if len(actifs) > 1:
            raise ReferenceAmbigue(actifs)
        return "annotateur", [actifs[0] if actifs else ANNOTATEUR_DEFAUT]
    if reference in ("union", "intersection"):
        if len(actifs) < 2:
            raise ErreurMesure(f"« {reference} » demande au moins deux annotateurs ayant relu des documents.")
        return reference, actifs
    return "annotateur", [normaliser_annotateur(reference)]


def _documents_annotes(
    espace: str | Path, partiel: bool = False, reference: str | None = None,
) -> tuple[list[dict], list[str]]:
    """Prepare the reviewed documents in the format expected by the benchmark and the report.

    With several annotators, a document counts as reviewed only when every
    annotator involved in the reference has confirmed it.
    """
    manifeste = lire_manifeste(espace)
    mode, noms = resoudre_reference(espace, reference)
    annotations = {
        meta["id"]: [lire_annotation(espace, meta["id"], nom) for nom in noms]
        for meta in manifeste["documents"]
    }
    restants = [d for d, anns in annotations.items() if not all(a.get("relu") for a in anns)]
    if restants and not partiel:
        raise ExportIncomplet(restants)
    docs = []
    for meta in manifeste["documents"]:
        doc_id = meta["id"]
        anns = annotations[doc_id]
        if not all(a.get("relu") for a in anns):
            continue
        document = lire_document(espace, doc_id)
        autorises = _types_autorises(manifeste, document)
        longueur = len(document["texte"])
        listes = [normaliser_entites(a.get("entites") or [], longueur, autorises) for a in anns]
        entites = normaliser_entites(
            listes[0] if len(listes) == 1 else _fusionner(listes, mode), longueur, autorises,
        )
        docs.append({
            "id": doc_id,
            "texte": document["texte"],
            "format": meta.get("format", document.get("format", "")),
            "entites": entites,
        })
    if not docs:
        raise AucunDocumentImportable("Aucun document relu : il n'y a rien à exporter.")
    return docs, restants


def exporter_jsonl(
    espace: str | Path,
    sortie: str | Path | None = None,
    partiel: bool = False,
    reference: str | None = None,
) -> dict:
    """Write a JSONL file directly accepted by ``python -m sas.banc --docs``.

    Arguments:
        espace: Working folder containing the annotations.
        sortie: File to write, or ``None`` for ``donnees/export/annotes.jsonl``.
        partiel: Export only the reviewed documents instead of refusing the export.
        reference: Annotator name, ``union`` or ``intersection``; ``None`` when a single annotator reviewed.

    Returns:
        File path, number of exported documents and completeness state.

    Raises:
        ExportIncomplet: If some documents are not reviewed and ``partiel`` is false.
        AucunDocumentImportable: If no reviewed document is available.
    """
    docs, restants = _documents_annotes(espace, partiel=partiel, reference=reference)
    if sortie is None:
        chemin = dossier_donnees(espace) / SOUS_EXPORT / EXPORT_DEFAUT
    else:
        chemin = Path(sortie).expanduser()
        if not chemin.is_absolute():
            chemin = (Path.cwd() / chemin).resolve()
    lignes = [
        json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        for doc in docs
    ]
    _ecrire_texte(chemin, "\n".join(lignes) + "\n")
    return {
        "sortie": str(chemin),
        "documents": len(docs),
        "partiel": bool(partiel and restants),
        "restants": len(restants),
    }


def _compter_fichiers(dossier: Path) -> int:
    """Recursively count the files of a folder, or return zero if it does not exist."""
    if not dossier.exists():
        return 0
    return sum(1 for p in dossier.rglob("*") if p.is_file())


def purger_espace(espace: str | Path, tout: bool = False, confirme: bool = False) -> dict:
    """Delete the imported documents, annotations and local exports.

    By default, only the aggregated reports (without real values) are kept.
    With ``tout=True``, the reports folder is also deleted.

    Arguments:
        espace: Working folder to purge.
        tout: Also delete the ``rapports`` folder and the root folder if it becomes empty.
        confirme: Mandatory explicit confirmation to launch the deletion.

    Returns:
        Deleted items, number of erased files, kept reports and remaining
        items in the workspace.

    Raises:
        PurgeNonConfirmee: If ``confirme`` is false.
    """
    if not confirme:
        raise PurgeNonConfirmee("La purge exige une confirmation explicite.")
    racine = espace_resolu(espace)
    cibles = [racine / DOSSIER_DONNEES]
    if tout:
        cibles.append(racine / DOSSIER_RAPPORTS)
    supprimes: list[str] = []
    fichiers = 0
    for cible in cibles:
        if cible.is_symlink():
            fichiers += 1 if cible.is_file() else 0
            cible.unlink()
            supprimes.append(str(cible))
        elif cible.exists():
            fichiers += _compter_fichiers(cible)
            shutil.rmtree(cible)
            supprimes.append(str(cible))
    reste = []
    if racine.exists():
        reste = sorted(p.name for p in racine.iterdir())
        if tout and not reste:
            racine.rmdir()
    rapports = []
    dossier_rap = racine / DOSSIER_RAPPORTS
    if dossier_rap.exists():
        rapports = sorted(p.name for p in dossier_rap.iterdir() if p.is_file())
    return {
        "espace": str(racine),
        "supprimes": supprimes,
        "fichiers_supprimes": fichiers,
        "rapports_conserves": rapports,
        "reste": reste,
    }
