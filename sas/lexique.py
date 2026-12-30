"""Prénoms connus et fréquence des mots français, pour distinguer « Fleur » de « une fleur ».

La liste des prénoms provient de Faker (MIT) et la fréquence des mots de
wordfreq (données CC BY-SA 4.0). Ces deux ressources restent locales et évitent
de confondre un nom propre avec un mot courant du français.
"""
from __future__ import annotations

import unicodedata
from functools import lru_cache
from pathlib import Path

from wordfreq import zipf_frequency


def cle(mot: str) -> str:
    """Forme sans casse ni accents."""
    return "".join(c for c in unicodedata.normalize("NFD", mot.casefold()) if not unicodedata.combining(c))


# Entrées de la liste qui sont surtout des mots français.
PAS_DES_PRENOMS = set("""les elle son france sera paris cas mal ville saint bas aura belle long mars art beau mai avis avril chance
justice lien ami cher demi sol page porter unique lundi con signe york maire mari lance champ maman vide rome don star mille
canal cap orange par van ben prince mat""".split())

PRENOMS_CONNUS = {cle(l) for l in (Path(__file__).parent / "lexiques" / "prenoms.txt").read_text(encoding="utf-8").splitlines()
                  if l and not l.startswith("#")} - PAS_DES_PRENOMS


@lru_cache(maxsize=100_000)
def frequence(mot: str) -> float:
    """Fréquence d'un mot en français sur une échelle de Zipf, mise en cache."""
    return zipf_frequency(mot.casefold(), "fr")


def est_prenom(mot: str) -> bool:
    """Indique si un mot est un prénom connu, y compris composé avec un trait d'union."""
    return cle(mot) in PRENOMS_CONNUS or ("-" in mot and any(cle(p) in PRENOMS_CONNUS for p in mot.split("-")))
