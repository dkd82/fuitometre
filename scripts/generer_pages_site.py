#!/usr/bin/env python3
"""Regenerates the report pages shown on the showcase site.

The site serves a strict Content-Security-Policy (``style-src 'self'``), which
blocks the ``<style>`` element that the standalone reports embed. This script
therefore moves the report styles to external CSS files:

* ``site/assets/rapport-demo-fictif.html`` and ``rapport-demo.css``: the
  fictitious sample report, also copied unchanged to ``exemples/fuitometre/``.
* ``site/assets/benchmark-sas.html`` and ``benchmark-sas.css``: the public
  benchmark of the Sas on the fictitious control sets, plus
  ``site/assets/benchmark-sas.json`` with its figures.

Run it after changing the report templates or the detector, then commit the
result::

    python scripts/generer_pages_site.py
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from fuitometre import __version__
from fuitometre.demo import executer_demo
from sas import banc
from sas.detection import Detecteur, modele_disponible
from sas.jeu import genere

ASSETS = RACINE / "site" / "assets"
JEUX = (("mise_au_point", "réglage : mise au point"), ("controle", "réglage : ancien contrôle"),
        ("difficile", "réglage : formats difficiles"))
NB_DOCUMENTS = 400


def extraire_style(html: str, css: str) -> tuple[str, str]:
    """Move the first ``<style>`` element to an external file.

    Arguments:
        html: Standalone HTML document.
        css: File name of the stylesheet, served from ``/assets/``.

    Returns:
        The HTML linking to the stylesheet, and the stylesheet content.
    """
    m = re.search(r"<style>(.*?)</style>", html, re.DOTALL)
    if not m:
        raise SystemExit("Aucun élément <style> à extraire.")
    lien = f'<link rel="stylesheet" href="/assets/{css}">'
    return html[:m.start()] + lien + html[m.end():], m.group(1).strip() + "\n"


def page_demo() -> None:
    """Regenerate the fictitious sample report, for the site and for ``exemples/``."""
    with tempfile.TemporaryDirectory(prefix="fuitometre-site-") as dossier:
        resultat = executer_demo(Path(dossier) / "demo")
        html = Path(resultat["html"]).read_text(encoding="utf-8")
        donnees = Path(resultat["json"]).read_text(encoding="utf-8")
    exemples = RACINE / "exemples" / "fuitometre"
    (exemples / "rapport-demo-fictif.html").write_text(html, encoding="utf-8")
    (exemples / "rapport-demo-fictif.json").write_text(donnees, encoding="utf-8")
    page, css = extraire_style(html, "rapport-demo.css")
    (ASSETS / "rapport-demo-fictif.html").write_text(page, encoding="utf-8")
    (ASSETS / "rapport-demo.css").write_text(css, encoding="utf-8")


def page_benchmark() -> None:
    """Run the benchmark on the fictitious control sets and write its report and figures."""
    detecteur = Detecteur("rh")
    controle = genere("controle_2", NB_DOCUMENTS)
    principal = "nouveau jeu de contrôle"
    res = {principal: banc.evalue(controle, detecteur)}
    if detecteur.nlp:
        res["nouveau jeu de contrôle, règles seules"] = banc.evalue(controle, Detecteur("rh", modele=False))
    for jeu, nom in JEUX:
        res[nom] = banc.evalue(genere(jeu, NB_DOCUMENTS), detecteur)
    page, css = extraire_style(banc.rapport(res, principal, True), "benchmark-sas.css")
    (ASSETS / "benchmark-sas.html").write_text(page, encoding="utf-8")
    (ASSETS / "benchmark-sas.css").write_text(css, encoding="utf-8")

    def chiffres(r: dict) -> dict:
        k, n = len(r["fuites"]), r["docs"]
        bas, haut = banc.wilson(k, n)
        return {"documents": n, "avec_fuite": k, "taux_pourcent": round(100 * k / n, 1),
                "ic95_pourcent": [round(bas, 1), round(haut, 1)], "fuites_signalees": r["signales"],
                "donnees": sum(r["total"].values()), "donnees_non_masquees": sum(r["rates"].values())}

    sortie = {
        "date": date.today().isoformat(), "version": __version__, "documents_par_jeu": NB_DOCUMENTS,
        "modele_de_langue": modele_disponible(),
        "jeux": {nom: chiffres(r) for nom, r in res.items()},
    }
    (ASSETS / "benchmark-sas.json").write_text(json.dumps(sortie, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    """Regenerate every report page of the site."""
    page_demo()
    page_benchmark()
    shutil.rmtree(RACINE / "demo-fuitometre", ignore_errors=True)
    print("Pages du site régénérées dans", ASSETS)


if __name__ == "__main__":
    main()
