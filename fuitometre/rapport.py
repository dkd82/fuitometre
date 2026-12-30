"""Rapport agrégé pour la DSI et le DPO.

Le rapport ne contient que des comptes et des taux : aucune valeur réelle, aucun
identifiant de document et aucun nom de fichier source. Il combine le taux de
fuite global avec un intervalle de confiance de Wilson à 95 %, les résultats par
type de donnée et par format, des indicateurs complémentaires et les limites de
la mesure.

Exemple :
    >>> from fuitometre.rapport import generer_rapport
    >>> sortie = generer_rapport("espace-fuitometre")
    >>> sortie["statistiques"]["taux_fuite"]["taux_pourcent"]
"""
from __future__ import annotations

import html
import json
from collections import Counter
from datetime import date
from pathlib import Path

from sas.banc import evalue, wilson
from sas.detection import Detecteur

from .espace import (
    _documents_annotes,
    _ecrire_texte,
    dossier_rapports,
    lire_manifeste,
)

FICHIER_RAPPORT = "rapport-fuitometre.html"


def _pourcent(numerateur: float, denominateur: float) -> float | None:
    """Calcule un pourcentage arrondi à deux décimales, ou ``None`` si le dénominateur est nul."""
    if not denominateur:
        return None
    return round(100.0 * numerateur / denominateur, 2)


def construire_statistiques(
    espace: str | Path,
    pack: str | None = None,
    partiel: bool = False,
    fictif: bool = False,
) -> dict:
    """Calcule les agrégats du rapport à partir des annotations relues.

    Arguments :
        espace: Dossier de travail contenant les documents et leurs annotations.
        pack: Pack de détection à rejouer, ou ``None`` pour reprendre celui de l'import.
        partiel: Accepte un rapport limité aux documents déjà relus.
        fictif: Ajoute la mention « Exemple fictif » au rapport produit.

    Retours :
        Dictionnaire sérialisable en JSON contenant le périmètre, le taux de fuite
        avec son intervalle de confiance, les résultats par type et par format, et
        les indicateurs complémentaires.
    """
    manifeste = lire_manifeste(espace)
    docs, restants = _documents_annotes(espace, partiel=partiel)
    detecteur = Detecteur(pack or manifeste.get("pack") or "rh")
    resultat = evalue(docs, detecteur)
    pack_affiche = str(detecteur.pack)
    if "/" in pack_affiche or "\\" in pack_affiche:
        pack_affiche = Path(pack_affiche).stem
    mode_affiche = detecteur.mode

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
    }

    formats_importes = Counter(meta.get("format", "") for meta in manifeste["documents"])
    stats = {
        "produit": "Fuitomètre",
        "fictif": bool(fictif),
        "titre": "Rapport du Fuitomètre",
        "sous_titre": "Mesure des fuites résiduelles de la pseudonymisation",
        "destinataires": "DSI et DPO",
        "date": date.today().isoformat(),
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
    }
    return stats


def _pc(valeur: float | None) -> str:
    """Formate un pourcentage à la française avec une décimale."""
    if valeur is None:
        return "sans objet"
    return f"{valeur:.1f} %".replace(".", ",")


def _entier(valeur: int) -> str:
    """Formate un entier avec un espace fine insécable comme séparateur de milliers."""
    return f"{valeur:,}".replace(",", "\u202f")


def _intervalle(ic: list[float]) -> str:
    """Formate les bornes d'un intervalle de confiance en français."""
    return f"{ic[0]:.1f} % à {ic[1]:.1f} %".replace(".", ",")


def _lignes_types(stats: dict) -> str:
    """Construit les lignes HTML du tableau par type de donnée."""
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
    """Construit les lignes HTML du tableau par format de fichier."""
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


def _liste_limites(stats: dict) -> str:
    """Construit la liste HTML des limites qui s'appliquent à la mesure."""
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
        "Il ne préjuge ni d'un autre pack, ni d'une autre version, ni d'un autre lot de documents."),
        ("La pseudonymisation n'est pas une anonymisation : le RGPD continue de s'appliquer. Ce rapport "
        "documente un risque résiduel, il ne le supprime pas et ne constitue pas une preuve d'absence de fuite."),
    ]
    if stats["partiel"]:
        limites.insert(
            0,
            f"Rapport partiel : {_entier(d['non_relus'])} document(s) importé(s) ne sont pas encore relus et "
            "sont exclus du calcul.",
        )
    if d["scannes_exclus"]:
        limites.append(
            "Les PDF probablement scannés doivent être traités par OCR puis importés à nouveau pour entrer "
            "dans le périmètre ; ils ne sont pas comptés comme protégés."
        )
    return "\n".join(f"<li>{html.escape(x)}</li>" for x in limites)


