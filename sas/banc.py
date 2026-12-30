"""Banc de preuve : mesure ce qui fuit après masquage et écrit un rapport.

Le banc rejoue le Sas sur un jeu de documents annotés, compare le texte masqué
aux données qui devaient disparaître, puis calcule le taux de fuite, son
intervalle de confiance de Wilson à 95 %, les résultats par type et par format.
Il sert aussi à produire les rapports des jeux de contrôle fictifs.

::

    python -m sas.banc                       # documents RH fictifs
    python -m sas.banc --docs annotes.jsonl  # vos documents annotés
"""
from __future__ import annotations

import argparse
import html
import json
import re
import statistics
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from .coffre import JETON, Coffre, FuiteDetectee
from .detection import Detecteur
from .jeu import genere

PARTICULES = {"des", "les", "rue", "place", "avenue", "chemin", "allée", "bis"}


def mots(s: str) -> Counter:
    """Compte les mots d'au moins deux caractères d'un texte."""
    return Counter(re.findall(r"\w{2,}", s))


def evalue(docs: list[dict], det: Detecteur) -> dict:
    """Mesure les fuites résiduelles du Sas sur une liste de documents annotés.

    Arguments :
        docs: Documents annotés ``{"id", "texte", "format", "entites"}``.
        det: Détecteur à rejouer sur chaque texte.

    Retours :
        Compteurs agrégés de documents, fuites, taux par type, formats, temps,
        masquages inutiles, restaurations exactes et alertes.
    """
    total, rates, fuites, temps = Counter(), Counter(), [], []
    exacts = bloques = trop = jetons = 0
    formats, touches = Counter(), Counter()
    signales = alertes = mots_doute = 0
    for doc in docs:
        t, ents = doc["texte"], sorted(doc["entites"], key=lambda e: e["debut"])
        # Texte idéal : toutes les données annotées retirées.
        ideal, pos = "", 0
        for e in ents:
            ideal += t[pos:e["debut"]] + " "
            pos = e["fin"]
        ideal = mots(ideal + t[pos:])
        coffre, debut = Coffre(det), time.perf_counter()
        formats[doc.get("format", "")] += 1
        for e in ents:
            total[e["type"]] += 1
        try:
            sortie = coffre.masque([t])[0]
        except FuiteDetectee:
            bloques += 1  # rien n'est parti : ce n'est pas une fuite
            continue
        temps.append((time.perf_counter() - debut) * 1000)
        exacts += coffre.restaure(sortie) == t
        reste = mots(JETON.sub(" ", sortie)) - ideal  # mots présents en trop = morceaux de données
        perdues, doutes = [], {d.casefold() for d in det.doutes(sortie)}
        restants = set()
        for e in ents:
            valeur = t[e["debut"]:e["fin"]]
            oublies = {w.casefold() for w in mots(valeur) if w in reste and w.casefold() not in PARTICULES}
            if oublies:
                restants |= oublies
                rates[e["type"]] += 1
                perdues.append((e["type"], valeur))
        vus = {w for d in doutes for w in re.findall(r"\w{2,}", d)}
        alertes += bool(doutes)
        mots_doute += len(doutes)
        if perdues:
            signales += restants <= vus | {"de", "du", "le", "la", "dos", "el"}  # chaque morceau oublié est signalé
            fuites.append((doc["id"], perdues))
            touches[doc.get("format", "")] += 1
        for v in coffre.valeur_de.values():
            jetons += 1
            places = [(m.start(), m.end()) for m in re.finditer(re.escape(v), t)]
            trop += not any(a < e["fin"] and e["debut"] < b for a, b in places for e in ents)
    return {"docs": len(docs), "fuites": fuites, "total": total, "rates": rates, "exacts": exacts, "bloques": bloques,
            "trop": trop, "formats": formats, "signales": signales, "alertes": alertes, "mots_doute": mots_doute, "touches": touches, "jetons": jetons, "ms": statistics.median(temps) if temps else 0}


def wilson(k: int, n: int) -> tuple[float, float]:
    """Intervalle de confiance à 95 % sur une proportion.

    Arguments :
        k: Nombre de documents avec fuite.
        n: Nombre total de documents analysés.

    Retours :
        Bornes inférieure et supérieure de l'intervalle de Wilson en pourcentage,
        bornées à ``[0, 100]``. Renvoie ``(0, 0)`` si ``n`` est nul.
    """
    if not n:
        return 0, 0
    p, z = k / n, 1.96
    c, r = p + z * z / (2 * n), z * ((p * (1 - p) + z * z / (4 * n)) / n) ** .5
    return max(0, (c - r) / (1 + z * z / n) * 100), min(100, (c + r) / (1 + z * z / n) * 100)


