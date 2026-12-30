"""Espace local de mesure : import, annotations, export JSONL et purge.

Toutes les données réelles (textes extraits, annotations, exports) restent sous
``<espace>/donnees``. Les rapports agrégés sont écrits sous ``<espace>/rapports``
et ne contiennent aucune valeur réelle.

Le module expose le cycle de vie complet d'un espace de travail :
:func:`importer_dossier` crée les documents et les propositions du Sas,
:func:`lister_documents`, :func:`charger_document` et
:func:`enregistrer_annotation` servent la page locale,
:func:`exporter_jsonl` produit le format du banc et :func:`purger_espace`
supprime les données réelles à la fin de la mesure.

Exemple :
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
MOTIF_TYPE = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")


class ErreurMesure(Exception):
    """Erreur fonctionnelle destinée à être affichée telle quelle à l'utilisateur."""


class EspaceOccupe(ErreurMesure):
    """L'espace contient déjà un import et doit être réinitialisé ou remplacé."""


class EspaceVide(ErreurMesure):
    """Aucun manifeste d'import n'a été trouvé dans l'espace."""


class DocumentIntrouvable(ErreurMesure):
    """L'identifiant de document demandé n'existe pas ou n'est pas valide."""


class AnnotationInvalide(ErreurMesure):
    """Les entités fournies violent le format attendu ou se chevauchent."""


class ExportIncomplet(ErreurMesure):
    """Des documents importés n'ont pas encore été relus avant l'export ou le rapport."""

    def __init__(self, restants: list[str]):
        """Mémorise les identifiants non relus et construit un message lisible."""
        self.restants = restants
        super().__init__(
            f"{len(restants)} document(s) ne sont pas encore relus : "
            + ", ".join(restants[:10])
            + ("..." if len(restants) > 10 else "")
        )


class PurgeNonConfirmee(ErreurMesure):
    """La purge a été demandée sans confirmation explicite."""


class AucunDocumentImportable(ErreurMesure):
    """Le dossier source ne contient aucun document exploitable."""


def maintenant() -> str:
    """Renvoie l'horodatage courant en UTC au format ISO 8601, à la seconde."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def espace_resolu(espace: str | Path) -> Path:
    """Résout et normalise le chemin absolu d'un espace de travail."""
    return Path(espace).expanduser().resolve()


def dossier_donnees(espace: str | Path) -> Path:
    """Renvoie le dossier qui contient toutes les données réelles de l'espace."""
    return espace_resolu(espace) / DOSSIER_DONNEES


def dossier_rapports(espace: str | Path) -> Path:
    """Renvoie le dossier des rapports agrégés, conservables sans risque."""
    return espace_resolu(espace) / DOSSIER_RAPPORTS


def chemin_manifeste(espace: str | Path) -> Path:
    """Renvoie le chemin du manifeste d'import de l'espace."""
    return dossier_donnees(espace) / FICHIER_MANIFESTE


def _lire_json(chemin: Path):
    """Lit un fichier JSON encodé en UTF-8."""
    return json.loads(chemin.read_text(encoding="utf-8"))


def _ecrire_json(chemin: Path, donnees) -> None:
    """Écrit un JSON UTF-8 de façon atomique en remplaçant le fichier d'un seul coup."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_name(f".{chemin.name}.{uuid.uuid4().hex}.tmp")
    temporaire.write_text(json.dumps(donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporaire, chemin)


def _ecrire_texte(chemin: Path, texte: str) -> None:
    """Écrit un fichier texte UTF-8 de façon atomique."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_name(f".{chemin.name}.{uuid.uuid4().hex}.tmp")
    temporaire.write_text(texte, encoding="utf-8")
    os.replace(temporaire, chemin)


