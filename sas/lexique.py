"""Known first names and French word frequency, to distinguish "Fleur" from "une fleur".

The first-name list comes from Faker (MIT) and the word frequency from
wordfreq (CC BY-SA 4.0 data). Both resources stay local and avoid
confusing a proper name with a common French word.
"""
from __future__ import annotations

import unicodedata
from functools import lru_cache
from pathlib import Path

from wordfreq import zipf_frequency


def cle(mot: str) -> str:
    """Form without case or accents."""
    return "".join(c for c in unicodedata.normalize("NFD", mot.casefold()) if not unicodedata.combining(c))


# Entries in the list that are mainly French words.
PAS_DES_PRENOMS = set("""les elle son france sera paris cas mal ville saint bas aura belle long mars art beau mai avis avril chance
justice lien ami cher demi sol page porter unique lundi con signe york maire mari lance champ maman vide rome don star mille
canal cap orange par van ben prince mat""".split())

PRENOMS_CONNUS = {cle(l) for l in (Path(__file__).parent / "lexiques" / "prenoms.txt").read_text(encoding="utf-8").splitlines()
                  if l and not l.startswith("#")} - PAS_DES_PRENOMS


@lru_cache(maxsize=100_000)
def frequence(mot: str) -> float:
    """Frequency of a French word on a Zipf scale, cached."""
    return zipf_frequency(mot.casefold(), "fr")


def est_prenom(mot: str) -> bool:
    """Indicates whether a word is a known first name, including hyphenated compounds."""
    return cle(mot) in PRENOMS_CONNUS or ("-" in mot and any(cle(p) in PRENOMS_CONNUS for p in mot.split("-")))
