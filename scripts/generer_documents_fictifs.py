#!/usr/bin/env python3
"""Génère les documents strictement fictifs fournis avec Fuitomètre."""
from __future__ import annotations

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

from fuitometre.fictifs import generer_documents_fictifs

SORTIE = RACINE / "exemples" / "fuitometre" / "documents_fictifs"


def main() -> None:
    """Régénère le dossier des documents fictifs fournis avec le dépôt."""
    generer_documents_fictifs(SORTIE)
    print("Documents fictifs écrits dans", SORTIE)


if __name__ == "__main__":
    main()