def lire_manifeste(espace: str | Path, exiger: bool = True) -> dict:
    """Lit et valide le manifeste d'import d'un espace.

    Arguments :
        espace: Dossier de travail à lire.
        exiger: Lève une erreur si le manifeste est absent au lieu de renvoyer un dictionnaire vide.

    Retours :
        Manifeste contenant la liste des documents et les fichiers signalés.

    Lève :
        EspaceVide: Si aucun import n'existe et que ``exiger`` est vrai.
        ErreurMesure: Si le manifeste est illisible ou a une structure invalide.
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
    """Renvoie le chemin du document après validation de son identifiant."""
    if not re.fullmatch(r"doc-\d{4,}", str(doc_id)):
        raise DocumentIntrouvable(f"Identifiant de document invalide : {doc_id!r}.")
    return dossier_donnees(espace) / SOUS_DOCUMENTS / f"{doc_id}.json"


def _chemin_annotation(espace: str | Path, doc_id: str) -> Path:
    """Renvoie le chemin de l'annotation après validation de l'identifiant du document."""
    if not re.fullmatch(r"doc-\d{4,}", str(doc_id)):
        raise DocumentIntrouvable(f"Identifiant de document invalide : {doc_id!r}.")
    return dossier_donnees(espace) / SOUS_ANNOTATIONS / f"{doc_id}.json"


def _meta_document(manifeste: dict, doc_id: str) -> dict:
    """Retrouve les métadonnées d'un document dans le manifeste."""
    for meta in manifeste["documents"]:
        if meta.get("id") == doc_id:
            return meta
    raise DocumentIntrouvable(f"Document inconnu : {doc_id}.")


def _est_dans(chemin: Path, dossier: Path) -> bool:
    """Indique si un chemin se trouve à l'intérieur d'un dossier donné."""
    try:
        chemin.resolve().relative_to(dossier.resolve())
        return True
    except (ValueError, OSError):
        return False


def _types_autorises(manifeste: dict, document: dict | None = None) -> set[str]:
    """Construit l'ensemble des types d'entité acceptés pour un import."""
    types = set(TYPES_ANNOTATION)
    types.update(manifeste.get("types_proposes") or [])
    for e in (document or {}).get("propositions") or []:
        if isinstance(e, dict) and isinstance(e.get("type"), str):
            types.add(e["type"])
    return types


