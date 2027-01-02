"""Aggregated report for the IT department and the DPO.

The report contains only counts and rates: no real value, no document
identifier and no source file name. It combines the overall leak rate with a
95% Wilson confidence interval, the results by data type and by format,
complementary indicators and the limits of the measurement.

Example:
    >>> from fuitometre.rapport import generer_rapport
    >>> sortie = generer_rapport("espace-fuitometre")
    >>> sortie["statistiques"]["taux_fuite"]["taux_pourcent"]
"""
from __future__ import annotations

import hashlib
import html
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from sas.banc import MOTS_MIN_CONSERVATION, SEUIL_CONSERVATION, evalue, wilson
from sas.detection import Detecteur

from . import __version__
from .accord import calculer_accord
from .connecteurs import Connecteur, MesureInvalide, creer_connecteur, evalue_connecteur
from .espace import (
    ErreurMesure,
    _documents_annotes,
    _ecrire_texte,
    annotateurs_actifs,
    dossier_rapports,
    lire_manifeste,
    resoudre_reference,
)
from .reference import occurrences_non_annotees

FICHIER_RAPPORT = "rapport-fuitometre.html"
METHODE_APRES_CORRECTION = (
    "Après correction : (a) relancer sur le même échantillon, pour vérifier que les fuites connues sont corrigées ; "
    "(b) mesurer un nouvel échantillon, jamais utilisé pour corriger, pour estimer le nouveau taux. "
    "Un meilleur résultat sur le même échantillon n'est pas une preuve générale."
)


def _pourcent(numerateur: float, denominateur: float) -> float | None:
    """Compute a percentage rounded to two decimals, or ``None`` if the denominator is zero."""
    if not denominateur:
        return None
    return round(100.0 * numerateur / denominateur, 2)


def _empreinte_jeu(docs: list[dict]) -> str:
    """Fingerprint the measured sample without exposing any of its content.

    Each document is hashed together with its annotations, the digests are
    sorted, then hashed again. The result does not depend on document
    identifiers or on the order of import, so the same reviewed sample gives
    the same fingerprint on every run.

    Arguments:
        docs: Reviewed documents, as returned by ``_documents_annotes``.

    Returns:
        Hexadecimal SHA-256 digest.
    """
    digests = []
    for doc in docs:
        entites = sorted((e["type"], e["debut"], e["fin"]) for e in doc["entites"])
        charge = json.dumps([doc["texte"], entites], ensure_ascii=False, separators=(",", ":"))
        digests.append(hashlib.sha256(charge.encode("utf-8")).hexdigest())
    return hashlib.sha256("\n".join(sorted(digests)).encode("ascii")).hexdigest()


