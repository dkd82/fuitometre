"""Local list of the values a masking tool left readable, for the person who fixes it.

The list answers a technician's question after a measurement: which values were
not masked, where, and what to look at. It applies exactly the leak rule of the
report, since both call :func:`fuitometre.rapport.mesurer_espace`.

The file **contains real values**. It is written in ``donnees/fuites/`` of the
workspace (owner-only permissions), starts with a visible warning, is never read
by the report and is deleted by ``purger`` with the rest of ``donnees/``. Nothing
is written to the console or to the logs except counters and the file path.

Fuitomètre never changes the customer's tool. It only suggests a generic track
(dictionary, pattern or setting).

Example:
    >>> from fuitometre.fuites import lister_fuites
    >>> liste = lister_fuites("./espace-fuitometre")
    >>> liste["fichier_md"]
"""
from __future__ import annotations

import html
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from .connecteurs import Connecteur
from .espace import SOUS_FUITES, _ecrire_json, _ecrire_texte, dossier_donnees, lire_manifeste
from .rapport import _empreinte_jeu, archiver_fichiers, mesurer_espace

AVERTISSEMENT = (
    "ATTENTION : ce fichier contient des valeurs réelles (données personnelles non masquées). "
    "Il reste sur ce poste, dans le dossier donnees/ de l'espace, ne le diffusez pas et supprimez-le "
    "avec « purger » une fois les corrections faites. Il n'entre jamais dans le rapport. "
    "Sous Windows, les droits réservés au propriétaire (mode 600) ne s'appliquent pas : le fichier hérite des droits "
    "du dossier parent et n'est pas forcément protégé ; gardez l'espace dans votre profil utilisateur."
)
FICHIER_MD = "fuites.md"
FICHIER_JSON = "fuites.json"
LARGEUR_CONTEXTE = 35

CAUSES = {
    "non_detecte": "Aucune règle du Sas ne reconnaît cette valeur.",
    "detection_partielle": "Le Sas ne détecte qu'une partie de cette valeur.",
    "mot_ajoute": "Un mot de la valeur est ajouté ailleurs dans la sortie de l'outil.",
    "ecriture_differente": "La valeur est retrouvée dans la sortie sous une autre écriture (espaces, ponctuation, +33…).",
    "a_examiner": "Cause non démontrable automatiquement : à examiner avec le contexte.",
}


def forme(valeur: str) -> str:
    """Shape of a value, without its content: ``REF-7741`` gives ``A+-9+``, ``Marie Dupont`` gives ``Aa+ Aa+``."""
    classes = []
    for c in valeur:
        classe = "9" if c.isdigit() else "A" if c.isupper() else "a" if c.islower() else c
        if classes and classes[-1][0] == classe and classe in "9Aa":
            classes[-1] = (classe, True)
        else:
            classes.append((classe, False))
    sortie = []
    for i, (classe, repete) in enumerate(classes):
        sortie.append(classe + ("+" if repete else ""))
    # A capital followed by lowercase letters is one word: "A" + "a+" becomes "Aa+".
    return re.sub(r"A(a\+?)", r"Aa+", "".join(sortie))


def cause(detail: dict) -> str:
    """Cause of a leak, only when it can be shown from the measurement; else ``a_examiner``."""
    if detail["origine"] == "mot_ajoute":
        return "mot_ajoute"
    if detail["origine"] == "ecriture_differente":
        return "ecriture_differente"
    if detail["couverture"] == "aucune":
        return "non_detecte"
    if detail["couverture"] == "partielle":
        return "detection_partielle"
    return "a_examiner"


def piste(cause_code: str, forme_valeur: str) -> str:
    """Generic track to explore for a group, never a change made to the tool."""
    if cause_code in ("mot_ajoute", "ecriture_differente"):
        return (
            "réglage : vérifier dans la configuration de l'outil où la valeur est réécrite ou recopiée "
            "(en-têtes, signatures, champs de synthèse) et normaliser l'écriture avant le masquage."
        )
    if cause_code == "detection_partielle":
        return "réglage : élargir la règle qui couvre déjà cette valeur, pour qu'elle couvre la valeur entière."
    if any(c.isdigit() for c in forme_valeur):
        base = "motif : ajouter un motif (expression régulière) qui couvre cette forme de valeur."
    else:
        base = "dictionnaire : ajouter ces valeurs, ou une liste de même nature, au dictionnaire de l'outil."
    if cause_code == "a_examiner":
        base += " Cause non démontrée : confirmez avec le contexte avant de corriger."
    return base


def _contexte(texte: str, debut: int, fin: int) -> str:
    """Short context around a value, the value between ``>>`` and ``<<``, on one line."""
    avant = texte[max(0, debut - LARGEUR_CONTEXTE):debut]
    apres = texte[fin:fin + LARGEUR_CONTEXTE]
    return re.sub(r"\s+", " ", f"{avant}>>{texte[debut:fin]}<<{apres}").strip()


def archiver_ancienne_liste(espace: str | Path) -> list[str]:
    """Rename the previous ``fuites.md`` and ``fuites.json`` with ``-ANCIEN-<date>``, in the same folder.

    Returns:
        The new paths of the renamed files.
    """
    dossier = dossier_donnees(espace) / SOUS_FUITES
    return archiver_fichiers([dossier / FICHIER_MD, dossier / FICHIER_JSON])


def sur(texte: str) -> str:
    """Render untrusted text for the Markdown file: on one line, escaped, between quotes and backticks.

    Line breaks and control characters become visible escapes, HTML characters and backticks become
    entities, so that a value or a file name can neither add HTML, nor break the structure of the file,
    nor start a line with ``=``, ``+``, ``-`` or ``@``.
    """
    return "`" + html.escape(json.dumps(texte, ensure_ascii=False), quote=False).replace("`", "&#96;") + "`"


