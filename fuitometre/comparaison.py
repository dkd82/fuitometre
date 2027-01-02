"""Comparison of two aggregated reports to show progress over time.

The comparison reads the JSON files written next to the HTML reports. It only
handles aggregates, so it exposes no real value. Two intervals that do not
overlap are reported as a clear change; otherwise the change is flagged as not
significant.

Example:
    >>> from fuitometre.comparaison import comparer_fichiers
    >>> resultat = comparer_fichiers("avant.json", "apres.json")
    >>> resultat["verdict"]
"""
from __future__ import annotations

import json
from pathlib import Path


class RapportInvalide(ValueError):
    """Raised when a file is not an aggregated Fuitomètre report."""


class AttestationRefusee(ValueError):
    """Raised when ``--nouvel-echantillon`` is used although both measurements have the same fingerprint."""


def _charger(chemin: str | Path) -> dict:
    """Read an aggregated JSON report and check the fields the comparison needs."""
    try:
        stats = json.loads(Path(chemin).read_text(encoding="utf-8"))
        taux = stats["taux_fuite"]
        taux["taux_pourcent"], taux["ic95_pourcent"], taux["documents"]
        stats["par_type"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise RapportInvalide(f"{chemin} n'est pas un rapport agrégé Fuitomètre lisible.") from e
    return stats


def comparer(avant: dict, apres: dict, nouvel_echantillon: bool = False) -> dict:
    """Compare two sets of report aggregates.

    Arguments:
        avant: Aggregates of the earlier measurement.
        apres: Aggregates of the later measurement.
        nouvel_echantillon: The user declares that no document of the later sample was used
            to correct the tool. It is a declaration: the tool cannot check it.

    Returns:
        Dictionary with the rate change, per-type changes, whether the two
        measurements used the same sample, a plain-language verdict, and what
        the comparison allows to conclude (``lecture``, ``conclusion``).

        On the same sample (``verification_corrections``) the comparison only checks that
        the known leaks are fixed: ``preuve_generale`` is always false, because the tool
        was tuned on those very documents. On a different sample (``estimation_nouveau_taux``)
        it estimates the new rate, provided the sample was never used to correct the tool.
        Without a fingerprint on both sides (``indetermine``) nothing general is claimed.

        Different fingerprints do not prove a new sample: the fingerprint also changes when
        a document is added or removed, or when an annotation or a text is corrected. Without
        the declaration, the reading is ``echantillons_differents_recouvrement_inconnu`` and
        ``preuve_generale`` is false. With ``nouvel_echantillon`` the reading is
        ``estimation_nouveau_taux``, and ``attestation`` records that it was declared, not verified.

    Raises:
        AttestationRefusee: If ``nouvel_echantillon`` is set and the fingerprints are identical.
    """
    a, b = avant["taux_fuite"], apres["taux_fuite"]
    ta, tb = a["taux_pourcent"] or 0.0, b["taux_pourcent"] or 0.0
    delta = round(tb - ta, 2)
    separes = a["ic95_pourcent"][1] < b["ic95_pourcent"][0] or b["ic95_pourcent"][1] < a["ic95_pourcent"][0]
    emp_a = (avant.get("tracabilite") or {}).get("empreinte_jeu_mesure")
    emp_b = (apres.get("tracabilite") or {}).get("empreinte_jeu_mesure")
    meme_echantillon = bool(emp_a and emp_b and emp_a == emp_b)

    types_a = {t["type"]: t for t in avant["par_type"]}
    types_b = {t["type"]: t for t in apres["par_type"]}
    par_type = []
    for typ in sorted(set(types_a) | set(types_b)):
        x, y = types_a.get(typ), types_b.get(typ)
        fa = (x or {}).get("taux_fuite_pourcent")
        fb = (y or {}).get("taux_fuite_pourcent")
        par_type.append({
            "type": typ,
            "avant_pourcent": fa,
            "apres_pourcent": fb,
            "variation_points": None if fa is None or fb is None else round(fb - fa, 2),
        })

    sans_empreinte = not (emp_a and emp_b)
    if nouvel_echantillon and meme_echantillon:
        raise AttestationRefusee(
            "Les deux mesures ont la même empreinte : ce sont les mêmes documents avec les mêmes annotations, "
            "ce n'est donc pas un nouvel échantillon. Retirez --nouvel-echantillon, ou mesurez d'autres documents."
        )
    if delta < 0:
        sens = "baisse"
    elif delta > 0:
        sens = "hausse"
    else:
        sens = "stable"
    if meme_echantillon:
        lecture, preuve_generale = "verification_corrections", False
        verdict = f"Même échantillon : le taux passe de {ta:.1f} % à {tb:.1f} % ({delta:+.1f} point(s))."
        if sens == "baisse":
            conclusion = (
                "Sur les mêmes documents, cela permet de vérifier que les fuites connues sont corrigées. "
                "Ce n'est pas une preuve que le taux baisse en général : l'outil a été réglé sur ces mêmes documents, "
                "et l'intervalle de confiance ne vaut pas ici pour d'autres documents. "
                "Pour estimer le nouveau taux, mesurez un nouvel échantillon, jamais utilisé pour corriger."
            )
        elif sens == "hausse":
            conclusion = (
                "Sur les mêmes documents, le taux monte : une correction a pu créer de nouvelles fuites. "
                "À examiner avec la commande « fuites » avant toute autre conclusion."
            )
        else:
            conclusion = (
                "Sur les mêmes documents, le taux ne change pas : les fuites connues ne sont pas corrigées, ou rien n'a changé "
                "dans l'outil. Ce n'est pas non plus une preuve générale."
            )
    elif sans_empreinte:
        lecture, preuve_generale = "indetermine", False
        verdict = None
        conclusion = (
            "Au moins une des deux mesures n'a pas d'empreinte d'échantillon : on ne peut pas dire si c'est le même échantillon, "
            "et une déclaration --nouvel-echantillon ne peut pas être recoupée avec l'empreinte. "
            "Ce n'est pas une preuve générale, même avec cette déclaration. "
            "Pour conclure, il faut refaire la mesure avec la version actuelle (commande rapport) sur chacun des deux échantillons, "
            "afin que les deux rapports portent leur empreinte, puis relancer la comparaison."
        )
    elif nouvel_echantillon:
        lecture, preuve_generale = "estimation_nouveau_taux", separes
        verdict = None
        conclusion = (
            "Vous avez déclaré (option --nouvel-echantillon) qu'aucun document de ce second échantillon n'a jamais servi à corriger l'outil. "
            "C'est une déclaration, non vérifiée par Fuitomètre, qui ne peut pas la vérifier. "
            "Sous cette condition seulement, la comparaison estime le nouveau taux."
        )
    else:
        lecture, preuve_generale = "echantillons_differents_recouvrement_inconnu", False
        verdict = None
        conclusion = (
            "Échantillons différents, recouvrement inconnu : l'empreinte change aussi quand un document est ajouté ou retiré, "
            "ou qu'une annotation est corrigée, ce qui ne prouve pas un nouvel échantillon. Ce résultat n'est pas une preuve générale. "
            "Si aucun document n'a servi à corriger l'outil, refaites la comparaison avec --nouvel-echantillon (déclaration de votre part)."
        )
    if verdict is not None:
        pass
    elif lecture == "echantillons_differents_recouvrement_inconnu" or lecture == "indetermine":
        verdict = (
            "Taux de fuite inchangé." if sens == "stable"
            else f"{sens.capitalize()} apparente de {abs(delta):.1f} point(s) ; échantillons différents, recouvrement inconnu."
        )
    elif sens == "stable":
        verdict = "Taux de fuite inchangé."
    elif separes:
        verdict = f"{sens.capitalize()} du taux de fuite de {abs(delta):.1f} point(s), les intervalles de confiance ne se chevauchent pas."
    else:
        verdict = (
            f"{sens.capitalize()} apparente de {abs(delta):.1f} point(s), mais les intervalles de confiance "
            "se chevauchent : la différence n'est pas démontrée."
        )
    avertissements = []
    if not meme_echantillon:
        avertissements.append(
            "Les deux mesures ne portent pas la même empreinte d'échantillon (ou l'une n'en a pas) : "
            "la comparaison ne porte pas sur le même jeu relu, mais le recouvrement entre les deux reste inconnu."
        )
    if a.get("documents") != b.get("documents"):
        avertissements.append("Le nombre de documents analysés diffère entre les deux mesures.")
    return {
        "avant": {"date": avant.get("date"), "taux_pourcent": ta, "ic95_pourcent": a["ic95_pourcent"], "documents": a["documents"]},
        "apres": {"date": apres.get("date"), "taux_pourcent": tb, "ic95_pourcent": b["ic95_pourcent"], "documents": b["documents"]},
        "variation_points": delta,
        "sens": sens,
        "intervalles_disjoints": separes,
        "meme_echantillon": meme_echantillon,
        "par_type": par_type,
        "verdict": verdict,
        "lecture": lecture,
        "preuve_generale": preuve_generale,
        "conclusion": conclusion,
        "attestation": {"declaree": bool(nouvel_echantillon), "verifiee": False},
        "avertissements": avertissements,
    }


def comparer_fichiers(avant: str | Path, apres: str | Path, nouvel_echantillon: bool = False) -> dict:
    """Compare two aggregated JSON report files.

    Arguments:
        avant: Path of the earlier JSON report.
        apres: Path of the later JSON report.
        nouvel_echantillon: Declaration that the later sample never served to correct the tool.

    Returns:
        Result of :func:`comparer`.

    Raises:
        RapportInvalide: If a file is not a readable aggregated report.
        AttestationRefusee: If the declaration is made for two identical fingerprints.
    """
    return comparer(_charger(avant), _charger(apres), nouvel_echantillon=nouvel_echantillon)


def rendre_texte(resultat: dict) -> str:
    """Format the comparison for the terminal."""
    def pc(v: float | None) -> str:
        return "sans objet" if v is None else f"{v:.1f} %".replace(".", ",")

    a, b = resultat["avant"], resultat["apres"]
    lignes = [
        f"Avant ({a['date']}) : {pc(a['taux_pourcent'])}, IC 95 % {a['ic95_pourcent'][0]:.1f} à {a['ic95_pourcent'][1]:.1f} %, {a['documents']} document(s)",
        f"Après ({b['date']}) : {pc(b['taux_pourcent'])}, IC 95 % {b['ic95_pourcent'][0]:.1f} à {b['ic95_pourcent'][1]:.1f} %, {b['documents']} document(s)",
        f"Variation : {resultat['variation_points']:+.1f} point(s). {resultat['verdict']}",
        f"Ce que cela permet de conclure : {resultat['conclusion']}",
    ]
    for t in resultat["par_type"]:
        if t["variation_points"] is not None:
            lignes.append(f"  {t['type'].lower().replace('_', ' ')} : {pc(t['avant_pourcent'])} -> {pc(t['apres_pourcent'])}")
    lignes += [f"ATTENTION : {w}" for w in resultat["avertissements"]]
    return "\n".join(lignes)
