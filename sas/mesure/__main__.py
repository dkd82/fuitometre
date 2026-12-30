"""Point d'entrée de compatibilité pour l'ancienne commande ``python -m sas.mesure``."""
from __future__ import annotations

from fuitometre.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
