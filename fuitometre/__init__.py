"""Local measurement of residual leaks in a pseudonymization pipeline.

Fuitomètre imports a folder of documents, has each text reviewed and annotated
by a person, then measures what the Sas still lets through. All real data stays
on the client machine: the tool makes no network call and the report delivered
to the IT department and the DPO contains only aggregates.

The full workflow is described in :mod:`fuitometre.espace`,
:mod:`fuitometre.extraction`, :mod:`fuitometre.rapport` and
:mod:`fuitometre.cli`. The ``sas.mesure`` package remains a compatibility alias.

Example:
    >>> from fuitometre import importer_dossier, generer_rapport
    >>> manifeste = importer_dossier("documents_client", "espace-fuitometre")
    >>> rapport = generer_rapport("espace-fuitometre")
"""
from __future__ import annotations

__version__ = "0.2.0"

from .espace import (
    AnnotationInvalide,
    AucunDocumentImportable,
    DocumentIntrouvable,
    ErreurMesure,
    EspaceOccupe,
    EspaceVide,
    ExportIncomplet,
    PurgeNonConfirmee,
    charger_document,
    enregistrer_annotation,
    exporter_jsonl,
    importer_dossier,
    lire_manifeste,
    lister_documents,
    purger_espace,
    resume_annotations,
)
from .extraction import ErreurExtraction, ResultatExtraction, extraire_document
from .fictifs import generer_documents_fictifs
from .rapport import construire_statistiques, generer_rapport, rendre_rapport_html

__all__ = [
    "AnnotationInvalide",
    "AucunDocumentImportable",
    "DocumentIntrouvable",
    "ErreurExtraction",
    "ErreurMesure",
    "EspaceOccupe",
    "EspaceVide",
    "ExportIncomplet",
    "PurgeNonConfirmee",
    "ResultatExtraction",
    "charger_document",
    "construire_statistiques",
    "enregistrer_annotation",
    "exporter_jsonl",
    "extraire_document",
    "generer_documents_fictifs",
    "generer_rapport",
    "importer_dossier",
    "lire_manifeste",
    "lister_documents",
    "purger_espace",
    "rendre_rapport_html",
    "resume_annotations",
]


def creer_app(espace, annotateur=None, port=8765, jeton=None):
    """Build the local annotation application without importing FastAPI at load time.

    Arguments:
        espace: Workspace folder containing the imported documents and their annotations.
        annotateur: Name of the person annotating.
        port: Port the browser uses, checked in the ``Host`` header.
        jeton: Token required by the API; random if omitted (``app.state.jeton``).

    Returns:
        FastAPI application serving the local page on the loopback interface only.
    """
    from .web import creer_app as _creer_app

    return _creer_app(espace, annotateur, port=port, jeton=jeton)
