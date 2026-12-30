"""Agreement between two annotators who reviewed the same documents.

The measured leak rate rests on the human annotation. When two people review
the same sample, their agreement tells how solid that reference is. The result
contains only counts and rates: no text, no value, no document identifier.

Two views are given:

* a word-level Cohen's kappa, where each word of each document is labelled with
  the type of the entity covering it, or ``O`` when it is not annotated;
* an entity-level F-score, once with exact boundaries and once with any overlap
  of the same type.

Example:
    >>> from fuitometre.accord import calculer_accord
    >>> accord = calculer_accord("espace-fuitometre", "marie", "karim")
    >>> accord["kappa"]
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .espace import (
    ErreurMesure,
    lire_annotation,
    lire_document,
    lire_manifeste,
    normaliser_annotateur,
)

HORS_ENTITE = "O"


def interpretation(kappa: float | None) -> str:
    """Read a kappa value on the Landis and Koch scale, in French."""
    if kappa is None:
        return "sans objet"
    if kappa < 0:
        return "inférieur au hasard"
    for borne, libelle in ((0.20, "faible"), (0.40, "passable"), (0.60, "modéré"), (0.80, "substantiel")):
        if kappa <= borne:
            return libelle
    return "quasi parfait"


def _etiquettes(texte: str, entites: list[dict]) -> list[str]:
    """Label every word of a text with the type of the entity that covers it."""
    etiquettes = []
    for m in re.finditer(r"\w+", texte):
        etiquette = HORS_ENTITE
        for e in entites:
            if m.start() < e["fin"] and e["debut"] < m.end():
                etiquette = e["type"]
                break
        etiquettes.append(etiquette)
    return etiquettes


def _kappa(paires: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa for nominal labels, or ``None`` when it is undefined."""
    n = len(paires)
    if not n:
        return None
    observe = sum(a == b for a, b in paires) / n
    freq_a, freq_b = Counter(a for a, _ in paires), Counter(b for _, b in paires)
    attendu = sum(freq_a[k] * freq_b[k] for k in freq_a) / (n * n)
    if attendu >= 1:
        return 1.0 if observe == 1 else None
    return round((observe - attendu) / (1 - attendu), 4)


def _f1(vrais: int, a: int, b: int) -> float | None:
    """F-score from the number of matches and the sizes of both sets."""
    if not a and not b:
        return None
    return round(2 * vrais / (a + b), 4)


def calculer_accord(espace: str | Path, annotateur_a: str, annotateur_b: str) -> dict:
    """Compare the annotations of two annotators on the documents both confirmed.

    Arguments:
        espace: Working folder.
        annotateur_a: First annotator name.
        annotateur_b: Second annotator name.

    Returns:
        Aggregated agreement: documents compared, kappa and its reading, entity
        F-scores (exact and overlapping), per-type F-score and the number of
        documents on which the two annotations are identical.

    Raises:
        ErreurMesure: If the two names are the same or no document was confirmed by both.
    """
    a, b = normaliser_annotateur(annotateur_a), normaliser_annotateur(annotateur_b)
    if a == b:
        raise ErreurMesure("Il faut deux annotateurs différents pour calculer un accord.")
    manifeste = lire_manifeste(espace)
    paires: list[tuple[str, str]] = []
    n_a = n_b = exacts = recouvrements = identiques = comparees = 0
    par_type: dict[str, list[int]] = {}
    for meta in manifeste["documents"]:
        ann_a, ann_b = lire_annotation(espace, meta["id"], a), lire_annotation(espace, meta["id"], b)
        if not (ann_a.get("relu") and ann_b.get("relu")):
            continue
        comparees += 1
        texte = lire_document(espace, meta["id"])["texte"]
        ents_a, ents_b = ann_a["entites"], ann_b["entites"]
        paires += list(zip(_etiquettes(texte, ents_a), _etiquettes(texte, ents_b), strict=True))
        cles_a = {(e["type"], e["debut"], e["fin"]) for e in ents_a}
        cles_b = {(e["type"], e["debut"], e["fin"]) for e in ents_b}
        identiques += cles_a == cles_b
        n_a += len(ents_a)
        n_b += len(ents_b)
        exacts += len(cles_a & cles_b)
        for e in ents_a:
            stats = par_type.setdefault(e["type"], [0, 0, 0])
            stats[0] += 1
            if any(o["type"] == e["type"] and o["debut"] < e["fin"] and e["debut"] < o["fin"] for o in ents_b):
                recouvrements += 1
                stats[2] += 1
        for e in ents_b:
            par_type.setdefault(e["type"], [0, 0, 0])[1] += 1
    if not comparees:
        raise ErreurMesure("Aucun document n'a été relu et confirmé par les deux annotateurs.")
    kappa = _kappa(paires)
    return {
        "annotateurs": [a, b],
        "documents_compares": comparees,
        "documents_identiques": identiques,
        "mots_compares": len(paires),
        "kappa": kappa,
        "interpretation": interpretation(kappa),
        "entites": {
            "annotateur_a": n_a,
            "annotateur_b": n_b,
            "f1_exact": _f1(exacts, n_a, n_b),
            "f1_recouvrement": _f1(recouvrements, n_a, n_b),
        },
        "par_type": [
            {"type": t, "annotateur_a": v[0], "annotateur_b": v[1], "f1_recouvrement": _f1(v[2], v[0], v[1])}
            for t, v in sorted(par_type.items())
        ],
    }
