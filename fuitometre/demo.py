"""Démo fictive complète, reproductible en une commande.

La démo génère un corpus strictement fictif, l'importe, simule la relecture
humaine, écrit l'export JSONL et produit un rapport marqué « Exemple fictif ».
Elle ne lit aucun document réel et ne fait aucun appel réseau.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from .espace import (
    charger_document,
    enregistrer_annotation,
    espace_resolu,
    exporter_jsonl,
    importer_dossier,
)
from .fictifs import generer_documents_fictifs
from .rapport import generer_rapport


def executer_demo(espace: str | Path, pack: str = "rh") -> dict:
    """Importe, annote et mesure un corpus fictif, puis écrit le rapport.

    L'espace de démonstration est réinitialisé à chaque exécution. Une référence
    interne absente des propositions du Sas est ajoutée pendant la relecture
    simulée, afin d'illustrer une fuite résiduelle mesurée.

    Arguments :
        espace: Dossier de travail de la démonstration.
        pack: Pack de détection du Sas à utiliser.

    Retours :
        Chemins de l'espace, de l'export, du HTML et du JSON, avec les
        statistiques agrégées du rapport.
    """
    with tempfile.TemporaryDirectory(prefix="fuitometre-demo-source-") as dossier_temporaire:
        source = generer_documents_fictifs(Path(dossier_temporaire) / "documents")
        manifeste = importer_dossier(source, espace, pack=pack, remplacer=True)
        for meta in manifeste["documents"]:
            document = charger_document(espace, meta["id"])
            entites = [dict(e) for e in document["propositions"]]
            # Le Sas rate cette référence : la relecture humaine la rajoute,
            # ce qui donne un exemple de fuite résiduelle mesurée.
            if "REF-7741" in document["texte"]:
                debut = document["texte"].index("REF-7741")
                fin = debut + len("REF-7741")
                if not any(debut < e["fin"] and e["debut"] < fin for e in entites):
                    entites.append({"type": "MATRICULE", "debut": debut, "fin": fin})
            enregistrer_annotation(espace, meta["id"], entites, True)
        export = exporter_jsonl(espace)
        rapport = generer_rapport(espace, pack=pack, fictif=True)
    return {
        "espace": str(espace_resolu(espace)),
        "jsonl": export["sortie"],
        "html": rapport["html"],
        "json": rapport["json"],
        "statistiques": rapport["statistiques"],
    }
