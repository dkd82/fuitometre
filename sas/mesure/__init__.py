"""Alias de compatibilité de l'ancien paquet ``sas.mesure``.

Toutes les fonctions publiques de Fuitomètre restent importables depuis
``sas.mesure``. Les sous-modules historiques sont rattachés aux modules
canoniques pour ne pas dupliquer le code.
"""
from __future__ import annotations

import importlib
import sys

from fuitometre import *
from fuitometre import __all__ as __all__
from fuitometre import creer_app as creer_app

for _sous_module in ("cli", "espace", "extraction", "rapport", "web"):
    sys.modules.setdefault(
        f"{__name__}.{_sous_module}",
        importlib.import_module(f"fuitometre.{_sous_module}"),
    )