def normaliser_entites(entites, longueur: int, types_autorises: set[str] | None = None) -> list[dict]:
    """Valide et trie les entités. Refuse les positions hors texte et les chevauchements.

    Arguments :
        entites: Liste de dictionnaires ``{"type", "debut", "fin"}``.
        longueur: Longueur du texte annoté, en caractères.
        types_autorises: Types acceptés, ou ``None`` pour les types par défaut.

    Retours :
        Entités normalisées et triées par position, positions en caractères et fin exclue.

    Lève :
        AnnotationInvalide: Si une entité est mal formée, hors du texte, de type
            inconnu ou si deux entités se chevauchent.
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
    """Exécute le détecteur et convertit ses entités en propositions normalisées."""
    try:
        brutes = detecteur.detecte(texte)
    except Exception as e:  # noqa: BLE001 - le document reste importable, le problème est signalé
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
    """Liste les fichiers du dossier source sans entrer dans l'espace de travail ni lire les verrous Office."""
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
) -> dict:
    """Importe un dossier local et crée les propositions du Sas pour chaque document.

    Les fichiers non pris en charge, vides, illisibles ou probablement scannés
    ne sont pas importés comme documents annotables : ils sont listés dans le
    manifeste avec leur raison.

    Arguments :
        source: Dossier local contenant les documents à mesurer.
        espace: Dossier de travail à créer ou à réinitialiser.
        pack: Pack de détection du Sas (``rh`` par défaut ou fichier YAML).
        remplacer: Autorise la suppression d'un import existant dans l'espace.
        detecteur: Instance de détecteur déjà chargée, ou ``None`` pour en créer une.

    Retours :
        Manifeste de l'import, avec les documents retenus et les fichiers signalés.

    Lève :
        ErreurMesure: Si le dossier source est invalide ou se trouve dans les données de l'outil.
        EspaceOccupe: Si l'espace contient déjà des données sans ``remplacer``.
        AucunDocumentImportable: Si aucun fichier du dossier n'est exploitable.
    """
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
        (donnees / sous).mkdir(parents=True, exist_ok=True)

    if detecteur is None:
        detecteur = Detecteur(pack)

    manifeste = {
        "version": 1,
        "cree": maintenant(),
        "source": str(source),
        "pack": detecteur.pack,
        "mode_detection": detecteur.mode,
        "types_proposes": [],
        "documents": [],
        "scannes": [],
        "vides": [],
        "erreurs": [],
        "ignores": [],
    }
    types_proposes: set[str] = set()
    numero = 0
    for chemin in fichiers:
        relatif = chemin.relative_to(source).as_posix()
        fmt = format_fichier(chemin)
        if fmt is None:
            manifeste["ignores"].append({"source": relatif, "raison": "Format non pris en charge."})
            continue
        try:
            resultat = extraire_document(chemin)
        except ErreurExtraction as e:
            manifeste["erreurs"].append({"source": relatif, "format": fmt, "raison": str(e)})
            continue
        except Exception as e:  # noqa: BLE001 - fichier exotique : on continue et on signale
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
        propositions, avertissements = _detecter_propositions(texte, detecteur)
        types_proposes.update(e["type"] for e in propositions)
        document = {
            "id": doc_id,
            "format": fmt,
            "source": relatif,
            "texte": texte,
            "propositions": propositions,
            "pages": resultat.pages,
            "pages_vides": resultat.pages_vides,
            "cree": maintenant(),
        }
        annotation = {
            "id": doc_id,
            "relu": False,
            "entites": propositions,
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
            "nb_propositions": len(propositions),
            "avertissements": avertissements,
        })

    manifeste["types_proposes"] = sorted(types_proposes)
    manifeste["termine"] = maintenant()
    _ecrire_json(chemin_manifeste(espace), manifeste)
    return manifeste


def lister_documents(espace: str | Path) -> list[dict]:
    """Liste les documents importés avec leur statut de relecture et leur nombre d'entités."""
    manifeste = lire_manifeste(espace)
    resultat = []
    for meta in manifeste["documents"]:
        doc_id = meta["id"]
        annotation = lire_annotation(espace, doc_id)
        resultat.append({
            **meta,
            "relu": bool(annotation.get("relu")),
            "nb_entites": len(annotation.get("entites") or []),
            "modifie": annotation.get("modifie"),
        })
    return resultat


def lire_document(espace: str | Path, doc_id: str) -> dict:
    """Lit le texte, le format et les propositions enregistrés pour un document."""
    manifeste = lire_manifeste(espace)
    _meta_document(manifeste, doc_id)
    chemin = _chemin_document(espace, doc_id)
    if not chemin.exists():
        raise DocumentIntrouvable(f"Fichier de document manquant : {doc_id}.")
    try:
        return _lire_json(chemin)
    except (OSError, ValueError) as e:
        raise ErreurMesure(f"Document illisible : {doc_id}.") from e


def lire_annotation(espace: str | Path, doc_id: str) -> dict:
    """Lit l'annotation d'un document, ou renvoie une annotation vide si elle n'existe pas encore."""
    manifeste = lire_manifeste(espace)
    _meta_document(manifeste, doc_id)
    chemin = _chemin_annotation(espace, doc_id)
    if not chemin.exists():
        return {"id": doc_id, "relu": False, "entites": [], "modifie": None}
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


def charger_document(espace: str | Path, doc_id: str) -> dict:
    """Assemble les données complètes d'un document pour la page d'annotation.

    Retours :
        Texte, format, source, propositions du Sas, entités retenues et statut de
        relecture, prêts à être renvoyés en JSON.
    """
    manifeste = lire_manifeste(espace)
    meta = _meta_document(manifeste, doc_id)
    document = lire_document(espace, doc_id)
    annotation = lire_annotation(espace, doc_id)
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


