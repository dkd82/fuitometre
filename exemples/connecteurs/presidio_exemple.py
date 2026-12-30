"""Example connector for Microsoft Presidio (not run by the test suite).

Install ``presidio-analyzer``, ``presidio-anonymizer`` and a French spaCy model
on the same machine, then measure it with:

    fuitometre rapport --espace ./espace --connecteur "py:presidio_exemple:masque"

with ``exemples/connecteurs`` on the ``PYTHONPATH``. Presidio runs locally: do
not point it to a remote analysis service.
"""
from presidio_analyzer import AnalyzerEngine
from presidio_anonymizer import AnonymizerEngine

_ANALYSEUR = AnalyzerEngine()
_ANONYMISEUR = AnonymizerEngine()


def masque(texte: str) -> str:
    """Return the text anonymized by Presidio."""
    resultats = _ANALYSEUR.analyze(text=texte, language="fr")
    return _ANONYMISEUR.anonymize(text=texte, analyzer_results=resultats).text
