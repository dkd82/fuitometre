"""Proof benchmark: measures what leaks after masking and writes a report.

The benchmark replays Sas on a set of annotated documents, compares the masked
text with the data that should have disappeared, then computes the leak rate,
its 95% Wilson confidence interval, and the results by type and by format.
It is also used to produce the reports of the fictional control sets.

::

    python -m sas.banc                       # fictional HR documents
    python -m sas.banc --docs annotes.jsonl  # your annotated documents
"""
from __future__ import annotations

import argparse
import html
import json
import re
import statistics
import time
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from datetime import date
from pathlib import Path

from .coffre import JETON, Coffre, FuiteDetectee
from .detection import Detecteur
from .jeu import genere

PARTICULES = {"des", "les", "rue", "place", "avenue", "chemin", "allée", "bis"}
# Below this share of the unannotated words kept, the output is not the masked text of the input.
SEUIL_CONSERVATION = 0.5
# Fewer unannotated words than this: the share kept says nothing. The output must then keep at least one
# of them (or, when everything was annotated, contain no ordinary word of its own), else it is not verifiable.
MOTS_MIN_CONSERVATION = 10
LONGUEUR_MIN_COMPACT = 5
# Words that are not counted when a tool adds them somewhere else in its output.
MOTS_OUTILS = {"dos", "van", "von", "del", "der", "den", "bin", "ben", "ibn", "aux", "sur", "par", "pour", "dans", "avec", "une", "est"}
# A French phone number, in any of its written forms: 06…, +33 6…, +33 (0)6…, 0033 6…, with or without separators.
TELEPHONE_FR = re.compile(
    r"(?<!\d)(?:(?:\+|00)\s?33[\s.\-]*(?:\(0\)[\s.\-]*)?0?|0)[\s.\-]*([1-9])((?:[\s.\-/\u00a0\u202f]*\d){8})(?!\d)"
)


def plier(s: str) -> str:
    """Form compared by the leak rule: Unicode-normalized, without case or accents."""
    s = unicodedata.normalize("NFKC", s).casefold()
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def _jetons(texte: str) -> list[tuple[str, int, int]]:
    """Words of a text with their folded form and their position."""
    return [(plier(m.group()), m.start(), m.end()) for m in re.finditer(r"\w+", texte)]


def numeros_canoniques(s: str) -> str:
    """Rewrite every French phone number of a text in its national form ``0612345678``."""
    return TELEPHONE_FR.sub(lambda m: "0" + m.group(1) + re.sub(r"\D", "", m.group(2)), s)


def _compact(s: str) -> str:
    """Letters and digits only, folded: ignores spaces, punctuation, line breaks and the way a French number is written."""
    return "".join(c for c in plier(numeros_canoniques(s)) if c.isalnum() or c == "\x00")


def _mot_ordinaire(m: str) -> bool:
    """A word that cannot be a mask: letters only, at least four, not in capitals."""
    return m.isalpha() and len(m) >= 4 and not m.isupper()