def lister_fuites(
    espace: str | Path,
    connecteur: str | Connecteur | None = None,
    pack: str | None = None,
    partiel: bool = False,
    reference: str | None = None,
) -> dict:
    """List the values left readable, with the same rule as the report, and write them locally.

    Arguments:
        espace: Working folder containing the reviewed documents.
        connecteur: Masking tool to measure, as for :func:`fuitometre.rapport.construire_statistiques`.
        pack: Detection pack to replay (Sas only).
        partiel: Accept a list limited to the reviewed documents.
        reference: Annotation reference.

    Returns:
        Totals (``documents``, ``documents_avec_fuite``, ``valeurs_non_masquees``, ``par_type``),
        ``groupes`` of similar cases, ``fuites`` one by one (real values, keep local) and the paths
        of the two written files ``fichier_md`` and ``fichier_json``.

    Raises:
        MesureInvalide: If the output of the tool is not the masked text.
        Exception: Any other refusal or failure of the measurement. The previous ``fuites.md`` and
            ``fuites.json`` are then renamed with ``-ANCIEN-<date>`` in the same folder, and the
            exception carries their new paths in ``archives``.
    """
    dossier = dossier_donnees(espace) / SOUS_FUITES
    try:
        mesure = mesurer_espace(espace, pack=pack, partiel=partiel, connecteur=connecteur, reference=reference)
    except Exception as refus:
        # The new measurement failed: the previous list no longer matches, it must not pass for the current one.
        refus.archives = archiver_ancienne_liste(espace)
        raise
    textes = {d["id"]: d["texte"] for d in mesure["docs"]}
    sources = {m["id"]: m.get("source") or m["id"] for m in lire_manifeste(espace)["documents"]}
    resultat = mesure["resultat"]
    fuites = []
    for i, d in enumerate(sorted(resultat["details"], key=lambda x: (x["doc"], x["debut"])), start=1):
        code = cause(d)
        fuites.append({
            "numero": f"F{i:03d}",
            "type": d["type"],
            "valeur": d["valeur"],
            "contexte": _contexte(textes[d["doc"]], d["debut"], d["fin"]),
            "document": sources[d["doc"]],
            "cause": code,
            "cause_texte": CAUSES[code],
            "forme": forme(d["valeur"]),
        })
    groupes: dict[tuple, dict] = {}
    for f in fuites:
        cle = (f["type"], f["cause"], f["forme"])
        g = groupes.setdefault(cle, {
            "type": f["type"], "cause": f["cause"], "cause_texte": f["cause_texte"], "forme": f["forme"],
            "nombre": 0, "documents": set(), "fuites": [], "piste": piste(f["cause"], f["forme"]),
        })
        g["nombre"] += 1
        g["documents"].add(f["document"])
        g["fuites"].append(f["numero"])
    liste_groupes = [{**g, "documents": len(g["documents"])} for g in sorted(groupes.values(), key=lambda g: (-g["nombre"], g["type"]))]
    sortie = {
        "avertissement": AVERTISSEMENT,
        "date": datetime.now().isoformat(timespec="seconds"),
        "outil_mesure": f"{mesure['type_outil']} : {mesure['pack_affiche']}",
        "empreinte_echantillon": _empreinte_jeu(mesure["docs"]),
        "outil": mesure["pack_affiche"],
        "type_outil": mesure["type_outil"],
        "documents": resultat["docs"],
        "documents_avec_fuite": len(resultat["fuites"]),
        "valeurs_non_masquees": len(fuites),
        "par_type": dict(Counter(f["type"] for f in fuites)),
        "groupes": liste_groupes,
        "fuites": fuites,
        "fichier_md": str(dossier / FICHIER_MD),
        "fichier_json": str(dossier / FICHIER_JSON),
    }
    _ecrire_texte(dossier / FICHIER_MD, rendre_md(sortie))
    _ecrire_json(dossier / FICHIER_JSON, sortie)
    return sortie


def rendre_md(liste: dict) -> str:
    """Readable version of the list, warning first."""
    l = [
        liste["avertissement"], "",
        "# Valeurs non masquées", "",
        (
            f"Date : {liste['date']}. Outil mesuré : {sur(liste['outil_mesure'])}. "
            f"Empreinte de l'échantillon : {liste['empreinte_echantillon']}. "
            f"{liste['valeurs_non_masquees']} valeur(s) non masquée(s) dans {liste['documents_avec_fuite']} "
            f"document(s) sur {liste['documents']}. "
            "Même règle de fuite que le rapport : une valeur fuit dès qu'un de ses mots reste lisible."
        ), "",
        "## Cas semblables et piste", "",
    ]
    for g in liste["groupes"]:
        l += [
            f"- **{g['type']}** : {g['nombre']} cas dans {g['documents']} document(s), forme {sur(g['forme'])}. "
            + f"{g['cause_texte']} Piste : {g['piste']} ({', '.join(g['fuites'])})"
        ]
    l += ["", "## Détail", ""]
    for f in liste["fuites"]:
        l += [
            f"### {f['numero']} · {f['type']}", "",
            f"- Valeur : {sur(f['valeur'])}", f"- Contexte : {sur(f['contexte'])}", f"- Document : {sur(f['document'])}",
            f"- Cause : {f['cause_texte']}", "",
        ]
    l += ["Fuitomètre ne modifie jamais l'outil de masquage : ces pistes sont à appliquer par vous, dans votre outil.", ""]
    return "\n".join(l)
