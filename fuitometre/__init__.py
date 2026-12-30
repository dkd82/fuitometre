"""Mesure locale des fuites résiduelles d'une chaîne de pseudonymisation.

Fuitomètre importe un dossier de documents, fait relire et annoter chaque texte
par une personne, puis mesure ce que le Sas laisse encore passer. Toutes les
données réelles restent sur la machine du client : l'outil n'effectue aucun appel
réseau et le rapport remis à la DSI et au DPO ne contient que des agrégats.

Le parcours complet est décrit dans :mod:`fuitometre.espace`,
:mod:`fuitometre.extraction`, :mod:`fuitometre.rapport` et
:mod:`fuitometre.cli`. Le paquet ``sas.mesure`` reste un alias de compatibilité.

Exemple :
    >>> from fuitometre import importer_dossier, generer_rapport
    >>> manifeste = importer_dossier("documents_client", "espace-fuitometre")
    >>> rapport = generer_rapport("espace-fuitometre")
"""
from __future__ import annotations

__version__ = "0.1.0"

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


def creer_app(espace):
    """Construit l'application locale d'annotation sans importer FastAPI au chargement.

    Arguments :
        espace: Dossier de travail contenant les documents importés et leurs annotations.

    Retours :
        Application FastAPI servant la page locale sur la boucle locale uniquement.
    """
    from .web import creer_app as _creer_app

    return _creer_app(espace)