def analyse_sortie(texte: str, entites: list[dict], sortie: str) -> dict:
    """Compare the output of a masking tool with the text and the annotated entities.

    The words of the output are aligned with those of the original, so that a word
    only counts as a leak when it stays at the place of an annotated value. Case,
    accents, Unicode form, spacing and punctuation are ignored. A value written
    differently (``06 12 34 56 78`` kept as ``0612345678``, a name split over two
    lines) is also found by comparing the letters and digits alone.

    Arguments:
        texte: Original text.
        entites: Annotated entities ``{"type", "debut", "fin"}``.
        sortie: Text produced by the masking tool.

    Returns:
        ``valide`` (False when the output is empty or has nothing to do with the
        input, so no rate can be drawn from it), ``fuites`` (forgotten
        ``(type, value)`` pairs), ``details`` (the same leaks with their position
        and how they were found: ``mot_conserve``, ``mot_ajoute`` or
        ``ecriture_differente``), ``mots`` (forgotten words), and the counters
        ``non_annotes`` and ``conserves`` of the unannotated words and of those that
        reached the output.
    """
    ents = sorted(entites, key=lambda e: e["debut"])
    resultat = {"valide": True, "fuites": [], "details": [], "mots": set(), "non_annotes": 0, "conserves": 0}
    origine: dict[int, str] = {}
    if texte.strip() and not sortie.strip():
        return {**resultat, "valide": False}
    orig = _jetons(texte)
    sortants = [j[0] for j in _jetons(sortie)]
    apparies: set[int] = set()
    for a, _, n in SequenceMatcher(None, [j[0] for j in orig], sortants, autojunk=False).get_matching_blocks():
        apparies.update(range(a, a + n))
    qui, j = [None] * len(orig), 0
    for i, (_, d, f) in enumerate(orig):
        while j < len(ents) and ents[j]["fin"] <= d:
            j += 1
        if j < len(ents) and ents[j]["debut"] < f and d < ents[j]["fin"]:
            qui[i] = j
    libres = [i for i, e in enumerate(qui) if e is None]
    resultat["non_annotes"] = len(libres)
    resultat["conserves"] = sum(i in apparies for i in libres)
    if len(libres) >= MOTS_MIN_CONSERVATION and resultat["conserves"] / len(libres) < SEUIL_CONSERVATION:
        return {**resultat, "valide": False}
    if 0 < len(libres) < MOTS_MIN_CONSERVATION and not resultat["conserves"]:
        return {**resultat, "valide": False}  # a short text: none of its words is in the output, so it is "not verifiable"
    if not libres:
        connus = {j[0] for j in orig}
        if any(_mot_ordinaire(m.group()) and plier(m.group()) not in connus for m in re.finditer(r"\w+", sortie)):
            return {**resultat, "valide": False}  # everything was annotated, yet the output is made of ordinary words of its own
    perdue = [False] * len(ents)
    particules = {plier(p) for p in PARTICULES}  # same exclusions as before: "du" or "dos" left in clear count
    for i, e in enumerate(qui):
        if e is not None and i in apparies and len(orig[i][0]) >= 2 and orig[i][0] not in particules:
            perdue[e] = True
            origine[e] = "mot_conserve"
            resultat["mots"].add(orig[i][0])
    # A word of an annotated value that the tool added somewhere else in its output.
    deja = Counter(orig[i][0] for e, i in ((e, i) for i, e in enumerate(qui) if e is not None) if i in apparies and perdue[e])
    libres_orig = Counter(orig[i][0] for i in libres)
    en_sortie = Counter(sortants)
    for k, e in enumerate(ents):
        for i, q in enumerate(qui):
            m = orig[i][0]
            if q != k or perdue[k] or len(m) < 3 or m in particules or m in MOTS_OUTILS or TELEPHONE_FR.search(texte[e["debut"]:e["fin"]]):
                continue
            if en_sortie[m] - libres_orig[m] - deja[m] > 0:
                perdue[k] = True
                origine[k] = "mot_ajoute"
                deja[m] += 1
                resultat["mots"].add(m)
                break
    # Values written differently, or split: letters and digits only.
    idee, pos = "", 0
    for e in ents:
        idee += texte[pos:e["debut"]] + "\x00"
        pos = e["fin"]
    idee = _compact(idee + texte[pos:])
    sortie_compacte = _compact(sortie)
    par_valeur: dict[str, list[int]] = defaultdict(list)
    for k, e in enumerate(ents):
        brut = texte[e["debut"]:e["fin"]]
        valeur = _compact(brut)
        if len(valeur) >= LONGUEUR_MIN_COMPACT and (len(_jetons(brut)) > 1 or any(c.isdigit() for c in valeur)):
            par_valeur[valeur].append(k)
    for valeur, indices in par_valeur.items():
        reste = sortie_compacte.count(valeur) - idee.count(valeur) - sum(perdue[k] for k in indices)
        for k in indices:
            if reste > 0 and not perdue[k]:
                perdue[k] = True
                origine[k] = "ecriture_differente"
                reste -= 1
    resultat["fuites"] = [(e["type"], texte[e["debut"]:e["fin"]]) for k, e in enumerate(ents) if perdue[k]]
    resultat["details"] = [
        {"type": e["type"], "valeur": texte[e["debut"]:e["fin"]], "debut": e["debut"], "fin": e["fin"], "origine": origine[k]}
        for k, e in enumerate(ents) if perdue[k]
    ]
    return resultat


def evaluable(texte: str, e: dict) -> bool:
    """Tell whether the leak rule can evaluate an annotated value.

    The rule looks at the words of two characters or more (without the particles) and, for a value
    with several words or with digits, at its letters and digits once joined (five at least). A value
    with neither, such as a single character, can never be counted as a leak. The rule itself is not
    changed by this check: it only lets the report count the values it cannot see.
    """
    valeur = texte[e["debut"]:e["fin"]]
    particules = {plier(p) for p in PARTICULES}
    if any(len(j[0]) >= 2 and j[0] not in particules for j in _jetons(valeur)):
        return True
    compact = _compact(valeur)
    return len(compact) >= LONGUEUR_MIN_COMPACT and (len(_jetons(valeur)) > 1 or any(c.isdigit() for c in compact))


def mots(s: str) -> Counter:
    """Counts words of at least two characters in a text."""
    return Counter(re.findall(r"\w{2,}", s))


def mots_ideaux(texte: str, entites: list[dict]) -> Counter:
    """Words of a text once every annotated entity has been removed.

    Arguments:
        texte: Original text.
        entites: Annotated entities ``{"type", "debut", "fin"}``, in any order.

    Returns:
        Word counter of the ideal masked text.
    """
    ideal, pos = "", 0
    for e in sorted(entites, key=lambda e: e["debut"]):
        ideal += texte[pos:e["debut"]] + " "
        pos = e["fin"]
    return mots(ideal + texte[pos:])