def taille_echantillon(marge_points: float, proportion: float = 0.5) -> int:
    """Number of documents needed for a given half-width of the 95% interval.

    Arguments:
        marge_points: Wanted half-width, in percentage points.
        proportion: Expected leak rate between 0 and 1; 0.5 is the worst case.

    Returns:
        Documents required, using the normal approximation.
    """
    marge = marge_points / 100.0
    return int(-(-1.96 ** 2 * proportion * (1 - proportion) // (marge ** 2)))


def est_sas(stats: dict) -> bool:
    """Tell whether the report measures the Sas (reports from older versions have no connector field)."""
    return (stats.get("connecteur") or {}).get("type", "sas") == "sas"


_ACTIONS_TYPE = {
    "PERSONNE": "Compléter les dictionnaires de noms et de prénoms du pack, puis revoir les règles de détection des personnes.",
}


def construire_recommandations(stats: dict) -> list[dict]:
    """Derive prioritized actions from the aggregates only.

    Arguments:
        stats: Dictionary built by :func:`construire_statistiques` (without recommendations).

    Returns:
        List of ``{"priorite", "sujet", "action"}`` dictionaries, most urgent first.
    """
    recos: list[dict] = []
    ordre = {"haute": 0, "moyenne": 1, "basse": 2}
    for t in stats["par_type"]:
        if not t["non_masquees"]:
            continue
        taux = t["taux_fuite_pourcent"] or 0.0
        priorite = "haute" if taux >= 20 else "moyenne" if taux >= 5 else "basse"
        nom = t["type"].lower().replace("_", " ")
        if est_sas(stats):
            action = _ACTIONS_TYPE.get(
                t["type"],
                "Ajouter ou corriger une règle de détection (motif ou dictionnaire du pack) pour ce type.",
            )
        else:
            action = "Corriger la configuration ou les règles de l'outil de masquage pour ce type de donnée."
        recos.append({
            "priorite": priorite,
            "sujet": f"Type « {nom} » : {t['non_masquees']} sur {t['presentes']} occurrence(s) non masquée(s)",
            "action": action + " " + METHODE_APRES_CORRECTION,
        })
    recos.sort(key=lambda r: ordre[r["priorite"]])
    global_taux = stats["taux_fuite"]["taux_pourcent"] or 0.0
    for f in stats["par_format"]:
        if f["avec_fuite"] and f["documents"] >= 3 and (f["taux_fuite_pourcent"] or 0) > global_taux:
            recos.append({
                "priorite": "moyenne",
                "sujet": f"Format {f['format']} : taux de fuite supérieur à la moyenne ({_pc(f['taux_fuite_pourcent'])})",
                "action": "Vérifier que l'extraction du texte de ce format ne dégrade pas le masquage.",
            })
    annotation = stats.get("annotation") or {}
    if est_sas(stats) and annotation.get("propositions", True):
        recos.append({
            "priorite": "moyenne",
            "sujet": "Relecture faite avec les propositions du Sas : refaire la relecture sans propositions",
            "action": (
                "Les propositions viennent de l'outil mesuré et peuvent orienter les annotateurs vers ses propres "
                "résultats. Importer à nouveau avec --sans-propositions, relire, puis relancer la mesure."
            ),
        })
    manquantes = (annotation.get("valeurs_non_annotees") or {}).get("occurrences", 0)
    if manquantes:
        recos.append({
            "priorite": "haute",
            "sujet": f"{manquantes} occurrence(s) d'une valeur annotée ailleurs mais non annotée ici",
            "action": "Relire ces documents, annoter les occurrences oubliées, puis relancer la mesure : la référence est incomplète.",
        })
    d = stats["documents"]
    if d["scannes_exclus"]:
        recos.append({
            "priorite": "moyenne",
            "sujet": f"{d['scannes_exclus']} PDF probablement scanné(s) hors périmètre",
            "action": "Passer ces PDF à l'OCR, les importer à nouveau, puis relancer la mesure.",
        })
    n = stats["taux_fuite"]["documents"]
    cible = taille_echantillon(5)
    if n < cible:
        recos.append({
            "priorite": "basse",
            "sujet": f"Échantillon de {n} document(s) : intervalle de confiance large",
            "action": (
                f"Pour une précision d'environ ±5 points dans le cas le plus défavorable, prévoir "
                f"{cible} documents relus ; ±10 points : {taille_echantillon(10)} documents."
            ),
        })
    if not recos:
        recos.append({
            "priorite": "basse",
            "sujet": "Aucune fuite observée sur cet échantillon",
            "action": (
                "Ce résultat ne prouve pas l'absence de fuite : consulter l'intervalle de confiance "
                "et refaire une mesure sur un nouvel échantillon après toute modification du masquage."
            ),
        })
    return recos


def _paire_comparable(espace: str | Path, a: str, b: str) -> bool:
    """Tell whether two annotators both confirmed at least one common document."""
    try:
        calculer_accord(espace, a, b)
    except ErreurMesure:
        return False
    return True


def mesurer_espace(
    espace: str | Path,
    pack: str | None = None,
    partiel: bool = False,
    connecteur: str | Connecteur | None = None,
    reference: str | None = None,
) -> dict:
    """Replay the masking tool on the reviewed documents and apply the leak rule.

    This is the single place where the leak rule is applied: the report and the
    ``fuites`` command both call it, so their totals cannot differ.

    Arguments:
        espace: Working folder containing the documents and their annotations.
        pack: Detection pack to replay, or ``None`` to reuse the one from the import.
        partiel: Accept a measurement limited to the documents already reviewed.
        connecteur: Masking tool, see :func:`construire_statistiques`.
        reference: Annotation reference, see :func:`construire_statistiques`.

    Returns:
        The manifest, the reviewed documents and the result of the measurement, with the
        elements the report needs (reference, annotators, agreements, tool description).

    Raises:
        MesureInvalide: If the output of the tool is not the masked text.
    """
    manifeste = lire_manifeste(espace)
    docs, restants = _documents_annotes(espace, partiel=partiel, reference=reference)
    mode_reference, noms_reference = resoudre_reference(espace, reference)
    actifs = annotateurs_actifs(espace)
    accords = [
        calculer_accord(espace, x, y)
        for i, x in enumerate(actifs) for y in actifs[i + 1:]
        if _paire_comparable(espace, x, y)
    ]
    if connecteur in (None, "sas"):
        type_outil = "sas"
        detecteur = Detecteur(pack or manifeste.get("pack") or "rh")
        resultat = evalue(docs, detecteur)
        pack_affiche = str(detecteur.pack)
        if "/" in pack_affiche or "\\" in pack_affiche:
            pack_affiche = Path(pack_affiche).stem
        mode_affiche = detecteur.mode
    else:
        externe = connecteur if isinstance(connecteur, Connecteur) else creer_connecteur(connecteur)
        type_outil = externe.type
        resultat = evalue_connecteur(docs, externe)
        pack_affiche = externe.nom
        mode_affiche = externe.mode

    ensemble_perdu = (
        resultat["mots_non_annotes"] >= MOTS_MIN_CONSERVATION
        and resultat["mots_conserves"] / resultat["mots_non_annotes"] < SEUIL_CONSERVATION
    )
    if resultat.get("invalides") or ensemble_perdu:
        raise MesureInvalide(
            f"Mesure invalide : pour {len(resultat['invalides'])} document(s) sur {resultat['docs']} (ou sur l'ensemble de l'échantillon), "
            "la sortie de l'outil n'est pas le texte masqué (sortie vide, message d'erreur ou texte sans rapport avec l'original). "
            "Aucun taux de fuite n'est calculé : il ne vaudrait pas « sans fuite »."
        )
    return {
        "manifeste": manifeste, "docs": docs, "restants": restants, "mode_reference": mode_reference,
        "noms_reference": noms_reference, "actifs": actifs, "accords": accords, "type_outil": type_outil,
        "resultat": resultat, "pack_affiche": pack_affiche, "mode_affiche": mode_affiche,
    }


def construire_statistiques(
    espace: str | Path,
    pack: str | None = None,
    partiel: bool = False,
    fictif: bool = False,
    connecteur: str | Connecteur | None = None,
    reference: str | None = None,
) -> dict:
    """Compute the report aggregates from the reviewed annotations.

    Arguments:
        espace: Working folder containing the documents and their annotations.
        pack: Detection pack to replay, or ``None`` to reuse the one from the import.
        partiel: Accept a report limited to the documents already reviewed.
        fictif: Add the "Exemple fictif" mention to the produced report.
        reference: Whose annotations are the reference: an annotator name, ``union``
            or ``intersection``; ``None`` when a single annotator reviewed.
        connecteur: Masking tool to measure: ``None`` or ``"sas"`` for the Sas, a
            specification ``cmd:...`` or ``py:module:function``, or a ``Connecteur``.

    Returns:
        JSON-serializable dictionary containing the scope, the leak rate with
        its confidence interval, the results by type and by format, and the
        complementary indicators.
    """
    mesure = mesurer_espace(espace, pack=pack, partiel=partiel, connecteur=connecteur, reference=reference)
    manifeste, docs, restants = mesure["manifeste"], mesure["docs"], mesure["restants"]
    mode_reference, noms_reference = mesure["mode_reference"], mesure["noms_reference"]
    actifs, accords, type_outil = mesure["actifs"], mesure["accords"], mesure["type_outil"]
    resultat, pack_affiche, mode_affiche = mesure["resultat"], mesure["pack_affiche"], mesure["mode_affiche"]
    manquantes = [occurrences_non_annotees(doc["texte"], doc["entites"]) for doc in docs]
    n = resultat["docs"]
    k = len(resultat["fuites"])
    bas, haut = wilson(k, n)
    total, rates = resultat["total"], resultat["rates"]
    par_type = []
    for typ, presentes in total.most_common():
        non_masquees = rates.get(typ, 0)
        par_type.append({
            "type": typ,
            "presentes": presentes,
            "non_masquees": non_masquees,
            "protegees": presentes - non_masquees,
            "taux_protection_pourcent": _pourcent(presentes - non_masquees, presentes),
            "taux_fuite_pourcent": _pourcent(non_masquees, presentes),
        })

    par_format = []
    for fmt, nb_docs in resultat["formats"].items():
        fuites = resultat["touches"].get(fmt, 0)
        f_bas, f_haut = wilson(fuites, nb_docs)
        par_format.append({
            "format": fmt,
            "documents": nb_docs,
            "avec_fuite": fuites,
            "taux_fuite_pourcent": _pourcent(fuites, nb_docs),
            "ic95_pourcent": [round(f_bas, 2), round(f_haut, 2)],
        })
    par_format.sort(key=lambda x: (-(x["taux_fuite_pourcent"] or 0), x["format"]))

    total_donnees = sum(total.values())
    donnees_non_masquees = sum(rates.values())
    indicateurs = {
        "donnees_presentes": total_donnees,
        "donnees_non_masquees": donnees_non_masquees,
        "taux_donnees_non_masquees_pourcent": _pourcent(donnees_non_masquees, total_donnees),
        "masquages_inutiles": resultat["trop"],
        "jetons_produits": resultat["jetons"],
        "taux_masquages_inutiles_pourcent": _pourcent(resultat["trop"], resultat["jetons"]),
        "restaurations_exactes": resultat["exacts"],
        "taux_restauration_exacte_pourcent": _pourcent(resultat["exacts"], n),
        "documents_bloques": resultat["bloques"],
        "documents_avec_alerte": resultat["alertes"],
        "documents_fuites_signalees": resultat["signales"],
        "mots_non_annotes": resultat["mots_non_annotes"],
        "mots_non_annotes_conserves": resultat["mots_conserves"],
        "taux_texte_conserve_pourcent": _pourcent(resultat["mots_conserves"], resultat["mots_non_annotes"]),
        "valeurs_non_evaluables": resultat["non_evaluables"],
    }
    if type_outil != "sas":
        # These indicators describe the Sas only: an external tool has no tokens, restoration or alerts.
        indicateurs = {k: v for k, v in indicateurs.items() if k in (
            "donnees_presentes", "donnees_non_masquees", "taux_donnees_non_masquees_pourcent",
            "mots_non_annotes", "mots_non_annotes_conserves", "taux_texte_conserve_pourcent", "valeurs_non_evaluables")}

    formats_importes = Counter(meta.get("format", "") for meta in manifeste["documents"])
    stats = {
        "produit": "Fuitomètre",
        "fictif": bool(fictif),
        "titre": "Rapport du Fuitomètre",
        "sous_titre": "Mesure des fuites résiduelles de la pseudonymisation",
        "destinataires": "DSI et DPO",
        "date": date.today().isoformat(),
        "connecteur": {"type": type_outil, "nom": pack_affiche},
        "annotation": {
            "propositions": bool(manifeste.get("propositions", True)),
            "echantillon": manifeste.get("echantillon", "inconnu"),
            "valeurs_non_annotees": {
                "documents": sum(1 for x in manquantes if x),
                "occurrences": sum(manquantes),
            },
            "reference": mode_reference,
            "annotateurs_reference": len(noms_reference),
            "annotateurs_actifs": len(actifs),
            "accords": accords,
        },
        "pack": pack_affiche,
        "mode_detection": mode_affiche,
        "partiel": bool(partiel and restants),
        "documents": {
            "importes": len(manifeste["documents"]),
            "annotes": n,
            "non_relus": 0 if not partiel else len(restants),
            "formats": dict(sorted(formats_importes.items())),
            "scannes_exclus": len(manifeste.get("scannes") or []),
            "fichiers_vides": len(manifeste.get("vides") or []),
            "erreurs_extraction": len(manifeste.get("erreurs") or []),
            "fichiers_ignores": len(manifeste.get("ignores") or []),
            "lus_par_ocr": sum(1 for meta in manifeste["documents"] if meta.get("ocr")),
        },
        "taux_fuite": {
            "documents_avec_fuite": k,
            "documents": n,
            "taux_pourcent": _pourcent(k, n),
            "ic95_pourcent": [round(bas, 2), round(haut, 2)],
            "methode_intervalle": "Wilson, seuil de confiance 95 %",
        },
        "par_type": par_type,
        "par_format": par_format,
        "indicateurs": indicateurs,
        "tracabilite": {
            "version_outil": __version__,
            "empreinte_algorithme": "SHA-256",
            "empreinte_jeu_mesure": _empreinte_jeu(docs),
        },
    }
    stats["recommandations"] = construire_recommandations(stats)
    return stats


def _pc(valeur: float | None) -> str:
    """Format a percentage in French style with one decimal."""
    if valeur is None:
        return "sans objet"
    return f"{valeur:.1f} %".replace(".", ",")


def _entier(valeur: int) -> str:
    """Format an integer with a narrow no-break space as thousands separator."""
    return f"{valeur:,}".replace(",", "\u202f")


def _intervalle(ic: list[float]) -> str:
    """Format the bounds of a confidence interval in French."""
    return f"{ic[0]:.1f} % à {ic[1]:.1f} %".replace(".", ",")


def _lignes_types(stats: dict) -> str:
    """Build the HTML rows of the table by data type."""
    lignes = []
    for t in stats["par_type"]:
        lignes.append(
            "<tr>"
            f"<td>{html.escape(t['type'].lower().replace('_', ' '))}</td>"
            f"<td>{_entier(t['presentes'])}</td>"
            f"<td>{_entier(t['non_masquees'])}</td>"
            f"<td>{_pc(t['taux_protection_pourcent'])}</td>"
            "</tr>"
        )
    if not lignes:
        lignes.append('<tr><td colspan="4" class="vide">Aucune donnée annotée.</td></tr>')
    return "\n".join(lignes)


def _lignes_formats(stats: dict) -> str:
    """Build the HTML rows of the table by file format."""
    lignes = []
    for f in stats["par_format"]:
        lignes.append(
            "<tr>"
            f"<td>{html.escape(f['format'])}</td>"
            f"<td>{_entier(f['documents'])}</td>"
            f"<td>{_entier(f['avec_fuite'])}</td>"
            f"<td>{_pc(f['taux_fuite_pourcent'])}</td>"
            f"<td>{_intervalle(f['ic95_pourcent'])}</td>"
            "</tr>"
        )
    if not lignes:
        lignes.append('<tr><td colspan="5" class="vide">Aucun document analysé.</td></tr>')
    return "\n".join(lignes)


def textes_limites(stats: dict) -> list[str]:
    """List the limits that apply to the measurement, as plain text."""
    d = stats["documents"]
    limites = [
        ("L'échantillon est celui qui a été fourni et annoté ; il n'est pas nécessairement représentatif de "
        "l'ensemble des documents du client. Le taux observé ne peut pas être extrapolé sans plan "
        "d'échantillonnage adapté."),
        ("L'annotation humaine reste une référence imparfaite : un oubli ou une erreur de bornage modifie le "
        "taux mesuré. La relecture intégrale du texte limite ce risque sans l'éliminer."),
        ("Seules les données directes annotées sont comptées. Les données indirectes (salaire, fonction rare, "
        "santé, contexte) ne sont pas couvertes et peuvent pourtant permettre une réidentification."),
        (f"Les PDF sans texte extractible sont exclus et signalés ({_entier(d['scannes_exclus'])}). Les images, "
        "les pièces jointes EML, les en-têtes et pieds de page DOCX ne sont pas extraits. Un PDF contenant "
        "une couche texte partielle peut passer pour lisible sans que tout son contenu le soit."),
        (f"Les erreurs d'extraction et fichiers vides sont également exclus et signalés "
        f"({_entier(d['erreurs_extraction'])} erreur(s), {_entier(d['fichiers_vides'])} fichier(s) vide(s)). "
        "Le périmètre du rapport est donc celui des documents effectivement importés et relus."),
        ("Un document bloqué par le contrôle du Sas est conservé dans le dénominateur mais n'est pas compté "
        "comme une fuite, puisqu'aucun contenu ne part. Les masquages inutiles sont un indicateur de gêne, "
        "pas une mesure de fuite."),
        (f"Le résultat dépend du pack « {stats['pack']} » et de la version du détecteur ({stats['mode_detection']}). "
        "Il ne préjuge ni d'un autre pack, ni d'une autre version, ni d'un autre lot de documents.")
        if est_sas(stats) else
        (f"Le masquage mesuré est celui de l'outil externe « {stats['pack']} », tel que configuré lors de la mesure. "
        "Les indicateurs propres au Sas (masquages inutiles, restauration exacte, documents bloqués, alertes) ne sont "
        "pas calculés. Le résultat ne préjuge ni d'une autre configuration, ni d'une autre version, ni d'un autre lot "
        "de documents."),
        ("La pseudonymisation n'est pas une anonymisation : le RGPD continue de s'appliquer. Ce rapport "
        "documente un risque résiduel, il ne le supprime pas et ne constitue pas une preuve d'absence de fuite."),
    ]
    if stats["partiel"]:
        limites.insert(
            0,
            f"Rapport partiel : {_entier(d['non_relus'])} document(s) importé(s) ne sont pas encore relus et "
            "sont exclus du calcul.",
        )
    annotation = stats.get("annotation") or {}
    limites.append({
        "aleatoire": ("L'échantillon a été tiré au hasard : le taux est une estimation pour l'ensemble de documents dont il "
                      "est issu, avec l'incertitude de l'intervalle de confiance."),
        "choisi": ("L'échantillon a été choisi par une personne et non tiré au hasard : le taux ne se généralise pas "
                   "à l'ensemble des documents, il vaut pour ces documents."),
    }.get(annotation.get("echantillon"), (
        "Le mode de choix de l'échantillon est inconnu : sans tirage au hasard, le taux ne se généralise pas à "
        "l'ensemble des documents.")))
    if annotation.get("propositions", True):
        if est_sas(stats):
            limites.append(
                "Les annotateurs ont vu les propositions du Sas, qui est aussi l'outil mesuré : elles ont pu orienter "
                "la relecture et faire passer sous silence des oublis communs. Une relecture sans propositions donne une référence indépendante."
            )
        else:
            limites.append("Les annotateurs ont vu des propositions de détection du Sas ; elles ont pu orienter la relecture.")
    else:
        limites.append("La relecture a été faite sans propositions : la référence est indépendante de l'outil mesuré.")
    courtes = stats["indicateurs"].get("valeurs_non_evaluables", 0)
    if courtes:
        limites.append(
            f"{_entier(courtes)} valeur(s) annotée(s) d'un seul caractère (ou sans mot de deux caractères) ne sont pas "
            "évaluées par la règle de fuite : elles ne peuvent jamais être comptées comme une fuite, même si l'outil "
            "les laisse lisibles. Le taux ne les couvre pas."
        )
    manquantes = (annotation.get("valeurs_non_annotees") or {}).get("occurrences", 0)
    if manquantes:
        limites.append(
            f"{_entier(manquantes)} occurrence(s) d'une valeur annotée ailleurs dans le même document n'est pas "
            f"annotée ici, dans {_entier(annotation['valeurs_non_annotees']['documents'])} document(s) : "
            "la référence est probablement incomplète, ce qui sous-estime le taux de fuite."
        )
    if annotation.get("reference") == "union":
        limites.append(
            "La référence est l'union des annotations de plusieurs personnes : toute donnée marquée par l'une "
            "d'elles compte. Le taux de fuite est donc plus prudent (plus élevé) qu'avec un seul annotateur."
        )
    elif annotation.get("reference") == "intersection":
        limites.append(
            "La référence est l'intersection des annotations de plusieurs personnes : seule une donnée marquée par "
            "toutes compte. Le taux de fuite peut être sous-estimé."
        )
    for accord in annotation.get("accords") or []:
        if accord["kappa"] is not None and accord["kappa"] < 0.6:
            limites.append(
                f"L'accord entre deux annotateurs est {accord['interpretation']} (kappa {accord['kappa']:.2f}) : "
                "la référence est fragile et le taux mesuré doit être lu avec prudence."
            )
    if d.get("lus_par_ocr"):
        limites.append(
            f"{_entier(d['lus_par_ocr'])} document(s) ont été lus par OCR : une erreur de reconnaissance peut "
            "masquer ou créer une donnée et modifier le taux mesuré."
        )
    if est_sas(stats) and stats["mode_detection"] == "règles seules":
        limites.append(
            "Le modèle de langue français n'était pas installé : la détection des noms de personnes repose sur "
            "les règles seules, et le taux mesuré ne vaut que pour ce mode."
        )
    if d["scannes_exclus"]:
        limites.append(
            "Les PDF probablement scannés doivent être traités par OCR puis importés à nouveau pour entrer "
            "dans le périmètre ; ils ne sont pas comptés comme protégés."
        )
    return limites


def _section_accord(stats: dict) -> str:
    """HTML section on the agreement between annotators, empty when only one person reviewed."""
    accords = (stats.get("annotation") or {}).get("accords") or []
    if not accords:
        return ""
    lignes = []
    for a in accords:
        kappa = "sans objet" if a["kappa"] is None else f"{a['kappa']:.2f}".replace(".", ",")
        ent = a["entites"]
        f1 = "sans objet" if ent["f1_recouvrement"] is None else f"{100 * ent['f1_recouvrement']:.1f} %".replace(".", ",")
        lignes.append(
            f"<tr><td>{html.escape(a['annotateurs'][0])} et {html.escape(a['annotateurs'][1])}</td>"
            f"<td>{_entier(a['documents_compares'])}</td><td>{kappa} ({html.escape(a['interpretation'])})</td>"
            f"<td>{f1}</td></tr>"
        )
    reference = stats["annotation"]["reference"]
    libelle = {"union": "union des annotations", "intersection": "intersection des annotations"}.get(
        reference, "annotations d'un seul annotateur")
    return (
        "<h2>Accord entre annotateurs</h2>\n"
        f"<p>Référence de la mesure : {libelle}. Le kappa de Cohen est calculé mot par mot ; le F1 compare les "
        "entités annotées avec recouvrement.</p>\n"
        '<div class="t"><table>\n<thead><tr><th>Annotateurs</th><th>Documents comparés</th><th>Kappa</th>'
        f"<th>F1 entités</th></tr></thead>\n<tbody>{''.join(lignes)}</tbody>\n</table></div>\n"
    )


def _methode_sas(stats: dict) -> str:
    """Method sentences about the Sas-only indicators, empty for an external tool."""
    if not est_sas(stats):
        return ""
    return (" Un masquage inutile est un jeton qui ne recouvre aucune donnée annotée. La restauration exacte "
            "compare le texte masqué puis restauré au texte d'origine, sans appeler de modèle de langage.")


def _lignes_indicateurs(stats: dict) -> str:
    """Build the HTML rows of the complementary indicators that exist for the measured tool."""
    ind = stats["indicateurs"]
    lignes = [
        f"<tr><td>Données annotées présentes</td><td>{_entier(ind['donnees_presentes'])}</td></tr>",
        (f"<tr><td>Données non masquées</td><td>{_entier(ind['donnees_non_masquees'])} "
        f"({_pc(ind['taux_donnees_non_masquees_pourcent'])})</td></tr>"),
    ]
    if ind.get("mots_non_annotes"):
        lignes.append(
            f"<tr><td>Texte non annoté conservé par l'outil</td><td>{_entier(ind['mots_non_annotes_conserves'])} mots sur "
            f"{_entier(ind['mots_non_annotes'])} ({_pc(ind['taux_texte_conserve_pourcent'])})</td></tr>")
    if not est_sas(stats):
        if ind.get("mots_non_annotes"):
            modifies = ind["mots_non_annotes"] - ind["mots_non_annotes_conserves"]
            lignes.append(
                f"<tr><td>Masquages inutiles (mots non annotés modifiés ou supprimés)</td><td>{_entier(modifies)} sur "
                f"{_entier(ind['mots_non_annotes'])} mots ({_pc(100 - ind['taux_texte_conserve_pourcent'])})</td></tr>")
        else:
            lignes.append("<tr><td>Masquages inutiles</td><td>non mesuré</td></tr>")
    if est_sas(stats):
        lignes += [
            (f"<tr><td>Masquages inutiles</td><td>{_entier(ind['masquages_inutiles'])} sur "
            f"{_entier(ind['jetons_produits'])} jetons ({_pc(ind['taux_masquages_inutiles_pourcent'])})</td></tr>"),
            (f"<tr><td>Restaurations exactes</td><td>{_entier(ind['restaurations_exactes'])} "
            f"({_pc(ind['taux_restauration_exacte_pourcent'])})</td></tr>"),
            f"<tr><td>Documents bloqués par le contrôle</td><td>{_entier(ind['documents_bloques'])}</td></tr>",
            f"<tr><td>Documents avec au moins une alerte</td><td>{_entier(ind['documents_avec_alerte'])}</td></tr>",
        ]
    return "\n".join(lignes)


def _liste_limites(stats: dict) -> str:
    """Build the HTML list of the limits that apply to the measurement."""
    return "\n".join(f"<li>{html.escape(x)}</li>" for x in textes_limites(stats))


def _liste_recommandations(stats: dict) -> str:
    """Build the HTML list of the recommendations."""
    return "\n".join(
        f'<li><strong>Priorité {html.escape(r["priorite"])}.</strong> {html.escape(r["sujet"])}. '
        f'{html.escape(r["action"])}</li>'
        for r in stats["recommandations"]
    )


def rendre_rapport_html(stats: dict) -> str:
    """Produce the final HTML from the aggregates only.

    Arguments:
        stats: Dictionary returned by :func:`construire_statistiques`.

    Returns:
        Standalone HTML document, with no external resource and no real value.
    """
    t = stats["taux_fuite"]
    d = stats["documents"]
    principal = t["taux_pourcent"]
    formats_txt = ", ".join(f"{k} : {v}" for k, v in d["formats"].items()) or "aucun"
    alerte_partiel = (
        '<p class="alerte"><strong>Rapport partiel.</strong> Tous les documents importés ne sont pas relus : '
        "les documents non relus sont exclus du calcul.</p>"
        if stats["partiel"] else ""
    )
    alerte_fictif = (
        '<p class="alerte"><strong>Exemple fictif.</strong> Ce rapport a été produit sur des documents '
        "strictement fictifs pour illustrer la méthode ; il ne mesure aucun document réel.</p>"
        if stats.get("fictif") else ""
    )
    blocs_scope = [
        ("Documents analysés", _entier(t["documents"])),
        ("Documents importés", _entier(d["importes"])),
        ("Formats", formats_txt),
        ("PDF scannés exclus", _entier(d["scannes_exclus"])),
        ("Pack / détection", f"{stats['pack']} : {stats['mode_detection']}"),
        ("Relecture", "avec propositions du Sas" if (stats.get("annotation") or {}).get("propositions", True) else "sans propositions"),
        ("Échantillon", {"aleatoire": "tiré au hasard", "choisi": "choisi, non aléatoire"}.get(
            (stats.get("annotation") or {}).get("echantillon"), "choix inconnu")),
    ]
    cartes = "\n".join(
        f'<div class="carte"><span>{html.escape(label)}</span><strong>{html.escape(str(valeur))}</strong></div>'
        for label, valeur in blocs_scope
    )
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(stats['titre'])}</title>
<style>
:root{{--papier:#f3f5f4;--carte:#fff;--encre:#16211f;--doux:#54635f;--trait:#cfd8d5;--nuit:#12302d;--nuit2:#0c2421;--clair:#d9ebe6;--accent:#ffc247;--vert:#0b6b57;--alerte:#d9a21b}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--papier);color:var(--encre);font:16px/1.58 system-ui,"Segoe UI",sans-serif}}
main{{max-width:900px;margin:auto;padding:34px 22px 58px}}
header{{border-bottom:1px solid var(--trait);padding-bottom:18px;margin-bottom:22px}}
.marque-rapport{{display:flex;align-items:center;gap:11px;margin-bottom:14px}}
.marque-rapport svg{{width:40px;height:40px;flex:none}}
.marque-rapport .produit{{display:block;font-size:14px;font-weight:750;letter-spacing:.03em;color:var(--vert)}}
.marque-rapport .promesse{{display:block;font-size:12.5px;color:var(--doux)}}
h1{{font-size:30px;letter-spacing:-.02em;line-height:1.15;margin:0 0 6px}}
.sous{{margin:0;color:var(--doux)}}h2{{font-size:19px;margin:34px 0 10px}}
.badge{{display:inline-block;margin-top:12px;background:#e3f2ed;color:#0b5143;border:1px solid #b9dcd2;border-radius:999px;padding:4px 11px;font-size:13px;font-weight:600}}
.v{{background:var(--nuit);color:var(--clair);border-radius:14px;padding:25px 26px;margin:22px 0}}
.v b{{display:block;font-size:52px;line-height:1.05;color:var(--accent);letter-spacing:-.03em}}
.v p{{margin:9px 0 0}}.v .ic{{color:#b9d7cf;font-size:14px;margin-top:12px}}
.alerte{{border:1px solid var(--alerte);background:#fff8e6;border-radius:9px;padding:11px 14px;margin:16px 0}}
.grille{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:16px 0 4px}}
.carte{{background:var(--carte);border:1px solid var(--trait);border-radius:9px;padding:12px 13px;min-width:0}}
.carte span{{display:block;color:var(--doux);font-size:12px;text-transform:uppercase;letter-spacing:.04em;margin-bottom:3px}}
.carte strong{{display:block;font-size:16px;overflow-wrap:anywhere}}
.t{{overflow-x:auto;background:var(--carte);border:1px solid var(--trait);border-radius:9px}}
table{{border-collapse:collapse;width:100%;font-size:14.5px;font-variant-numeric:tabular-nums}}
th,td{{text-align:right;padding:10px 12px;border-bottom:1px solid var(--trait)}}
tr:last-child td{{border-bottom:0}}th{{color:var(--doux);font-size:12.5px;text-transform:uppercase;letter-spacing:.03em}}
th:first-child,td:first-child{{text-align:left}}td.vide{{text-align:center;color:var(--doux);font-style:italic}}
ul{{padding-left:22px;margin:10px 0}}li{{margin:6px 0}}
p{{margin:9px 0}}code{{background:#e8efec;border-radius:4px;padding:1px 5px;font-size:.92em}}
.pied{{border-top:1px solid var(--trait);margin-top:34px;padding-top:14px;color:var(--doux);font-size:13px}}
@media print{{body{{background:#fff}}main{{max-width:none;padding:0}}.v{{break-inside:avoid}}.t,table{{break-inside:avoid}}}}
</style>
</head>
<body><main>
<header>
  <div class="marque-rapport">
    <svg width="40" height="40" viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="16" fill="#12302d"/><path d="M16 43a20 20 0 0 1 32 0" fill="none" stroke="#d9ebe6" stroke-width="5" stroke-linecap="round"/><path d="M32 43 44 26" fill="none" stroke="#ffc247" stroke-width="4" stroke-linecap="round"/><circle cx="32" cy="43" r="4" fill="#ffc247"/><path d="M20 49h9M35 49h9" fill="none" stroke="#d9ebe6" stroke-width="2.4" stroke-linecap="round" opacity=".65"/></svg>
    <div><span class="produit">FUITOMÈTRE</span><span class="promesse">{html.escape(stats['sous_titre'])}</span></div>
  </div>
  <h1>{html.escape(stats['titre'])}</h1>
  <p class="sous">Rapport destiné à la {html.escape(stats['destinataires'])}, le {html.escape(stats['date'])}</p>
  <span class="badge">Document agrégé : aucune valeur réelle, aucun nom de fichier</span>
</header>
{alerte_fictif}
{alerte_partiel}
<div class="v">
  <b>{_pc(principal)}</b>
  <p>des documents analysés conservent au moins un fragment de donnée annotée après masquage, soit {_entier(t['documents_avec_fuite'])} document(s) sur {_entier(t['documents'])}.</p>
  <p class="ic">Intervalle de confiance à 95 % ({html.escape(t['methode_intervalle'])}) : {_intervalle(t['ic95_pourcent'])}.</p>
</div>
<h2>Périmètre</h2>
<div class="grille">{cartes}</div>
<h2>Résultats par type de donnée</h2>
<div class="t"><table>
<thead><tr><th>Type</th><th>Présentes</th><th>Non masquées</th><th>Protégées</th></tr></thead>
<tbody>{_lignes_types(stats)}</tbody>
</table></div>
<h2>Résultats par format de fichier</h2>
<div class="t"><table>
<thead><tr><th>Format</th><th>Documents</th><th>Avec fuite</th><th>Taux de fuite</th><th>IC 95 %</th></tr></thead>
<tbody>{_lignes_formats(stats)}</tbody>
</table></div>
<h2>Indicateurs complémentaires</h2>
<div class="t"><table>
<tbody>
{_lignes_indicateurs(stats)}
</tbody>
</table></div>
{_section_accord(stats)}<h2>Recommandations</h2>
<ul>{_liste_recommandations(stats)}</ul>
<h2>Méthode</h2>
<p>Chaque document est annoté manuellement après relecture intégrale. Les entités annotées (positions en caractères, fin exclue) servent de référence. Les mots du texte produit par l'outil de masquage sont alignés avec ceux de l'original ; la casse, les accents, la forme Unicode, les espaces et la ponctuation sont ignorés. Une donnée annotée compte comme non masquée dès qu'un seul de ses mots reste lisible à sa place. Une sortie vide, un message d'erreur ou un texte sans rapport avec l'original rend la mesure invalide : aucun taux n'est alors calculé. Un document est compté « avec fuite » dès qu'au moins une de ses données annotées n'est pas entièrement masquée. L'intervalle de confiance est calculé par la méthode de Wilson au seuil de 95 %.</p>
<p>Le taux par type rapporte le nombre d'occurrences non masquées au nombre d'occurrences annotées. Le taux par format rapporte le nombre de documents avec fuite au nombre de documents analysés de ce format.{_methode_sas(stats)}</p>
<h2>Limites</h2>
<ul>{_liste_limites(stats)}</ul>
<h2>Traçabilité</h2>
<p>Version de l'outil : <code>{html.escape(stats['tracabilite']['version_outil'])}</code>. Empreinte {html.escape(stats['tracabilite']['empreinte_algorithme'])} du jeu mesuré : <code>{html.escape(stats['tracabilite']['empreinte_jeu_mesure'])}</code>. Deux rapports portant la même empreinte ont été calculés sur le même échantillon relu ; elle ne révèle aucun contenu.</p>
<p class="pied">Rapport du Fuitomètre. « La fuite ne se suppose pas, elle se mesure. » Ce document est agrégé : il ne contient aucune valeur réelle, aucun identifiant de document, aucun nom de fichier source et aucun exemple de donnée. Il doit être conservé avec le dossier de conformité ; les documents importés, les annotations et les exports doivent être supprimés après la mesure avec la commande de purge.</p>
</main></body></html>"""


def archiver_ancien_rapport(chemin_html: Path) -> list[str]:
    """Rename the report files left by an earlier run, so they cannot pass for the new result.

    Each file of the report (HTML, JSON, PDF, DPIA annex) gets ``-ANCIEN-<date and time of the file>``
    before its extension.

    Arguments:
        chemin_html: Path of the HTML report that was about to be written.

    Returns:
        The new paths of the renamed files, empty if there was nothing to rename.
    """
    return archiver_fichiers([
        chemin_html, chemin_html.with_suffix(".json"), chemin_html.with_suffix(".pdf"),
        chemin_html.with_name(chemin_html.stem + "-annexe-dpia.md"),
    ])


def archiver_fichiers(candidats: list[Path]) -> list[str]:
    """Rename the existing files of a list with ``-ANCIEN-<date and time of the file>`` before their extension.

    Arguments:
        candidats: Paths that may exist.

    Returns:
        The new paths of the files that were renamed, in the same folder.
    """
    archives = []
    for ancien in candidats:
        if not ancien.is_file():
            continue
        quand = datetime.fromtimestamp(ancien.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
        cible = ancien.with_name(f"{ancien.stem}-ANCIEN-{quand}{ancien.suffix}")
        numero = 1
        while cible.exists():
            numero += 1
            cible = ancien.with_name(f"{ancien.stem}-ANCIEN-{quand}-{numero}{ancien.suffix}")
        ancien.rename(cible)
        archives.append(str(cible))
    return archives


def chemin_rapport_html(espace: str | Path, sortie: str | Path | None = None) -> Path:
    """Path of the HTML report: the given one, or the ``rapports`` folder of the workspace."""
    if sortie is None:
        return dossier_rapports(espace) / FICHIER_RAPPORT
    chemin_html = Path(sortie).expanduser()
    if not chemin_html.is_absolute():
        chemin_html = (Path.cwd() / chemin_html).resolve()
    if chemin_html.suffix.lower() not in (".html", ".htm"):
        chemin_html = chemin_html.with_suffix(".html")
    return chemin_html


def generer_rapport(
    espace: str | Path,
    sortie: str | Path | None = None,
    pack: str | None = None,
    partiel: bool = False,
    fictif: bool = False,
    pdf: bool = False,
    dpia: bool = False,
    connecteur: str | Connecteur | None = None,
    reference: str | None = None,
) -> dict:
    """Write the HTML report and its aggregated JSON equivalent.

    Arguments:
        espace: Working folder to analyze.
        sortie: Path of the HTML file, or ``None`` for the ``rapports`` folder of the workspace.
        pack: Detection pack to replay, or ``None`` for the one from the import.
        partiel: Accept a report limited to the reviewed documents.
        fictif: Add the "Exemple fictif" mention.
        pdf: Also write a PDF next to the HTML file (requires ``reportlab``).
        dpia: Also write the Markdown annex for a data protection impact assessment.
        connecteur: Masking tool to measure, see :func:`construire_statistiques`.
        reference: Annotation reference, see :func:`construire_statistiques`.

    Returns:
        Paths of the produced files (``pdf`` and ``dpia`` keys only when requested),
        with their statistics.

    Raises:
        PdfIndisponible: If a PDF is requested and ``reportlab`` is not installed.
        Exception: Any refusal of the measurement. The report files of an earlier run are then
            renamed with their date (see :func:`archiver_ancien_rapport`), and the exception
            carries their new paths in ``archives``.
    """
    if pdf:
        from .rapport_pdf import verifier_disponible

        verifier_disponible()
    chemin_html = chemin_rapport_html(espace, sortie)
    try:
        stats = construire_statistiques(espace, pack=pack, partiel=partiel, fictif=fictif, connecteur=connecteur, reference=reference)
    except Exception as refus:
        refus.archives = archiver_ancien_rapport(chemin_html)
        raise
    chemin_json = chemin_html.with_suffix(".json")
    _ecrire_texte(chemin_html, rendre_rapport_html(stats))
    _ecrire_texte(chemin_json, json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
    resultat = {"html": str(chemin_html), "json": str(chemin_json), "statistiques": stats}
    if pdf:
        from .rapport_pdf import ecrire_rapport_pdf

        resultat["pdf"] = ecrire_rapport_pdf(stats, chemin_html.with_suffix(".pdf"))
    if dpia:
        from .dpia import rendre_annexe_dpia

        chemin_dpia = chemin_html.with_name(chemin_html.stem + "-annexe-dpia.md")
        _ecrire_texte(chemin_dpia, rendre_annexe_dpia(stats))
        resultat["dpia"] = str(chemin_dpia)
    return resultat