def rendre_rapport_html(stats: dict) -> str:
    """Produit le HTML final à partir des seuls agrégats.

    Arguments :
        stats: Dictionnaire renvoyé par :func:`construire_statistiques`.

    Retours :
        Document HTML autonome, sans ressource externe ni valeur réelle.
    """
    t = stats["taux_fuite"]
    d = stats["documents"]
    ind = stats["indicateurs"]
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
    <svg viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="16" fill="#12302d"/><path d="M16 43a20 20 0 0 1 32 0" fill="none" stroke="#d9ebe6" stroke-width="5" stroke-linecap="round"/><path d="M32 43 44 26" fill="none" stroke="#ffc247" stroke-width="4" stroke-linecap="round"/><circle cx="32" cy="43" r="4" fill="#ffc247"/><path d="M20 49h9M35 49h9" fill="none" stroke="#d9ebe6" stroke-width="2.4" stroke-linecap="round" opacity=".65"/></svg>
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
<tr><td>Données annotées présentes</td><td>{_entier(ind['donnees_presentes'])}</td></tr>
<tr><td>Données non masquées</td><td>{_entier(ind['donnees_non_masquees'])} ({_pc(ind['taux_donnees_non_masquees_pourcent'])})</td></tr>
<tr><td>Masquages inutiles</td><td>{_entier(ind['masquages_inutiles'])} sur {_entier(ind['jetons_produits'])} jetons ({_pc(ind['taux_masquages_inutiles_pourcent'])})</td></tr>
<tr><td>Restaurations exactes</td><td>{_entier(ind['restaurations_exactes'])} ({_pc(ind['taux_restauration_exacte_pourcent'])})</td></tr>
<tr><td>Documents bloqués par le contrôle</td><td>{_entier(ind['documents_bloques'])}</td></tr>
<tr><td>Documents avec au moins une alerte</td><td>{_entier(ind['documents_avec_alerte'])}</td></tr>
</tbody>
</table></div>
<h2>Méthode</h2>
<p>Chaque document est annoté manuellement après relecture intégrale. Les entités annotées (positions en caractères, fin exclue) servent de référence. Une donnée annotée compte comme non masquée dès qu'un seul de ses mots reste lisible dans le texte produit par le Sas. Un document est compté « avec fuite » dès qu'au moins une de ses données annotées n'est pas entièrement masquée. L'intervalle de confiance est calculé par la méthode de Wilson au seuil de 95 %.</p>
<p>Le taux par type rapporte le nombre d'occurrences non masquées au nombre d'occurrences annotées. Le taux par format rapporte le nombre de documents avec fuite au nombre de documents analysés de ce format. Un masquage inutile est un jeton qui ne recouvre aucune donnée annotée. La restauration exacte compare le texte masqué puis restauré au texte d'origine, sans appeler de modèle de langage.</p>
<h2>Limites</h2>
<ul>{_liste_limites(stats)}</ul>
<p class="pied">Rapport du Fuitomètre. « La fuite ne se suppose pas, elle se mesure. » Ce document est agrégé : il ne contient aucune valeur réelle, aucun identifiant de document, aucun nom de fichier source et aucun exemple de donnée. Il doit être conservé avec le dossier de conformité ; les documents importés, les annotations et les exports doivent être supprimés après la mesure avec la commande de purge.</p>
</main></body></html>"""


def generer_rapport(
    espace: str | Path,
    sortie: str | Path | None = None,
    pack: str | None = None,
    partiel: bool = False,
    fictif: bool = False,
) -> dict:
    """Écrit le rapport HTML et son équivalent JSON agrégé.

    Arguments :
        espace: Dossier de travail à analyser.
        sortie: Chemin du fichier HTML, ou ``None`` pour le dossier ``rapports`` de l'espace.
        pack: Pack de détection à rejouer, ou ``None`` pour celui de l'import.
        partiel: Accepte un rapport limité aux documents relus.
        fictif: Ajoute la mention « Exemple fictif ».

    Retours :
        Chemins du HTML et du JSON produits, avec leurs statistiques.
    """
    stats = construire_statistiques(espace, pack=pack, partiel=partiel, fictif=fictif)
    if sortie is None:
        chemin_html = dossier_rapports(espace) / FICHIER_RAPPORT
    else:
        chemin_html = Path(sortie).expanduser()
        if not chemin_html.is_absolute():
            chemin_html = (Path.cwd() / chemin_html).resolve()
        if chemin_html.suffix.lower() not in (".html", ".htm"):
            chemin_html = chemin_html.with_suffix(".html")
    chemin_json = chemin_html.with_suffix(".json")
    _ecrire_texte(chemin_html, rendre_rapport_html(stats))
    _ecrire_texte(chemin_json, json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
    return {"html": str(chemin_html), "json": str(chemin_json), "statistiques": stats}