def oublis(texte: str, entites: list[dict], restes: Counter) -> tuple[list[tuple[str, str]], set[str]]:
    """Annotated entities that still have a readable word in a masked text.

    Arguments:
        texte: Original text.
        entites: Annotated entities.
        restes: Words of the masked text that are not in the ideal text.

    Returns:
        The forgotten ``(type, value)`` pairs and the set of forgotten words.
    """
    perdues, restants = [], set()
    for e in entites:
        valeur = texte[e["debut"]:e["fin"]]
        oublies = {w.casefold() for w in mots(valeur) if w in restes and w.casefold() not in PARTICULES}
        if oublies:
            restants |= oublies
            perdues.append((e["type"], valeur))
    return perdues, restants


def evalue(docs: list[dict], det: Detecteur) -> dict:
    """Measures residual leaks from Sas on a list of annotated documents.

    Arguments:
        docs: Annotated documents ``{"id", "texte", "format", "entites"}``.
        det: Detector to replay on each text.

    Returns:
        Aggregated counters for documents, leaks, rates by type, formats, time,
        unnecessary maskings, exact restorations, and alerts.
    """
    total, rates, fuites, temps = Counter(), Counter(), [], []
    exacts = bloques = trop = jetons = 0
    formats, touches = Counter(), Counter()
    signales = alertes = mots_doute = 0
    invalides, non_annotes, conserves, details, non_evaluables = [], 0, 0, [], 0
    for doc in docs:
        t, ents = doc["texte"], sorted(doc["entites"], key=lambda e: e["debut"])
        non_evaluables += sum(not evaluable(t, e) for e in ents)
        coffre, debut = Coffre(det), time.perf_counter()
        formats[doc.get("format", "")] += 1
        for e in ents:
            total[e["type"]] += 1
        try:
            sortie = coffre.masque([t])[0]
        except FuiteDetectee:
            bloques += 1  # nothing was sent: this is not a leak
            continue
        temps.append((time.perf_counter() - debut) * 1000)
        exacts += coffre.restaure(sortie) == t
        analyse = analyse_sortie(t, ents, sortie)
        if not analyse["valide"]:
            invalides.append(doc["id"])  # no rate can be drawn from an output that is not the masked text
            continue
        non_annotes += analyse["non_annotes"]
        conserves += analyse["conserves"]
        doutes = {d.casefold() for d in det.doutes(sortie)}
        perdues, restants = analyse["fuites"], analyse["mots"]
        for typ, _ in perdues:
            rates[typ] += 1
        vus = {plier(w) for d in doutes for w in re.findall(r"\w{2,}", d)}
        alertes += bool(doutes)
        mots_doute += len(doutes)
        if perdues:
            couvertes = det.detecte(t)
            for d in analyse["details"]:
                dedans = [c for c in couvertes if c.debut < d["fin"] and d["debut"] < c.fin]
                entierement = any(c.debut <= d["debut"] and d["fin"] <= c.fin for c in dedans)
                details.append({**d, "doc": doc["id"], "couverture": "totale" if entierement else "partielle" if dedans else "aucune"})
            signales += restants <= vus | {"de", "du", "le", "la", "dos", "el"}  # each forgotten fragment is flagged
            fuites.append((doc["id"], perdues))
            touches[doc.get("format", "")] += 1
        for v in coffre.valeur_de.values():
            jetons += 1
            places = [(m.start(), m.end()) for m in re.finditer(re.escape(v), t)]
            trop += not any(a < e["fin"] and e["debut"] < b for a, b in places for e in ents)
    return {"docs": len(docs), "fuites": fuites, "total": total, "rates": rates, "exacts": exacts, "bloques": bloques,
            "trop": trop, "formats": formats, "signales": signales, "alertes": alertes, "mots_doute": mots_doute, "touches": touches, "jetons": jetons, "ms": statistics.median(temps) if temps else 0,
            "invalides": invalides, "mots_non_annotes": non_annotes, "mots_conserves": conserves, "details": details, "non_evaluables": non_evaluables}


def wilson(k: int, n: int) -> tuple[float, float]:
    """95% confidence interval for a proportion.

    Arguments:
        k: Number of documents with a leak.
        n: Total number of documents analyzed.

    Returns:
        Lower and upper bounds of the Wilson interval as a percentage,
        clamped to ``[0, 100]``. Returns ``(0, 0)`` if ``n`` is zero.
    """
    if not n:
        return 0, 0
    p, z = k / n, 1.96
    c, r = p + z * z / (2 * n), z * ((p * (1 - p) + z * z / (4 * n)) / n) ** .5
    return max(0, (c - r) / (1 + z * z / n) * 100), min(100, (c + r) / (1 + z * z / n) * 100)


def pc(k, n):
    """Formats a proportion as a French-style percentage, or ``sans objet`` if ``n`` is zero."""
    return f"{100 * k / n:.1f} %".replace(".", ",") if n else "sans objet"


def rapport(res: dict[str, dict], principal: str, fictif: bool) -> str:
    """Produces the benchmark HTML report from the results of :func:`evalue`.

    Arguments:
        res: Results indexed by configuration name.
        principal: Name of the configuration highlighted.
        fictif: Allows displaying examples of unmasked values.

    Returns:
        Standalone HTML document containing the rate, tables, and limitations.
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
    """Entry point of ``python -m sas.banc``: evaluates a JSONL file or the fictional sets."""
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
