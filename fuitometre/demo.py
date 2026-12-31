"""Complete fictitious demo, reproducible in a single command.

The demo generates a strictly fictitious corpus, imports it, simulates human
review, writes the JSONL export and produces a report marked "Exemple fictif".
It reads no real document and makes no network call.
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
    """Import, annotate and measure a fictitious corpus, then write the report.

    The demo workspace is reset on each run. An internal reference missing from
    the Sas proposals is added during the simulated review, in order to
    illustrate a measured residual leak.

    Arguments:
        espace: Working folder of the demo.
        pack: Sas detection pack to use.

    Returns:
        Paths of the workspace, the export, the HTML and the JSON, with the
        aggregated statistics of the report.
    """
    with tempfile.TemporaryDirectory(prefix="fuitometre-demo-source-") as dossier_temporaire:
        source = generer_documents_fictifs(Path(dossier_temporaire) / "documents")
        manifeste = importer_dossier(source, espace, pack=pack, remplacer=True, echantillon="choisi")
        for meta in manifeste["documents"]:
            document = charger_document(espace, meta["id"])
            entites = [dict(e) for e in document["propositions"]]
            # The Sas misses this reference: human review adds it back,
            # which gives an example of a measured residual leak.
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