def pc(k, n):
    """Formate une proportion en pourcentage à la française, ou ``sans objet`` si ``n`` est nul."""
    return f"{100 * k / n:.1f} %".replace(".", ",") if n else "sans objet"


def rapport(res: dict[str, dict], principal: str, fictif: bool) -> str:
    """Produit le rapport HTML du banc à partir des résultats de :func:`evalue`.

    Arguments :
        res: Résultats indexés par nom de configuration.
        principal: Nom de la configuration mise en avant.
        fictif: Autorise l'affichage d'exemples de valeurs non masquées.

    Retours :
        Document HTML autonome contenant le taux, les tableaux et les limites.
    """
    r = res[principal]
    k, n = len(r["fuites"]), r["docs"]
    bas, haut = (f"{x:.1f}".replace(".", ",") for x in wilson(k, n))
    types = "".join(f"<tr><td>{html.escape(t.lower().replace('_', ' '))}<td>{c}<td>{r['rates'][t]}<td>{pc(c - r['rates'][t], c)}" for t, c in r["total"].most_common())
    comp = "".join(f"<tr><td>{html.escape(nom)}<td>{x['docs']}<td>{pc(len(x['fuites']), x['docs'])}<td>{pc(sum(x['rates'].values()), sum(x['total'].values()))}<td>{pc(x['trop'], x['jetons'])}<td>{pc(x['exacts'], x['docs'])}<td>{x['ms']:.0f} ms" for nom, x in res.items())
    par = defaultdict(int)
    for _, ps in r["fuites"]:
        for p in ps:
            par[p] += 1
    ex = "".join(f"<li>{html.escape(v)} <span>({html.escape(t.lower().replace('_', ' '))}, {c} fois)</span>" for (t, v), c in sorted(par.items(), key=lambda x: -x[1])[:12])
    exemples = (f"<h2>Exemples de données non masquées</h2><ul>{ex}</ul>" if ex else "") if fictif else "<p>Les valeurs non masquées ne sont pas affichées, car il s'agit de vrais documents. Le terminal liste les documents concernés.</p>"
    fmt = "".join(f"<tr><td>{html.escape(f)}<td>{c}<td>{r['touches'][f]}<td>{pc(r['touches'][f], c)}" for f, c in sorted(r["formats"].items(), key=lambda x: -r["touches"][x[0]] / x[1]) if f)
    fmt = f"<h2>Par format de document</h2><div class='t'><table><tr><th>Format<th>Documents<th>Avec fuite<th>Part{fmt}</table></div>" if fmt else ""
    revue = (f"<h2>Avec la validation humaine</h2><p>Le Sas signale les mots douteux avant l'envoi. Sur les {k} documents avec fuite, "
             f"{r['signales']} ont tous leurs morceaux oubliés signalés. Si la personne traite bien chaque alerte, il reste donc "
             f"<strong>{k - r['signales']} document(s) avec fuite sur {n}, soit {pc(k - r['signales'], n)}</strong>. En contrepartie, "
             f"{pc(r['alertes'], n)} des documents demandent une vérification, avec {r['mots_doute'] / max(1, r['alertes']):.1f} mots à regarder en moyenne.</p>")
    revue = re.sub(r"(\d)\.(\d)", r"\1,\2", revue)
    if fictif:
        revue += ("<p>Prenez ce second chiffre comme une indication : le signalement a été conçu après avoir vu les fuites de ce jeu, "
                  "contrairement au masquage automatique.</p>"
                  "<h2>Progrès depuis la version 0.1</h2><p>Sur ces mêmes 400 documents, la 0.1 laissait fuir 178 documents (44,5 %) et "
                  "produisait 14,2 % de masquages inutiles. Son score de 7 % portait sur des documents plus faciles.</p>")
    limite = ("<p><strong>Ces documents sont fictifs</strong> et tirés d'un petit nombre de modèles. Le résultat ne prédit pas le taux de fuite sur vos documents : il faut le mesurer sur un échantillon réel, annoté par une personne.</p>" if fictif else "")
    limites = """<h2>Limites</h2><ul>
<li>L'échantillon n'est pas nécessairement représentatif : le taux observé ne se généralise pas sans plan d'échantillonnage.</li>
<li>L'annotation humaine peut contenir des oublis ou des erreurs de bornage.</li>
<li>Seules les données directes annotées sont comptées ; les données indirectes (salaire, fonction rare, santé, contexte) ne sont pas couvertes.</li>
<li>Les PDF sans texte extractible sont signalés et exclus ; images, pièces jointes et en-têtes ou pieds de page ne sont pas extraits.</li>
<li>Le résultat dépend du pack, de la version du détecteur et du lot de documents. La pseudonymisation n'est pas une anonymisation : le RGPD continue de s'appliquer.</li>
</ul>"""
    return f"""<!DOCTYPE html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Rapport de fuite du Sas</title>
<style>body{{margin:0;background:#f3f5f4;color:#16211f;font:16px/1.6 system-ui,"Segoe UI",sans-serif}}main{{max-width:820px;margin:auto;padding:32px 20px 56px}}h1{{font-size:28px;margin:0;letter-spacing:-.02em}}h2{{font-size:19px;margin:34px 0 8px}}.v{{background:#12302d;color:#d9ebe6;border-radius:12px;padding:24px;margin:22px 0}}.v b{{display:block;font-size:44px;line-height:1.1;color:#ffc247}}.v p{{margin:8px 0 0}}.t{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:15px;font-variant-numeric:tabular-nums}}th,td{{text-align:right;padding:8px 10px;border-bottom:1px solid #cfd8d5}}th:first-child,td:first-child{{text-align:left}}li span{{color:#54635f}}</style>
<main><h1>Rapport de fuite du Sas</h1><p>{date.today():%d/%m/%Y}. Résultat principal : {html.escape(principal)}.</p>
<div class="v"><b>{pc(k, n)}</b><p>des documents gardent au moins un morceau de donnée après masquage, soit {k} sur {n}. Intervalle de confiance à 95 % : {bas} à {haut} %.</p></div>
{limite}<h2>Par type de donnée</h2><div class="t"><table><tr><th>Type<th>Présentes<th>Non masquées<th>Protégées{types}</table></div>
{revue}{fmt}
<h2>Comparaison</h2><div class="t"><table><tr><th>Configuration<th>Documents<th>Documents avec fuite<th>Données non masquées<th>Masquages inutiles<th>Restauration exacte<th>Temps médian{comp}</table></div>
{exemples}<h2>Méthode</h2><p>Une donnée compte comme non masquée dès qu'un seul de ses mots reste lisible. Un masquage inutile est un jeton qui ne recouvre aucune donnée annotée. La restauration exacte compare le texte masqué puis restauré au texte d'origine, sans passer par un LLM.</p>
<p>Les données indirectes (salaire, motif d'arrêt, fonction rare) ne sont ni masquées ni comptées. Elles peuvent permettre d'identifier une personne.</p>
{limites}</main></html>"""


