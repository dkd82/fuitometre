"""Compatibility entry point for the old ``python -m sas.mesure`` command."""
from __future__ import annotations

from fuitometre.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
