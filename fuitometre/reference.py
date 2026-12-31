"""Quality checks on the human reference.

An annotator can mark a value once and miss it elsewhere in the same document.
That omission lowers the measured leak rate, since the tool is judged against
an incomplete reference. This module counts such occurrences, without keeping
any value: only counters reach the report.
"""
from __future__ import annotations

import re

from sas.banc import plier

LONGUEUR_MIN = 3


def occurrences_non_annotees(texte: str, entites: list[dict]) -> int:
    """Count the occurrences of an annotated value that are not annotated in the same text.

    The comparison ignores case, accents, spacing and punctuation between words.
    Values shorter than three letters are ignored, since they would match ordinary words.

    Arguments:
        texte: Text of the document.
        entites: Annotated entities ``{"type", "debut", "fin"}``.

    Returns:
        Number of occurrences of an annotated value outside every annotated entity.
    """
    valeurs = set()
    for e in entites:
        mots = tuple(re.findall(r"\w+", plier(texte[e["debut"]:e["fin"]])))
        if len("".join(mots)) >= LONGUEUR_MIN:
            valeurs.add(mots)
    if not valeurs:
        return 0
    reste, pos = "", 0
    for e in sorted(entites, key=lambda x: x["debut"]):
        reste += texte[pos:e["debut"]] + "\x00"
        pos = e["fin"]
    reste = plier(reste + texte[pos:])
    total = 0
    for mots in valeurs:
        motif = r"(?<!\w)" + r"[^\w\x00]+".join(re.escape(m) for m in mots) + r"(?!\w)"
        total += len(re.findall(motif, reste))
    return total