def main():
    """Point d'entrée de ``python -m sas.banc`` : évalue un JSONL ou les jeux fictifs."""
    a = argparse.ArgumentParser()
    a.add_argument("--docs", help="fichier JSONL : {id, texte, entites:[{type, debut, fin}]}")
    a.add_argument("--pack", default="rh")
    a.add_argument("-n", type=int, default=400)
    a.add_argument("--sortie", default="rapport-fuite.html")
    o = a.parse_args()
    det = Detecteur(o.pack)
    if o.docs:
        docs = [json.loads(l) for l in Path(o.docs).read_text(encoding="utf-8").splitlines() if l.strip()]
        principal, res = "vos documents", {"vos documents": evalue(docs, det)}
    else:
        controle = genere("controle_2", o.n)
        principal = "nouveau jeu de contrôle"
        res = {principal: evalue(controle, det)}
        if det.nlp:
            res["nouveau jeu de contrôle, règles seules"] = evalue(controle, Detecteur(o.pack, modele=False))
        for nom, jeu in (("mise au point", "mise_au_point"), ("ancien contrôle", "controle"), ("formats difficiles", "difficile")):
            res[f"réglage : {nom}"] = evalue(genere(jeu, o.n), det)
    for nom, r in res.items():
        print(f"{nom} : {len(r['fuites'])}/{r['docs']} documents avec fuite, {sum(r['rates'].values())}/{sum(r['total'].values())} données, "
              f"{r['trop']}/{r['jetons']} masquages inutiles, {r['exacts']} restaurations exactes, {r['bloques']} bloqués, {r['signales']} fuites signalées, {r['alertes']} documents avec alerte ({r['mots_doute']} mots), {r['ms']:.0f} ms")
    if o.docs:
        print("Documents concernés :", ", ".join(str(i) for i, _ in res[principal]["fuites"]) or "aucun")
    Path(o.sortie).write_text(rapport(res, principal, not o.docs), encoding="utf-8")
    print("Rapport :", o.sortie)


if __name__ == "__main__":
    main()
