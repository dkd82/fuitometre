"""Compatibility alias for the old ``sas.mesure`` package.

All public functions of Fuitomètre remain importable from
``sas.mesure``. Historical submodules are attached to the canonical
modules to avoid duplicating code.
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