def enregistrer_annotation(espace: str | Path, doc_id: str, entites, relu: bool) -> dict:
    """Valide et enregistre l'annotation corrigée d'un document.

    Arguments :
        espace: Dossier de travail de l'import.
        doc_id: Identifiant du document à annoter.
        entites: Entités retenues par l'annotateur.
        relu: Vrai uniquement après relecture complète et confirmation explicite.

    Retours :
        Annotation enregistrée, complétée par les informations d'affichage du document.

    Lève :
        AnnotationInvalide: Si ``relu`` n'est pas un booléen ou si les entités sont invalides.
        DocumentIntrouvable: Si le document n'appartient pas à l'espace.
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
    _ecrire_json(_chemin_annotation(espace, doc_id), annotation)
    return {
        **annotation,
        "format": meta.get("format"),
        "source": meta.get("source"),
        "texte": texte,
        "propositions": document.get("propositions") or [],
        "pages": document.get("pages"),
        "pages_vides": document.get("pages_vides", 0),
    }


def resume_annotations(espace: str | Path) -> dict:
    """Résume la progression de la relecture et les points signalés à l'import.

    Retours :
        Total, nombre de documents relus et restants, formats, fichiers écartés,
        types disponibles et statut de chaque document.
    """
    manifeste = lire_manifeste(espace)
    documents = lister_documents(espace)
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
        "types": sorted(types),
        "documents": documents,
    }


def _documents_annotes(espace: str | Path, partiel: bool = False) -> tuple[list[dict], list[str]]:
    """Prépare les documents relus au format attendu par le banc et le rapport."""
    manifeste = lire_manifeste(espace)
    annotations = {meta["id"]: lire_annotation(espace, meta["id"]) for meta in manifeste["documents"]}
    restants = [doc_id for doc_id, ann in annotations.items() if not ann.get("relu")]
    if restants and not partiel:
        raise ExportIncomplet(restants)
    docs = []
    for meta in manifeste["documents"]:
        doc_id = meta["id"]
        ann = annotations[doc_id]
        if not ann.get("relu"):
            continue
        document = lire_document(espace, doc_id)
        entites = normaliser_entites(
            ann.get("entites") or [],
            len(document["texte"]),
            _types_autorises(manifeste, document),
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
) -> dict:
    """Écrit un JSONL directement accepté par ``python -m sas.banc --docs``.

    Arguments :
        espace: Dossier de travail contenant les annotations.
        sortie: Fichier à écrire, ou ``None`` pour ``donnees/export/annotes.jsonl``.
        partiel: Exporte seulement les documents relus au lieu de refuser l'export.

    Retours :
        Chemin du fichier, nombre de documents exportés et état de complétude.

    Lève :
        ExportIncomplet: Si des documents ne sont pas relus et que ``partiel`` est faux.
        AucunDocumentImportable: Si aucun document relu n'est disponible.
    """
    docs, restants = _documents_annotes(espace, partiel=partiel)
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
    """Compte récursivement les fichiers d'un dossier, ou renvoie zéro s'il n'existe pas."""
    if not dossier.exists():
        return 0
    return sum(1 for p in dossier.rglob("*") if p.is_file())


def purger_espace(espace: str | Path, tout: bool = False, confirme: bool = False) -> dict:
    """Supprime les documents importés, annotations et exports locaux.

    Par défaut, seuls les rapports agrégés (sans valeurs réelles) sont conservés.
    Avec ``tout=True``, le dossier des rapports est aussi supprimé.

    Arguments :
        espace: Dossier de travail à purger.
        tout: Supprime aussi le dossier ``rapports`` et le dossier racine s'il devient vide.
        confirme: Confirmation explicite obligatoire pour lancer la suppression.

    Retours :
        Éléments supprimés, nombre de fichiers effacés, rapports conservés et
        éléments restants dans l'espace.

    Lève :
        PurgeNonConfirmee: Si ``confirme`` est faux.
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
