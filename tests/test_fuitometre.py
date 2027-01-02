"""End-to-end tests of Fuitomètre on strictly fictitious documents."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from email.message import EmailMessage
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fuitometre import cli
from fuitometre.espace import (
    EspaceOccupe,
    EspaceVide,
    ExportIncomplet,
    PurgeNonConfirmee,
    charger_document,
    enregistrer_annotation,
    exporter_jsonl,
    importer_dossier,
    lire_manifeste,
    purger_espace,
    resume_annotations,
)
from fuitometre.extraction import extraire_document
from fuitometre.rapport import construire_statistiques, generer_rapport, rendre_rapport_html
from fuitometre.web import creer_app
from sas import banc

RACINE = Path(__file__).resolve().parents[1]
EXEMPLES = RACINE / "exemples" / "fuitometre" / "documents_fictifs"


def _copie_exemples(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    shutil.copytree(EXEMPLES, source)
    return source


def _span(texte: str, extrait: str) -> tuple[int, int]:
    debut = texte.index(extrait)
    return debut, debut + len(extrait)


def _source_mini(tmp_path: Path) -> Path:
    source = tmp_path / "source_mini"
    source.mkdir()
    (source / "a.txt").write_text(
        "Dossier REF-7741 de Marie Dupont. Courriel : marie.dupont@example.test.\n",
        encoding="utf-8",
    )
    msg = EmailMessage()
    msg["From"] = "Service fictif <service@example.test>"
    msg["To"] = "rh@example.test"
    msg["Subject"] = "Point fictif"
    msg["Date"] = "Tue, 15 Dec 2026 10:00:00 +0100"
    msg.set_content("Bonjour, appelez le 06 12 34 56 78.\n")
    (source / "b.eml").write_bytes(msg.as_bytes())
    return source


def test_import_formats_signale_pdf_scanne_et_erreurs(tmp_path, capsys):
    source = _copie_exemples(tmp_path)
    (source / "vide.txt").write_text("   \n\n", encoding="utf-8")
    (source / "note.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (source / "casse.docx").write_bytes(b"ceci n'est pas un zip")
    espace = tmp_path / "espace"

    code = cli.main(["importer", "--source", str(source), "--espace", str(espace)])
    sortie = capsys.readouterr().out
    assert code == 0
    assert "5 document(s) importé(s)" in sortie
    assert "PDF probablement scannés, NON importés" in sortie
    assert "scan_sans_texte.pdf" in sortie
    assert "vide.txt" in sortie and "casse.docx" in sortie and "note.csv" in sortie

    manifeste = lire_manifeste(espace)
    par_source = {d["source"]: d for d in manifeste["documents"]}
    assert set(par_source) == {
        "archives/avenant.txt",
        "courrier.pdf",
        "entretien.docx",
        "message.eml",
        "note_rh.txt",
    }
    assert {d["format"] for d in manifeste["documents"]} == {"TXT", "DOCX", "PDF", "EML"}
    assert [s["source"] for s in manifeste["scannes"]] == ["scan_sans_texte.pdf"]
    assert "scanné" in manifeste["scannes"][0]["raison"].lower()
    assert [v["source"] for v in manifeste["vides"]] == ["vide.txt"]
    assert [e["source"] for e in manifeste["erreurs"]] == ["casse.docx"]
    assert [i["source"] for i in manifeste["ignores"]] == ["note.csv"]

    docs = {d["source"]: charger_document(espace, d["id"]) for d in manifeste["documents"]}
    assert "Camille Durand" in docs["note_rh.txt"]["texte"]
    assert "Projet Mistigri" in docs["note_rh.txt"]["texte"]
    assert "Nom | Prénom | Courriel" in docs["entretien.docx"]["texte"]
    assert "Durand | Camille" in docs["entretien.docx"]["texte"]
    assert "camille.durand@exemple.test" in docs["courrier.pdf"]["texte"]
    assert docs["courrier.pdf"]["pages"] == 1
    assert "Objet : Dossier fictif de Camille Durand" in docs["message.eml"]["texte"]
    assert "Le dossier fictif de Camille Durand est prêt" in docs["message.eml"]["texte"]
    assert "<html>" not in docs["message.eml"]["texte"]

    for doc in docs.values():
        assert doc["relu"] is False
        assert doc["entites"] == doc["propositions"]

    resume = resume_annotations(espace)
    assert resume["total"] == 5 and resume["relus"] == 0
    assert resume["scannes"][0]["source"] == "scan_sans_texte.pdf"
    assert set(resume["formats"]) == {"DOCX", "EML", "PDF", "TXT"}

    with pytest.raises(EspaceOccupe):
        importer_dossier(source, espace)
    manifeste2 = importer_dossier(source, espace, remplacer=True)
    assert len(manifeste2["documents"]) == 5


def test_eml_html_et_pdf_sans_texte(tmp_path):
    msg = EmailMessage()
    msg["From"] = "Alice Fictive <alice@example.test>"
    msg["To"] = "bob@example.test"
    msg["Subject"] = "HTML fictif"
    msg.set_content("<html><body><p>Bonjour <b>Alice</b>,</p><p>Texte lisible.</p></body></html>", subtype="html")
    chemin = tmp_path / "html.eml"
    chemin.write_bytes(msg.as_bytes())
    resultat = extraire_document(chemin)
    assert resultat.format == "EML" and resultat.scanne is False
    assert "Bonjour Alice" in resultat.texte and "Texte lisible." in resultat.texte
    assert "<p>" not in resultat.texte

    scan = extraire_document(EXEMPLES / "scan_sans_texte.pdf")
    assert scan.format == "PDF" and scan.scanne is True and scan.texte == ""
    assert scan.pages == 1


def _client(espace, **options):
    """Test client that behaves like the browser: loopback host, same port, token in the header."""
    app = creer_app(espace, **options)
    return TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Fuitometre-Jeton": app.state.jeton})


def test_page_locale_annotation_ajout_retrait_et_relu(tmp_path):
    espace = tmp_path / "espace"
    importer_dossier(EXEMPLES, espace)
    client = _client(espace)

    page = client.get("/")
    assert page.status_code == 200
    assert "texte-brut" in page.text and "zone-texte" in page.text
    assert "lu-brut" in page.text and "confirme" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert "connect-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"

    js = client.get("/static/annotateur.js").text
    assert "fetch(" in js and "relu: true" in js
    assert "afficherEtape(doc.relu ? 2 : 1)" in js
    for nom in ("annotateur.html", "annotateur.css", "annotateur.js"):
        contenu = (Path(__file__).parent.parent / "fuitometre" / "static" / nom).read_text(encoding="utf-8")
        assert not re.search(r"https?://", contenu), f"URL distante dans {nom}"

    etat = client.get("/api/etat").json()
    assert etat["total"] == 5 and etat["relus"] == 0 and etat["restants"] == 5
    assert etat["scannes"][0]["source"] == "scan_sans_texte.pdf"

    liste = client.get("/api/documents").json()["documents"]
    assert len(liste) == 5 and all(d["relu"] is False for d in liste)

    doc = client.get("/api/documents/doc-0003").json()
    assert doc["format"] == "DOCX" and doc["relu"] is False
    assert doc["texte"].startswith("COMPTE RENDU D'ENTRETIEN FICTIF")
    assert doc["propositions"]

    # Retrait d'une proposition et ajout d'un passage libre, avec confirmation de relecture.
    entites = [dict(e) for e in doc["propositions"][1:]]
    debut, fin = _span(doc["texte"], "COMPTE RENDU")
    assert not any(debut < e["fin"] and e["debut"] < fin for e in entites)
    entites.append({"type": "AUTRE", "debut": debut, "fin": fin})
    reponse = client.put(
        f"/api/documents/{doc['id']}",
        json={"entites": entites, "relu": True},
    )
    assert reponse.status_code == 200
    enregistre = reponse.json()
    assert enregistre["relu"] is True
    assert {"type": "AUTRE", "debut": debut, "fin": fin} in enregistre["entites"]
    assert all(e != doc["propositions"][0] for e in enregistre["entites"])
    assert enregistre["entites"] == sorted(enregistre["entites"], key=lambda e: (e["debut"], e["fin"], e["type"]))

    # Contrôles de validité côté serveur.
    chevauchement = [
        {"type": "PERSONNE", "debut": 0, "fin": 10},
        {"type": "EMAIL", "debut": 5, "fin": 15},
    ]
    assert client.put("/api/documents/doc-0003", json={"entites": chevauchement, "relu": True}).status_code == 400
    assert client.put("/api/documents/doc-0003", json={"entites": [{"type": "PERSONNE", "debut": 0, "fin": 99999}], "relu": True}).status_code == 400
    assert client.put("/api/documents/doc-0003", json={"entites": [{"type": "VALEUR_SECRETE", "debut": 0, "fin": 5}], "relu": True}).status_code == 400
    assert client.put("/api/documents/doc-0003", json={"entites": [], "relu": "oui"}).status_code == 400
    assert client.get("/api/documents/doc-9999").status_code == 404
    assert client.put("/api/documents/doc-9999", json={"entites": [], "relu": True}).status_code == 404

    # Un document relu, quatre restants : l'export strict et le rapport strict refusent.
    etat = client.get("/api/etat").json()
    assert etat["relus"] == 1 and etat["restants"] == 4
    with pytest.raises(ExportIncomplet):
        exporter_jsonl(espace)
    with pytest.raises(ExportIncomplet):
        construire_statistiques(espace)
    partiel = exporter_jsonl(espace, partiel=True)
    assert partiel["documents"] == 1 and partiel["partiel"] is True
    lignes = [json.loads(l) for l in Path(partiel["sortie"]).read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lignes) == 1 and lignes[0]["id"] == "doc-0003"
    assert set(lignes[0]) == {"id", "texte", "format", "entites"}
    stats_partiel = construire_statistiques(espace, partiel=True)
    assert stats_partiel["partiel"] is True and stats_partiel["documents"]["non_relus"] == 4

    # Relecture de tous les documents, puis export complet.
    for meta in lire_manifeste(espace)["documents"]:
        doc_id = meta["id"]
        if doc_id == "doc-0003":
            continue
        d = charger_document(espace, doc_id)
        enregistrer_annotation(espace, doc_id, d["propositions"], True)
    export = exporter_jsonl(espace)
    assert export["documents"] == 5 and export["partiel"] is False
    lignes = [json.loads(l) for l in Path(export["sortie"]).read_text(encoding="utf-8").splitlines() if l.strip()]
    assert [l["id"] for l in lignes] == ["doc-0001", "doc-0002", "doc-0003", "doc-0004", "doc-0005"]
    assert all(set(l) == {"id", "texte", "format", "entites"} for l in lignes)
    assert {l["format"] for l in lignes} == {"TXT", "DOCX", "PDF", "EML"}

    # Le rapport sur les exemples reste agrégé et signale le PDF scanné exclu.
    rapport = generer_rapport(espace)
    stats = rapport["statistiques"]
    assert stats["documents"]["scannes_exclus"] == 1
    assert stats["documents"]["annotes"] == 5
    assert set(stats["documents"]["formats"]) == {"DOCX", "EML", "PDF", "TXT"}
    assert stats["taux_fuite"]["documents"] == 5
    assert 0.0 <= stats["taux_fuite"]["ic95_pourcent"][0] <= stats["taux_fuite"]["ic95_pourcent"][1] <= 100.0
    html_rapport = Path(rapport["html"]).read_text(encoding="utf-8")
    json_rapport = Path(rapport["json"]).read_text(encoding="utf-8")
    for interdit in ("Camille", "Durand", "Noah", "Petit", "exemple.test", "note_rh.txt", "doc-0001"):
        assert interdit not in html_rapport
        assert interdit not in json_rapport


def test_rapport_sans_valeur_reelle_et_banc_accepte_jsonl(tmp_path, capsys):
    source = _source_mini(tmp_path)
    espace = tmp_path / "espace"
    code = cli.main(["importer", "--source", str(source), "--espace", str(espace)])
    assert code == 0
    capsys.readouterr()

    docs = {d["source"]: d for d in lire_manifeste(espace)["documents"]}
    a = charger_document(espace, docs["a.txt"]["id"])
    entites_a = [
        {"type": "MATRICULE", "debut": _span(a["texte"], "REF-7741")[0], "fin": _span(a["texte"], "REF-7741")[1]},
        {"type": "PERSONNE", "debut": _span(a["texte"], "Marie Dupont")[0], "fin": _span(a["texte"], "Marie Dupont")[1]},
        {"type": "EMAIL", "debut": _span(a["texte"], "marie.dupont@example.test")[0], "fin": _span(a["texte"], "marie.dupont@example.test")[1]},
    ]
    enregistrer_annotation(espace, docs["a.txt"]["id"], entites_a, True)
    b = charger_document(espace, docs["b.eml"]["id"])
    entites_b = [{"type": "TELEPHONE", "debut": _span(b["texte"], "06 12 34 56 78")[0], "fin": _span(b["texte"], "06 12 34 56 78")[1]}]
    enregistrer_annotation(espace, docs["b.eml"]["id"], entites_b, True)

    # Export CLI et rapport CLI.
    assert cli.main(["exporter", "--espace", str(espace)]) == 0
    sortie_export = capsys.readouterr().out
    jsonl = espace / "donnees" / "export" / "annotes.jsonl"
    assert str(jsonl) in sortie_export and "2" in sortie_export
    assert cli.main(["rapport", "--espace", str(espace)]) == 0
    sortie_rapport = capsys.readouterr().out
    assert "Aucune valeur réelle" in sortie_rapport

    html_path = espace / "rapports" / "rapport-fuitometre.html"
    json_path = espace / "rapports" / "rapport-fuitometre.json"
    html = html_path.read_text(encoding="utf-8")
    agregats = json.loads(json_path.read_text(encoding="utf-8"))
    assert "intervalle de confiance" in html.lower()
    assert "Résultats par type de donnée" in html
    assert "Résultats par format de fichier" in html
    assert "Limites" in html
    assert "Wilson" in html and "95 %" in html

    k, n = agregats["taux_fuite"]["documents_avec_fuite"], agregats["taux_fuite"]["documents"]
    assert (k, n) == (1, 2)
    attendu = banc.wilson(k, n)
    assert agregats["taux_fuite"]["taux_pourcent"] == 50.0
    assert agregats["taux_fuite"]["ic95_pourcent"] == [round(attendu[0], 2), round(attendu[1], 2)]
    assert {t["type"] for t in agregats["par_type"]} == {"MATRICULE", "PERSONNE", "EMAIL", "TELEPHONE"}
    par_type = {t["type"]: t for t in agregats["par_type"]}
    assert par_type["MATRICULE"]["non_masquees"] == 1 and par_type["MATRICULE"]["taux_fuite_pourcent"] == 100.0
    assert par_type["EMAIL"]["non_masquees"] == 0 and par_type["TELEPHONE"]["non_masquees"] == 0
    par_format = {f["format"]: f for f in agregats["par_format"]}
    assert par_format["TXT"]["avec_fuite"] == 1 and par_format["EML"]["avec_fuite"] == 0
    assert par_format["EML"]["ic95_pourcent"][0] == 0.0

    # Aucune valeur réelle, aucun nom de fichier, aucun identifiant de document dans le rapport.
    interdits = [
        "REF-7741", "Marie", "Dupont", "marie.dupont@example.test", "06 12 34 56 78",
        "service@example.test", "rh@example.test", "a.txt", "b.eml", "doc-0001", "doc-0002",
    ]
    for interdit in interdits:
        assert interdit not in html, interdit
        assert interdit not in json_path.read_text(encoding="utf-8"), interdit

    lignes = [json.loads(l) for l in jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lignes) == 2 and all(set(l) == {"id", "texte", "format", "entites"} for l in lignes)

    # Le JSONL produit est accepté tel quel par le banc existant, dont le rapport réel reste sans valeurs.
    html_banc = tmp_path / "banc.html"
    resultat = subprocess.run(
        [sys.executable, "-m", "sas.banc", "--docs", str(jsonl), "--sortie", str(html_banc)],
        cwd=RACINE,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert resultat.returncode == 0, resultat.stderr
    rapport_banc = html_banc.read_text(encoding="utf-8")
    assert "Limites" in rapport_banc
    assert "Par format de document" in rapport_banc
    assert "Intervalle de confiance" in rapport_banc
    for interdit in ("REF-7741", "Marie", "Dupont", "marie.dupont@example.test", "06 12 34 56 78", "doc-0001"):
        assert interdit not in rapport_banc


def test_purge_supprime_documents_annotations_et_exports(tmp_path, capsys):
    source = _source_mini(tmp_path)
    espace = tmp_path / "espace"
    cli.main(["importer", "--source", str(source), "--espace", str(espace)])
    capsys.readouterr()
    for meta in lire_manifeste(espace)["documents"]:
        d = charger_document(espace, meta["id"])
        enregistrer_annotation(espace, meta["id"], d["propositions"], True)
    exporter_jsonl(espace)
    generer_rapport(espace)
    assert (espace / "donnees" / "documents").is_dir()
    assert (espace / "donnees" / "annotations").is_dir()
    assert (espace / "donnees" / "export" / "annotes.jsonl").is_file()
    assert (espace / "rapports" / "rapport-fuitometre.html").is_file()

    with pytest.raises(PurgeNonConfirmee):
        purger_espace(espace, confirme=False)
    assert (espace / "donnees").exists()

    # Sans --oui et sans terminal interactif : refus, aucune suppression.
    assert cli.main(["purger", "--espace", str(espace)]) == 2
    assert (espace / "donnees" / "documents").exists()
    capsys.readouterr()

    assert cli.main(["purger", "--espace", str(espace), "--oui"]) == 0
    sortie = capsys.readouterr().out
    assert "Purge terminée" in sortie and "Rapports agrégés conservés" in sortie
    assert not (espace / "donnees").exists()
    assert not (espace / "donnees" / "documents").exists()
    assert not (espace / "donnees" / "annotations").exists()
    assert not (espace / "donnees" / "export" / "annotes.jsonl").exists()
    assert (espace / "rapports" / "rapport-fuitometre.html").is_file()
    assert (espace / "rapports" / "rapport-fuitometre.json").is_file()
    with pytest.raises(EspaceVide):
        resume_annotations(espace)

    # --tout supprime aussi les rapports et le dossier devenu vide.
    assert cli.main(["purger", "--espace", str(espace), "--oui", "--tout"]) == 0
    assert not (espace / "rapports").exists()
    assert not espace.exists()


def test_aide_cli_et_absence_de_dependance_reseau():
    resultat = subprocess.run(
        [sys.executable, "-m", "fuitometre", "--help"],
        cwd=RACINE,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert resultat.returncode == 0, resultat.stderr
    for commande in ("importer", "annoter", "exporter", "rapport", "purger", "demo"):
        assert commande in resultat.stdout
    aide = " ".join(resultat.stdout.split())
    assert "Aucun appel réseau" in aide
    assert "Fuitomètre" in aide

    for fichier in (RACINE / "fuitometre").glob("*.py"):
        source = fichier.read_text(encoding="utf-8")
        for interdit in ("import httpx", "import requests", "urllib.request", "socket.create_connection"):
            assert interdit not in source, (fichier.name, interdit)


def test_alias_sas_mesure_reste_compatible():
    from sas.mesure.espace import charger_document as ancien_charger
    from sas.mesure.rapport import generer_rapport as ancien_rapport

    import sas.mesure
    from fuitometre.espace import charger_document
    from fuitometre.rapport import generer_rapport

    assert sas.mesure.importer_dossier is importer_dossier
    assert ancien_charger is charger_document
    assert ancien_rapport is generer_rapport


def test_demo_fictive_en_une_commande(tmp_path, capsys):
    espace = tmp_path / "demo"
    code = cli.main(["demo", "--espace", str(espace)])
    sortie = capsys.readouterr().out
    assert code == 0
    assert "Démo fictive Fuitomètre terminée" in sortie
    assert "PDF scanné signalé et exclu : 1" in sortie

    html_path = espace / "rapports" / "rapport-fuitometre.html"
    json_path = espace / "rapports" / "rapport-fuitometre.json"
    jsonl_path = espace / "donnees" / "export" / "annotes.jsonl"
    assert html_path.is_file() and json_path.is_file() and jsonl_path.is_file()

    stats = json.loads(json_path.read_text(encoding="utf-8"))
    assert stats["produit"] == "Fuitomètre"
    assert stats["taux_fuite"]["documents"] == 5
    assert stats["taux_fuite"]["documents_avec_fuite"] >= 1
    assert stats["documents"]["scannes_exclus"] == 1

    html = html_path.read_text(encoding="utf-8")
    assert "FUITOMÈTRE" in html and "Rapport du Fuitomètre" in html
    assert "La fuite ne se suppose pas, elle se mesure." in html
    assert "Exemple fictif." in html
    assert stats["fictif"] is True
    for interdit in ("Camille", "Durand", "Noah", "Petit", "REF-7741", "exemple.test", "doc-0001"):
        assert interdit not in html
        assert interdit not in json_path.read_text(encoding="utf-8")


def test_site_vitrine_statique_sans_ressource_distante():
    from html.parser import HTMLParser

    from pypdf import PdfReader

    site = RACINE / "site"
    html = (site / "index.html").read_text(encoding="utf-8")
    assert "fuitometre.optidata-services.com" in html
    assert "La fuite ne se suppose pas" in html
    assert "Exemple fictif" in html
    assert "powered by ai" not in html.lower()
    assert "ai-powered" not in html.lower()
    assert "intelligence artificielle" not in html.lower()

    class Analyse(HTMLParser):
        def __init__(self):
            super().__init__()
            self.refs = []
            self.ids = set()
            self.inline = []

        def handle_starttag(self, tag, attrs):
            attributs = dict(attrs)
            if "id" in attributs:
                self.ids.add(attributs["id"])
            if tag in ("a", "link") and "href" in attributs:
                self.refs.append(attributs["href"])
            if tag in ("script", "img") and "src" in attributs:
                self.refs.append(attributs["src"])
            if "style" in attributs:
                self.inline.append(tag)
            # Les blocs de données JSON-LD ne sont pas exécutés : ils restent compatibles avec la CSP.
            if tag == "script" and "src" not in attributs and attributs.get("type") != "application/ld+json":
                self.inline.append("script")

    analyse = Analyse()
    analyse.feed(html)
    assert not analyse.inline, "Le site ne doit contenir ni style ni script en ligne."
    for reference in analyse.refs:
        if reference.startswith(("http://", "https://", "mailto:", "#")):
            continue
        cible = reference.split("#")[0].lstrip("/")
        if cible == "" or cible.endswith("/"):
            cible += "index.html"
        assert (site / cible).is_file(), reference
    for ancre in re.findall(r'href="#([^"]+)"', html):
        assert ancre in analyse.ids, ancre
    for numero in (1, 2, 3):
        assert f'id="onglet-{numero}"' in html and f'id="panneau-{numero}"' in html
    assert "http://" not in html.replace("http://127.0.0.1:8765/", "").replace("http://www.w3.org", "")
    assert "https://" not in (site / "assets" / "styles.css").read_text(encoding="utf-8")
    assert "https://" not in (site / "assets" / "app.js").read_text(encoding="utf-8")

    for chemin in (
        site / "assets" / "og-image.png",
        site / "assets" / "guide-annotateur.pdf",
        site / "assets" / "rapport-demo-fictif.html",
        site / "assets" / "favicon.svg",
        site / "assets" / "logo-fuitometre.svg",
        site / "Dockerfile",
        site / "nginx.conf",
        RACINE / "deploy" / "nginx-fuitometre.conf",
    ):
        assert chemin.is_file(), chemin

    image = (site / "assets" / "og-image.png").read_bytes()
    assert image[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(image[16:20], "big") == 1200
    assert int.from_bytes(image[20:24], "big") == 630
    assert len(PdfReader(str(site / "assets" / "guide-annotateur.pdf")).pages) == 1

    rapport = (site / "assets" / "rapport-demo-fictif.html").read_text(encoding="utf-8")
    assert "Exemple fictif." in rapport
    compose = (RACINE / "compose.yaml").read_text(encoding="utf-8")
    assert "127.0.0.1:8210:80" in compose
    deploiement = (RACINE / "DEPLOIEMENT.md").read_text(encoding="utf-8")
    assert "fuitometre.optidata-services.com" in deploiement
    assert "91.134.136.207" in deploiement


def _espace_demo(tmp_path):
    from fuitometre.demo import executer_demo

    espace = tmp_path / "demo"
    executer_demo(espace)
    return espace


def test_rapport_contient_empreinte_stable_et_recommandations(tmp_path):
    espace = _espace_demo(tmp_path)
    premier = construire_statistiques(espace)
    second = construire_statistiques(espace)
    empreinte = premier["tracabilite"]["empreinte_jeu_mesure"]
    assert re.fullmatch(r"[0-9a-f]{64}", empreinte)
    assert empreinte == second["tracabilite"]["empreinte_jeu_mesure"]
    assert premier["recommandations"]
    assert any("matricule" in r["sujet"] for r in premier["recommandations"])
    # L'empreinte ne contient aucun texte du corpus.
    assert "Dupont" not in json.dumps(premier, ensure_ascii=False)


def test_rapport_pdf_et_annexe_dpia(tmp_path, capsys):
    pytest.importorskip("reportlab")
    from pypdf import PdfReader

    espace = _espace_demo(tmp_path)
    capsys.readouterr()
    assert cli.main(["rapport", "--espace", str(espace), "--pdf", "--dpia"]) == 0
    sortie = capsys.readouterr().out
    pdf = espace / "rapports" / "rapport-fuitometre.pdf"
    dpia = espace / "rapports" / "rapport-fuitometre-annexe-dpia.md"
    assert str(pdf) in sortie and str(dpia) in sortie
    lecteur = PdfReader(str(pdf))
    texte_pdf = " ".join(p.extract_text() for p in lecteur.pages)
    assert "Rapport du Fuitomètre" in texte_pdf and "Validé par le DPO" in texte_pdf
    markdown = dpia.read_text(encoding="utf-8")
    assert "[À COMPLÉTER" in markdown and "art. 35 du RGPD" in markdown
    stats = json.loads((espace / "rapports" / "rapport-fuitometre.json").read_text(encoding="utf-8"))
    assert stats["tracabilite"]["empreinte_jeu_mesure"] in texte_pdf.replace("\n", "")
    for texte in (texte_pdf, markdown):
        assert "REF-7741" not in texte and "marie" not in texte.lower()


def test_rapport_pdf_sans_reportlab_est_refuse_proprement(tmp_path, monkeypatch, capsys):
    from fuitometre import rapport_pdf

    def absent():
        raise rapport_pdf.PdfIndisponible("reportlab absent")

    monkeypatch.setattr(rapport_pdf, "verifier_disponible", absent)
    espace = _espace_demo(tmp_path)
    capsys.readouterr()
    assert cli.main(["rapport", "--espace", str(espace), "--pdf"]) == 2
    assert "reportlab absent" in capsys.readouterr().err


def test_comparaison_de_deux_rapports(tmp_path, capsys):
    from fuitometre.comparaison import RapportInvalide, comparer, comparer_fichiers

    espace = _espace_demo(tmp_path)
    avant = construire_statistiques(espace)
    assert comparer(avant, avant)["meme_echantillon"] is True
    apres = json.loads(json.dumps(avant))
    apres["taux_fuite"]["taux_pourcent"] = 0.0
    apres["taux_fuite"]["ic95_pourcent"] = [0.0, 0.5]
    apres["tracabilite"]["empreinte_jeu_mesure"] = "0" * 64
    resultat = comparer(avant, apres)
    assert resultat["sens"] == "baisse" and resultat["intervalles_disjoints"] is True
    assert resultat["avertissements"]

    chemin_a, chemin_b = tmp_path / "a.json", tmp_path / "b.json"
    chemin_a.write_text(json.dumps(avant), encoding="utf-8")
    chemin_b.write_text(json.dumps(apres), encoding="utf-8")
    assert comparer_fichiers(chemin_a, chemin_b)["variation_points"] < 0
    assert cli.main(["comparer", "--avant", str(chemin_a), "--apres", str(chemin_b)]) == 0
    assert "Baisse" in capsys.readouterr().out
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RapportInvalide):
        comparer_fichiers(tmp_path / "x.json", chemin_a)
    assert cli.main(["comparer", "--avant", str(tmp_path / "x.json"), "--apres", str(chemin_a)]) == 2


def test_ocr_optionnel_importe_un_pdf_scanne(tmp_path, monkeypatch, capsys):
    from fuitometre import ocr
    from fuitometre.rapport import textes_limites

    source = tmp_path / "source"
    source.mkdir()
    shutil.copy(EXEMPLES / "scan_sans_texte.pdf", source / "scan.pdf")
    espace = tmp_path / "espace"

    # Sans --ocr : le PDF est signalé et non importé.
    assert cli.main(["importer", "--source", str(source), "--espace", str(espace)]) == 1
    assert "--ocr" in capsys.readouterr().out

    monkeypatch.setattr(cli, "verifier_ocr", lambda: None)
    monkeypatch.setattr(ocr, "ocr_pdf", lambda chemin, langue="fra": ("Contact : Jean Martin, 06 12 34 56 78.", 1))
    assert cli.main(["importer", "--source", str(source), "--espace", str(espace), "--remplacer", "--ocr"]) == 0
    assert "lus par OCR : 1" in capsys.readouterr().out
    manifeste = lire_manifeste(espace)
    assert manifeste["documents"][0]["ocr"] is True and not manifeste["scannes"]

    doc_id = manifeste["documents"][0]["id"]
    enregistrer_annotation(espace, doc_id, [], True)
    stats = construire_statistiques(espace)
    assert stats["documents"]["lus_par_ocr"] == 1
    assert any("OCR" in limite for limite in textes_limites(stats))


def test_ocr_indisponible_est_refuse_proprement(tmp_path, monkeypatch, capsys):
    from fuitometre import ocr

    def absent():
        raise ocr.OcrIndisponible("tesseract absent")

    monkeypatch.setattr(cli, "verifier_ocr", absent)
    source = _source_mini(tmp_path)
    assert cli.main(["importer", "--source", str(source), "--espace", str(tmp_path / "e"), "--ocr"]) == 2
    assert "tesseract absent" in capsys.readouterr().err


def test_avertissement_sans_modele_de_langue(tmp_path, monkeypatch, capsys):
    from fuitometre.rapport import textes_limites

    monkeypatch.setattr(cli, "modele_disponible", lambda: False)
    source = _source_mini(tmp_path)
    assert cli.main(["importer", "--source", str(source), "--espace", str(tmp_path / "e")]) == 0
    assert "règles seules" in capsys.readouterr().err
    stats = construire_statistiques(_espace_demo(tmp_path))
    stats["mode_detection"] = "règles seules"
    assert any("modèle de langue français" in limite for limite in textes_limites(stats))


def test_annoter_hote_non_local_est_signale(tmp_path, monkeypatch, capsys):
    from fuitometre import web

    espace = _espace_demo(tmp_path)
    appels = []
    monkeypatch.setattr(web, "lancer_annotation", lambda e, **kw: appels.append(kw))
    capsys.readouterr()
    assert cli.main(["annoter", "--espace", str(espace)]) == 0
    assert appels[-1]["hote"] == "127.0.0.1" and "ATTENTION" not in capsys.readouterr().err
    assert cli.main(["annoter", "--espace", str(espace), "--hote", "0.0.0.0"]) == 0
    assert appels[-1]["hote"] == "0.0.0.0" and "conteneur" in capsys.readouterr().err


def test_connecteur_commande_mesure_un_outil_externe(tmp_path, capsys):
    espace = _espace_demo(tmp_path)
    script = RACINE / "exemples" / "connecteurs" / "masque_simple.py"
    spec = f'cmd:"{sys.executable}" "{script}"'
    capsys.readouterr()
    assert cli.main(["rapport", "--espace", str(espace), "--connecteur", spec]) == 0
    stats = json.loads((espace / "rapports" / "rapport-fuitometre.json").read_text(encoding="utf-8"))
    assert stats["connecteur"] == {"type": "commande", "nom": script.name}
    par_type = {t["type"]: t for t in stats["par_type"]}
    assert par_type["EMAIL"]["non_masquees"] == 0          # the naive tool masks e-mail addresses
    assert par_type["PERSONNE"]["non_masquees"] > 0        # and nothing else
    assert "masquages_inutiles" not in stats["indicateurs"] and "jetons_produits" not in stats["indicateurs"]
    html_rapport = (espace / "rapports" / "rapport-fuitometre.html").read_text(encoding="utf-8")
    assert "outil externe" in html_rapport and "Restaurations exactes" not in html_rapport
    assert "mots non annotés modifiés ou supprimés" in html_rapport


def test_connecteur_python_et_erreurs(tmp_path, monkeypatch, capsys):
    from fuitometre.connecteurs import ErreurConnecteur, creer_connecteur

    (tmp_path / "mon_masque.py").write_text(
        "import re\n\ndef masque(t):\n    return re.sub(r'[A-Z][a-z]+', 'X', t)\n\ndef casse(t):\n    return 3\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    connecteur = creer_connecteur("py:mon_masque:masque")
    assert connecteur.masque("Marie Dupont") == "X X"
    with pytest.raises(ErreurConnecteur):
        creer_connecteur("py:mon_masque:casse").masque("x")
    for mauvais in ("nimporte", "cmd:", "py:inconnu:f", "py:mon_masque"):
        with pytest.raises(ErreurConnecteur):
            creer_connecteur(mauvais)
    with pytest.raises(ErreurConnecteur, match="introuvable"):
        creer_connecteur("cmd:programme-qui-nexiste-pas").masque("texte secret")

    espace = _espace_demo(tmp_path)
    capsys.readouterr()
    assert cli.main(["rapport", "--espace", str(espace), "--connecteur", "py:mon_masque:masque"]) == 0
    assert cli.main(["rapport", "--espace", str(espace), "--connecteur", "cmd:programme-qui-nexiste-pas"]) == 2
    erreur = capsys.readouterr().err
    assert "Rapport refusé" in erreur and "texte secret" not in erreur


def test_connecteur_en_echec_ne_divulgue_pas_le_texte(tmp_path):
    from fuitometre.connecteurs import ErreurConnecteur, creer_connecteur

    script = tmp_path / "echec.py"
    script.write_text("import sys\nsys.stderr.write(sys.stdin.read())\nsys.exit(3)\n", encoding="utf-8")
    connecteur = creer_connecteur(f'cmd:"{sys.executable}" "{script}"')
    with pytest.raises(ErreurConnecteur) as e:
        connecteur.masque("Donnée très secrète")
    assert "secrète" not in str(e.value) and "code 3" in str(e.value)


def _deux_annotateurs(tmp_path):
    """A workspace where Marie and Karim reviewed every document, and disagree on one entity."""
    espace = _espace_demo(tmp_path)
    for meta in lire_manifeste(espace)["documents"]:
        doc = charger_document(espace, meta["id"], "marie")
        enregistrer_annotation(espace, meta["id"], doc["entites"], True, "marie")
        entites = list(doc["entites"])
        if meta["id"] == "doc-0001" and entites:
            entites = entites[1:]  # Karim missed the first entity of the first document
        enregistrer_annotation(espace, meta["id"], entites, True, "karim")
    return espace


def test_annotateurs_separes_et_reference_obligatoire(tmp_path):
    from fuitometre.espace import ReferenceAmbigue, _documents_annotes, annotateurs_actifs

    espace = _deux_annotateurs(tmp_path)
    assert annotateurs_actifs(espace) == ["defaut", "karim", "marie"]
    with pytest.raises(ReferenceAmbigue):
        _documents_annotes(espace)
    union, _ = _documents_annotes(espace, reference="union")
    inter, _ = _documents_annotes(espace, reference="intersection")
    marie, _ = _documents_annotes(espace, reference="marie")
    karim, _ = _documents_annotes(espace, reference="karim")
    nb = lambda docs: sum(len(d["entites"]) for d in docs)
    assert nb(karim) < nb(marie) and nb(inter) <= nb(karim) and nb(union) >= nb(marie)
    with pytest.raises(Exception, match="Nom d'annotateur invalide"):
        enregistrer_annotation(espace, "doc-0001", [], True, "../evil")


def test_accord_entre_annotateurs_dans_cli_et_rapport(tmp_path, capsys):
    from fuitometre.accord import calculer_accord

    espace = _deux_annotateurs(tmp_path)
    accord = calculer_accord(espace, "marie", "karim")
    assert accord["documents_compares"] == 5 and accord["documents_identiques"] == 4
    assert 0.9 < accord["kappa"] < 1.0 and accord["interpretation"] == "quasi parfait"
    assert accord["entites"]["f1_exact"] < 1.0
    with pytest.raises(Exception, match="deux annotateurs différents"):
        calculer_accord(espace, "marie", "marie")

    capsys.readouterr()
    assert cli.main(["accord", "--espace", str(espace), "--a", "marie", "--b", "karim"]) == 0
    assert "Kappa de Cohen" in capsys.readouterr().out
    assert cli.main(["rapport", "--espace", str(espace)]) == 2          # reference not chosen
    assert cli.main(["rapport", "--espace", str(espace), "--reference", "union", "--dpia", "--pdf"]) == 0
    stats = json.loads((espace / "rapports" / "rapport-fuitometre.json").read_text(encoding="utf-8"))
    assert stats["annotation"]["reference"] == "union" and stats["annotation"]["accords"]
    html_rapport = (espace / "rapports" / "rapport-fuitometre.html").read_text(encoding="utf-8")
    assert "Accord entre annotateurs" in html_rapport and "union des annotations" in html_rapport
    assert "kappa" in (espace / "rapports" / "rapport-fuitometre-annexe-dpia.md").read_text(encoding="utf-8").lower()
    for texte in (html_rapport, json.dumps(stats)):
        assert "REF-7741" not in texte
    from pypdf import PdfReader

    pdf = espace / "rapports" / "rapport-fuitometre.pdf"
    assert "Accord entre annotateurs" in " ".join(p.extract_text() for p in PdfReader(str(pdf)).pages)


def test_page_locale_enregistre_pour_un_annotateur(tmp_path):
    espace = _espace_demo(tmp_path)
    client = _client(espace, annotateur="marie")
    assert client.get("/api/etat").json()["annotateur"] == "marie"
    doc = client.get("/api/documents/doc-0001").json()
    assert doc["relu"] is False and doc["entites"] == doc["propositions"]
    assert client.put("/api/documents/doc-0001", json={"entites": [], "relu": True}).status_code == 200
    assert client.get("/api/documents/doc-0001").json()["relu"] is True
    defaut = _client(espace)
    assert defaut.get("/api/documents/doc-0001").json()["entites"] != []   # the default annotator is untouched


def _pages_du_site():
    site = RACINE / "site"
    return sorted(p for p in site.rglob("*.html") if "assets" not in p.relative_to(site).parts)


def test_pages_du_site_francais_et_anglais_sont_coherentes():
    from html.parser import HTMLParser

    site = RACINE / "site"
    base = "https://fuitometre.optidata-services.com"
    pages = _pages_du_site()
    noms = {p.relative_to(site).as_posix() for p in pages}
    assert noms == {
        "index.html", "pilote.html", "benchmark.html", "securite.html",
        "en/index.html", "en/pilot.html", "en/benchmark.html", "en/security.html",
        "mentions-legales.html", "en/legal.html",
    }

    class Analyse(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids, self.liens, self.alternates, self.bloc = set(), [], {}, []
            self.lang, self.canonical, self.ld, self._ld = None, None, [], False

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag == "html":
                self.lang = a.get("lang")
            if "id" in a:
                self.ids.add(a["id"])
            if tag == "a" and "href" in a:
                self.liens.append(a["href"])
            if tag == "link" and a.get("rel") == "alternate":
                self.alternates[a["hreflang"]] = a["href"]
            if tag == "link" and a.get("rel") == "canonical":
                self.canonical = a["href"]
            if tag in ("script", "img") and "src" in a:
                assert not a["src"].startswith(("http:", "https:", "//")), a["src"]
            if tag == "link" and a.get("rel") == "stylesheet":
                assert not a["href"].startswith(("http:", "https:", "//")), a["href"]
            if "style" in a or tag == "style":
                self.bloc.append(tag)
            if tag == "script" and "src" not in a:
                if a.get("type") == "application/ld+json":
                    self._ld = True
                else:
                    self.bloc.append("script")

        def handle_data(self, data):
            if self._ld and data.strip():
                self.ld.append(json.loads(data))

        def handle_endtag(self, tag):
            if tag == "script":
                self._ld = False

    analyses = {}
    for page in pages:
        nom = page.relative_to(site).as_posix()
        texte = page.read_text(encoding="utf-8")
        analyse = Analyse()
        analyse.feed(texte)
        analyses[nom] = analyse
        assert not analyse.bloc, f"{nom} : ni style ni script en ligne (CSP)."
        assert analyse.lang == ("en" if nom.startswith("en/") else "fr"), nom
        assert "daouda.diop" not in texte, nom
        assert set(analyse.alternates) == {"fr", "en", "x-default"}, nom
        assert analyse.canonical.startswith(base), nom
        assert analyse.canonical == (analyse.alternates["en"] if analyse.lang == "en" else analyse.alternates["fr"]), nom
        assert 'hreflang="' in texte and "<title>" in texte, nom
        for lien in analyse.liens:
            if lien.startswith(("http://", "https://", "mailto:")):
                continue
            chemin, _, ancre = lien.partition("#")
            if not chemin:
                assert ancre in analyse.ids or ancre == "", (nom, lien)
                continue
            cible = chemin.lstrip("/")
            if cible == "" or cible.endswith("/"):
                cible += "index.html"
            assert (site / cible).is_file(), (nom, lien)
    # Les ancres vers une autre page existent aussi.
    for nom, analyse in analyses.items():
        for lien in analyse.liens:
            chemin, _, ancre = lien.partition("#")
            if chemin and ancre and not lien.startswith(("http", "mailto")):
                cible = chemin.lstrip("/") or "index.html"
                cible = cible + "index.html" if cible.endswith("/") else cible
                assert ancre in analyses[cible].ids, (nom, lien)
    assert analyses["index.html"].ld and analyses["en/index.html"].ld

    sitemap = (site / "sitemap.xml").read_text(encoding="utf-8")
    dockerfile = (site / "Dockerfile").read_text(encoding="utf-8")
    for nom in noms:
        loc = f"{base}/" + ("" if nom == "index.html" else nom.removesuffix("index.html"))
        assert f"<loc>{loc}</loc>" in sitemap, loc
    assert "COPY en " in dockerfile and "pilote.html" in dockerfile and "benchmark.html" in dockerfile


def test_pages_de_rapport_du_site_respectent_la_csp():
    site = RACINE / "site"
    for nom in ("rapport-demo-fictif.html", "benchmark-sas.html"):
        page = (site / "assets" / nom).read_text(encoding="utf-8")
        assert "<style" not in page and "style=" not in page, nom
        css = re.search(r'href="/assets/([^"]+\.css)"', page).group(1)
        assert (site / "assets" / css).is_file()
    chiffres = json.loads((site / "assets" / "benchmark-sas.json").read_text(encoding="utf-8"))
    jeu = chiffres["jeux"]["nouveau jeu de contrôle"]
    page = (site / "benchmark.html").read_text(encoding="utf-8")
    assert f"{jeu['avec_fuite']} sur {jeu['documents']}" in page
    assert f"{jeu['taux_pourcent']:.1f}".replace(".", ",") in page


def test_packs_sante_et_juridique_detectent_leurs_identifiants(tmp_path):
    from sas.detection import Detecteur

    cas = {
        "sante": [
            ("dossier patient 2026045123", "DOSSIER_PATIENT", "2026045123"),
            ("RPPS 10101234567", "RPPS", "10101234567"),
            ("FINESS 750712184", "FINESS", "750712184"),
            ("Hospitalisée le 03/04/2026", "DATE_SOINS", "03/04/2026"),
            ("Adhérent mutuelle : A12345678", "ASSURE", "A12345678"),
        ],
        "juridique": [
            ("RG n° 21/01234", "DOSSIER", "21/01234"),
            ("pourvoi n° 21-12.345", "POURVOI", "21-12.345"),
            ("Toque P123", "BARREAU", "P123"),
            ("RCS Paris B 552 100 554", "RCS", "552 100 554"),
            ("Audience du 14/05/2026", "DATE_PROCEDURE", "14/05/2026"),
        ],
    }
    for pack, exemples in cas.items():
        detecteur = Detecteur(pack, modele=False)
        for texte, type_attendu, valeur in exemples:
            trouve = {(e.type, texte[e.debut:e.fin]) for e in detecteur.detecte(texte)}
            assert (type_attendu, valeur) in trouve, (pack, texte, trouve)
        # Un texte ordinaire ne déclenche rien.
        assert not Detecteur(pack, modele=False).detecte("Le service ouvre à neuf heures, merci de prévenir.")
    # Le pack par défaut ne connaît pas ces types.
    assert not any(e.type == "RPPS" for e in Detecteur("rh", modele=False).detecte("RPPS 10101234567"))

    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("Dossier patient 2026045123.", encoding="utf-8")
    manifeste = importer_dossier(source, tmp_path / "espace", pack="sante")
    assert manifeste["pack"] == "sante"
    assert {"RPPS", "FINESS", "DOSSIER_PATIENT"} <= set(manifeste["types_proposes"])


def test_pack_finance_detecte_ses_identifiants(tmp_path):
    from sas.detection import Detecteur

    detecteur = Detecteur("finance", modele=False)
    for texte, type_attendu, valeur in [
        ("BIC : BNPAFRPPXXX", "BIC", "BNPAFRPPXXX"),
        ("RIB 30004 00828 00010674633 12", "COMPTE", "30004 00828 00010674633 12"),
        ("compte courant 12345678901", "COMPTE", "12345678901"),
        ("contrat n° 2026-0045123", "CONTRAT", "2026-0045123"),
        ("n° client : 4455667", "CLIENT_ID", "4455667"),
        ("TVA FR 12 345678901", "TVA", "FR 12 345678901"),
        ("Prêt signé le 12/01/2024", "DATE_CONTRAT", "12/01/2024"),
    ]:
        trouve = {(e.type, texte[e.debut:e.fin]) for e in detecteur.detecte(texte)}
        assert (type_attendu, valeur) in trouve, (texte, trouve)
    assert not detecteur.detecte("Taux de 3,2 % sur vingt ans, merci de revenir vers nous.")
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("Contrat n° 2026-0045123.", encoding="utf-8")
    manifeste = importer_dossier(source, tmp_path / "espace", pack="finance")
    assert manifeste["pack"] == "finance" and "BIC" in manifeste["types_proposes"]


def test_les_titres_des_cartes_du_site_ont_un_style():
    css = (RACINE / "site" / "assets" / "styles.css").read_text(encoding="utf-8")
    assert ".carte-probleme h2" in css and ".carte-probleme .chiffre" in css
    for nom in ("benchmark.html", "en/benchmark.html"):
        page = (RACINE / "site" / nom).read_text(encoding="utf-8")
        assert 'class="chiffre"' in page and "numero-carte" not in page, nom


def _doc(texte, *valeurs, type_="PERSONNE"):
    entites = []
    for v in valeurs:
        d = texte.index(v)
        entites.append({"type": type_, "debut": d, "fin": d + len(v)})
    return {"id": "d1", "texte": texte, "format": "txt", "entites": entites}


def _mesurer(doc, masque):
    from fuitometre.connecteurs import Connecteur, evalue_connecteur

    return evalue_connecteur([doc], Connecteur("python", "essai", masque))


FOND = "Voici le compte rendu de la réunion du lundi matin au siège."


def test_une_sortie_invalide_ne_donne_jamais_zero_fuite():
    from fuitometre.connecteurs import MesureInvalide
    from fuitometre.rapport import construire_statistiques

    texte = f"{FOND} Marie Dupont a présenté le budget."
    doc = _doc(texte, "Marie Dupont")
    for sortie in ("", "   \n", "Error: model unavailable", "Un tout autre texte sans aucun rapport avec l'entrée de départ."):
        resultat = _mesurer(doc, lambda _t, s=sortie: s)
        assert resultat["invalides"] == ["d1"], sortie
    # Le rapport refuse de produire un taux : pas de "0 % de fuite" trompeur.
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "src"
        source.mkdir()
        (source / "a.txt").write_text(texte, encoding="utf-8")
        from fuitometre.espace import enregistrer_annotation

        espace = Path(tmp) / "espace"
        manifeste = importer_dossier(source, espace)
        enregistrer_annotation(espace, manifeste["documents"][0]["id"], [{"type": "PERSONNE", "debut": texte.index("Marie"), "fin": texte.index("Marie") + 12}], relu=True)
        with pytest.raises(MesureInvalide):
            construire_statistiques(espace, connecteur=Connecteur_vide())


def Connecteur_vide():
    from fuitometre.connecteurs import Connecteur

    return Connecteur("python", "vide", lambda _t: "")


def test_la_fuite_est_vue_malgre_casse_accents_espaces_et_unicode():
    cas = [
        (f"{FOND} Marie Dupont a présenté le budget.", "Marie Dupont", lambda t: t.replace("Marie Dupont", "MARIE DUPONT")),
        (f"{FOND} Hélène Léger a présenté le budget.", "Hélène Léger", lambda t: t.replace("Hélène Léger", "Helene Leger")),
        (f"{FOND} Hélène Léger a présenté le budget.", "Hélène Léger", lambda t: t.replace("Hélène", "He\u0301le\u0300ne")),
        (f"{FOND} Appelez le 06 12 34 56 78 pour confirmer.", "06 12 34 56 78", lambda t: t.replace("06 12 34 56 78", "0612345678")),
        (f"{FOND} Virement sur FR76 3000 6000 0112 3456 7890 189 demain.", "FR76 3000 6000 0112 3456 7890 189", lambda t: t.replace("FR76 3000 6000 0112 3456 7890 189", "FR7630006000011234567890189")),
        (f"{FOND} Marie Dupont a présenté le budget.", "Marie Dupont", lambda t: t.replace("Marie Dupont", "Marie\nDupont")),
        (f"{FOND} Marie Dupont a présenté le budget.", "Marie Dupont", lambda t: t.replace("Marie Dupont", "Marie-Dup-\nont")),
    ]
    for texte, valeur, masque in cas:
        resultat = _mesurer(_doc(texte, valeur), masque)
        assert not resultat["invalides"], valeur
        assert len(resultat["fuites"]) == 1, (valeur, masque(texte))


def test_pas_de_fausse_fuite_si_le_mot_existe_ailleurs_non_annote():
    texte = f"{FOND} Jean Dupont habite à Lyon. La société Dupont Frères est une entreprise voisine."
    doc = _doc(texte, "Jean Dupont")
    resultat = _mesurer(doc, lambda t: t.replace("Jean Dupont", "[PERSONNE_1]"))
    assert not resultat["invalides"] and not resultat["fuites"]
    # La même valeur annotée deux fois, masquée une seule fois : une seule fuite.
    texte2 = f"{FOND} Marie Dupont ouvre. Puis Marie Dupont conclut."
    doc2 = _doc(texte2, "Marie Dupont")
    doc2["entites"].append({"type": "PERSONNE", "debut": texte2.rindex("Marie Dupont"), "fin": texte2.rindex("Marie Dupont") + 12})
    resultat2 = _mesurer(doc2, lambda t: t.replace("Marie Dupont", "[P]", 1))
    assert len(resultat2["fuites"][0][1]) == 1


def test_un_outil_qui_remplace_par_de_faux_noms_ne_fuit_pas():
    texte = f"{FOND} Marie Dupont a présenté le budget à Karim Benali."
    doc = _doc(texte, "Marie Dupont", "Karim Benali")
    resultat = _mesurer(doc, lambda t: t.replace("Marie Dupont", "Sophie Martin").replace("Karim Benali", "Paul Durand"))
    assert not resultat["invalides"] and not resultat["fuites"]
    # Choix assumé : un faux nom qui reprend un mot réel de la valeur d'origine laisse ce mot lisible, donc compte.
    resultat = _mesurer(_doc(texte, "Marie Dupont"), lambda t: t.replace("Marie Dupont", "Pierre Marie"))
    assert len(resultat["fuites"]) == 1


def test_masquages_inutiles_des_outils_externes_dans_le_rapport(tmp_path):
    from fuitometre.connecteurs import Connecteur
    from fuitometre.espace import enregistrer_annotation
    from fuitometre.rapport import construire_statistiques

    texte = f"{FOND} Marie Dupont a présenté le budget."
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text(texte, encoding="utf-8")
    espace = tmp_path / "espace"
    manifeste = importer_dossier(source, espace)
    d = texte.index("Marie")
    enregistrer_annotation(espace, manifeste["documents"][0]["id"], [{"type": "PERSONNE", "debut": d, "fin": d + 12}], relu=True)
    # L'outil masque aussi le mot "budget", qui n'est pas annoté.
    stats = construire_statistiques(espace, connecteur=Connecteur("python", "x", lambda t: t.replace("Marie Dupont", "[P]").replace("budget", "[X]")))
    ind = stats["indicateurs"]
    assert ind["mots_non_annotes"] - ind["mots_non_annotes_conserves"] == 1
    assert 0 < ind["taux_texte_conserve_pourcent"] < 100


def test_serveur_d_annotation_refuse_hote_origine_et_requete_sans_jeton(tmp_path):
    espace = _espace_demo(tmp_path)
    app = creer_app(espace, port=8765)
    jeton = app.state.jeton
    assert len(jeton) >= 32 and creer_app(espace).state.jeton != jeton   # random, new at each launch
    bon = {"Host": "127.0.0.1:8765"}
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    # Host: only the loopback names with the right port (blocks DNS rebinding).
    for hote in ("evil.example:8765", "127.0.0.1:9999", "127.0.0.1", "192.168.1.5:8765", "localhost.evil.example:8765"):
        for chemin in ("/", "/api/etat", "/static/annotateur.js"):
            reponse = client.get(chemin, headers={"Host": hote, "X-Fuitometre-Jeton": jeton})
            assert reponse.status_code == 403, (hote, chemin)
    for hote in ("127.0.0.1:8765", "localhost:8765", "[::1]:8765"):
        assert client.get("/", headers={"Host": hote}).status_code == 200

    # Token: required by every API route, never by the page itself.
    assert client.get("/", headers=bon).status_code == 200
    for methode, chemin in (("get", "/api/sante"), ("get", "/api/etat"), ("get", "/api/documents"),
                            ("get", "/api/documents/doc-0001"), ("put", "/api/documents/doc-0001")):
        for entetes in (bon, {**bon, "X-Fuitometre-Jeton": "mauvais"}):
            assert getattr(client, methode)(chemin, headers=entetes).status_code == 401, (chemin, entetes)
    assert client.get("/api/etat", headers={**bon, "X-Fuitometre-Jeton": jeton}).status_code == 200

    # Origin: a foreign origin is refused even with the token (cross-site request).
    ok = {**bon, "X-Fuitometre-Jeton": jeton}
    corps = {"entites": [], "relu": True}
    assert client.put("/api/documents/doc-0001", json=corps, headers={**ok, "Origin": "https://evil.example"}).status_code == 403
    assert client.put("/api/documents/doc-0001", json=corps, headers={**ok, "Origin": "null"}).status_code == 403
    assert client.put("/api/documents/doc-0001", json=corps, headers={**ok, "Origin": "http://127.0.0.1:8765"}).status_code == 200


def test_lancement_donne_une_adresse_avec_jeton_et_garde_les_controles_avec_docker(tmp_path, monkeypatch, capsys):
    import uvicorn

    espace = _espace_demo(tmp_path)
    lances = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: lances.append((app, kw)))
    ouverts = []
    monkeypatch.setattr("webbrowser.open", lambda url: ouverts.append(url))
    from fuitometre.web import lancer_annotation

    lancer_annotation(espace, port=8765, hote="0.0.0.0")
    app, options = lances[0]
    assert options["host"] == "0.0.0.0"
    adresse = [ligne for ligne in capsys.readouterr().out.splitlines() if "#jeton=" in ligne]
    assert adresse and f"#jeton={app.state.jeton}" in adresse[0] and "http://127.0.0.1:8765/" in adresse[0]
    # Inside a container the controls stay on: a request addressed to another name is refused.
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    assert client.get("/api/etat", headers={"Host": "172.17.0.2:8765", "X-Fuitometre-Jeton": app.state.jeton}).status_code == 403
    assert client.get("/api/etat", headers={"X-Fuitometre-Jeton": app.state.jeton}).status_code == 200


def test_la_page_d_annotation_envoie_le_jeton():
    js = (RACINE / "fuitometre" / "static" / "annotateur.js").read_text(encoding="utf-8")
    assert "X-Fuitometre-Jeton" in js and "location.hash" in js and "replaceState" in js


@pytest.mark.skipif(os.name == "nt", reason="les droits POSIX n'existent pas sous Windows")
def test_dossiers_en_700_et_fichiers_en_600(tmp_path):
    import stat

    espace = tmp_path / "parent" / "espace"
    from fuitometre.demo import executer_demo

    executer_demo(espace)
    generer_rapport(espace, pdf=True, dpia=True, fictif=True)
    exporter_jsonl(espace)
    trouves = list(espace.rglob("*"))
    assert len(trouves) > 10
    for chemin in [espace, *trouves]:
        mode = stat.S_IMODE(chemin.stat().st_mode)
        assert mode == (0o700 if chemin.is_dir() else 0o600), (chemin.relative_to(tmp_path), oct(mode))


def test_avertissement_dossier_synchronise_et_rappel_de_purge(tmp_path, capsys):
    from fuitometre.espace import avertissement_synchronisation

    for chemin in ("/home/u/OneDrive - Société/espace", "C:/Users/u/Dropbox/espace", "/Users/u/Library/Mobile Documents/com~apple~CloudDocs/e",
                   "/Users/u/Library/CloudStorage/GoogleDrive-x/e", "/home/u/iCloud Drive/e", "/home/u/Nextcloud/e"):
        assert avertissement_synchronisation(chemin), chemin
    for chemin in ("/home/u/dev/espace", "/tmp/espace", "/home/u/boxes/espace"):
        assert avertissement_synchronisation(chemin) is None, chemin

    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("Bonjour Marie Dupont.", encoding="utf-8")
    espace = tmp_path / "Dropbox" / "espace"
    capsys.readouterr()
    assert cli.main(["importer", "--source", str(source), "--espace", str(espace)]) == 0
    sortie = capsys.readouterr()
    assert "synchronis" in sortie.err and "Dropbox" in sortie.err

    assert cli.main(["purger", "--espace", str(espace), "--oui"]) == 0
    assert "sauvegardes" in capsys.readouterr().out


def _espace_texte(tmp_path, texte, entites, **options):
    from fuitometre.espace import enregistrer_annotation

    source = tmp_path / "src"
    source.mkdir(parents=True, exist_ok=True)
    (source / "a.txt").write_text(texte, encoding="utf-8")
    espace = tmp_path / "espace"
    manifeste = importer_dossier(source, espace, **options)
    enregistrer_annotation(espace, manifeste["documents"][0]["id"], entites, relu=True)
    return espace, manifeste


def _entites(texte, *valeurs, occurrence=0):
    resultat = []
    for v in valeurs:
        d = -1
        for _ in range(occurrence + 1):
            d = texte.index(v, d + 1)
        resultat.append({"type": "PERSONNE", "debut": d, "fin": d + len(v)})
    return resultat


def test_valeur_annotee_une_fois_mais_presente_ailleurs_est_signalee(tmp_path):
    texte = "Marie Dupont ouvre la séance. Plus tard, MARIE  DUPONT conclut et Jean Martin écoute."
    espace, _ = _espace_texte(tmp_path, texte, _entites(texte, "Marie Dupont", "Jean Martin"))
    stats = construire_statistiques(espace)
    assert stats["annotation"]["valeurs_non_annotees"] == {"documents": 1, "occurrences": 1}
    from fuitometre.rapport import textes_limites

    assert any("annotée ailleurs" in x for x in textes_limites(stats))
    assert any("annotée ailleurs" in r["sujet"] for r in stats["recommandations"])
    complet = _entites(texte, "Marie Dupont", "Jean Martin") + [{"type": "PERSONNE", "debut": texte.index("MARIE"), "fin": texte.index("MARIE") + 13}]
    from fuitometre.espace import enregistrer_annotation

    enregistrer_annotation(espace, "doc-0001", complet, relu=True)
    assert construire_statistiques(espace)["annotation"]["valeurs_non_annotees"] == {"documents": 0, "occurrences": 0}


def test_mode_sans_propositions_et_recommandation_pour_le_sas(tmp_path):
    texte = "Bonjour Marie Dupont, merci de passer au bureau demain matin."
    e1, m1 = _espace_texte(tmp_path / "a", texte, _entites(texte, "Marie Dupont"), propositions=False)
    assert m1["propositions"] is False
    doc = charger_document(e1, "doc-0001")
    assert doc["propositions"] == []
    stats = construire_statistiques(e1)
    assert stats["annotation"]["propositions"] is False
    assert not any("sans propositions" in r["sujet"] for r in stats["recommandations"])

    e2, m2 = _espace_texte(tmp_path / "b", texte, _entites(texte, "Marie Dupont"))
    assert m2["propositions"] is True
    stats2 = construire_statistiques(e2)
    assert stats2["annotation"]["propositions"] is True
    assert any("sans propositions" in r["sujet"] for r in stats2["recommandations"])
    # Pour un outil externe, les propositions du Sas ne sont plus celles de l'outil mesuré.
    from fuitometre.connecteurs import Connecteur

    externe = construire_statistiques(e2, connecteur=Connecteur("python", "x", lambda t: t.replace("Marie Dupont", "[P]")))
    assert not any("sans propositions" in r["sujet"] for r in externe["recommandations"])
    page = rendre_rapport_html(stats2)
    assert "avec propositions du Sas" in page and "sans propositions" in rendre_rapport_html(stats)


def test_le_rapport_dit_comment_l_echantillon_a_ete_choisi(tmp_path, capsys):
    from fuitometre.rapport import textes_limites

    texte = "Bonjour Marie Dupont, merci de passer au bureau demain matin."
    for choix, attendu in (("aleatoire", "tiré au hasard"), ("choisi", "choisi par une personne"), (None, "inconnu")):
        options = {} if choix is None else {"echantillon": choix}
        espace, manifeste = _espace_texte(tmp_path / (choix or "defaut"), texte, _entites(texte, "Marie Dupont"), **options)
        assert manifeste["echantillon"] == (choix or "inconnu")
        stats = construire_statistiques(espace)
        assert stats["annotation"]["echantillon"] == (choix or "inconnu")
        assert any(attendu in x for x in textes_limites(stats)), choix
        assert attendu.split()[0] in rendre_rapport_html(stats) or choix is None
    with pytest.raises(SystemExit):
        cli.main(["importer", "--source", str(tmp_path), "--echantillon", "n-importe-quoi"])
    capsys.readouterr()
    source = tmp_path / "s2"
    source.mkdir()
    (source / "a.txt").write_text(texte, encoding="utf-8")
    assert cli.main(["importer", "--source", str(source), "--espace", str(tmp_path / "e2"), "--echantillon", "aleatoire", "--sans-propositions"]) == 0
    assert "Conseil" not in capsys.readouterr().out
    assert cli.main(["importer", "--source", str(source), "--espace", str(tmp_path / "e3")]) == 0
    assert "--sans-propositions" in capsys.readouterr().out
    manifeste = lire_manifeste(tmp_path / "e2")
    assert manifeste["echantillon"] == "aleatoire" and manifeste["propositions"] is False


def test_site_mentions_legales_tarif_et_promesse_nuancee():
    site = RACINE / "site"
    for nom in ("mentions-legales.html", "en/legal.html"):
        page = (site / nom).read_text(encoding="utf-8")
        assert "[À COMPLÉTER" not in page, nom
        assert "933 312 845" in page and "293 B" in page and "Vauréal" in page and "OVH" in page, nom
        assert "2 900" in page or "2,900" in page, nom
    for nom, mot in (("pilote.html", "2 900 €"), ("en/pilot.html", "€2,900")):
        page = (site / nom).read_text(encoding="utf-8")
        # Le tarif de base est affiché ; seule l'option (réglage, contre-mesure) est sur devis.
        hors_option = page.replace("En option, sur devis : aide au réglage", "").replace("Optional, on quote: help tuning", "")
        assert mot in page and "sur devis" not in hors_option.lower().replace("avec un devis", "") and "On quote" not in hors_option, nom
    for nom in ("index.html", "en/index.html"):
        page = (site / nom).read_text(encoding="utf-8")
        assert "Non, jamais" not in page and "No, never" not in page and "<em>Jamais.</em>" not in page and "<em>Never.</em>" not in page, nom
        fragments = (("un connecteur externe que vous choisissez", "un connecteur qui appelle un service distant") if nom == "index.html"
                     else ("an external connector you choose", "a connector that calls a remote service"))
        assert all(f in page for f in fragments), nom
        assert ("mentions-legales.html" if nom == "index.html" else "en/legal.html") in page


def test_les_commandes_citees_sur_le_site_sont_valides_pour_la_ligne_de_commande():
    from html.parser import HTMLParser

    class Texte(HTMLParser):
        def __init__(self):
            super().__init__()
            self.morceaux = []

        def handle_data(self, data):
            self.morceaux.append(data)

    parseur = cli.construire_parseur()
    site = RACINE / "site"
    trouvees = 0
    for nom in ("index.html", "en/index.html"):
        extracteur = Texte()
        extracteur.feed((site / nom).read_text(encoding="utf-8"))
        texte = "".join(extracteur.morceaux)
        for ligne in re.findall(r"python -m fuitometre ([a-z]+[^\n$]*)", texte):
            parseur.parse_args(ligne.split())     # SystemExit if the command or an option no longer exists
            trouvees += 1
        assert "pip install fuitometre" in texte, nom
        assert "https://github.com/dkd82/fuitometre" in (site / nom).read_text(encoding="utf-8")
    assert trouvees >= 10


def test_le_logo_du_rapport_a_une_taille_explicite_meme_sans_feuille_de_style():
    for chemin in (RACINE / "site/assets/rapport-demo-fictif.html", RACINE / "exemples/fuitometre/rapport-demo-fictif.html"):
        html = chemin.read_text(encoding="utf-8")
        assert '<svg width="40" height="40" viewBox="0 0 64 64"' in html, chemin


def test_un_document_court_dont_la_sortie_est_sans_rapport_n_est_jamais_sans_fuite():
    court = "Appelez Marie Dupont au 0612345678 demain."
    doc = _doc(court, "Marie Dupont", "0612345678")
    for sortie in ("Bonjour tout le monde", "Error: model unavailable", "Le budget est approuvé", "ok merci"):
        resultat = _mesurer(doc, lambda _t, s=sortie: s)
        assert resultat["invalides"] == ["d1"], sortie
    # Un document court correctement masqué reste valide, et sans fuite.
    bon = _mesurer(doc, lambda t: t.replace("Marie Dupont", "[PERSONNE_1]").replace("0612345678", "[TEL_1]"))
    assert not bon["invalides"] and not bon["fuites"]
    # Un document entièrement annoté, correctement masqué, reste valide.
    tout = "Marie Dupont 0612345678"
    entier = _mesurer(_doc(tout, "Marie Dupont", "0612345678"), lambda t: "[PERSONNE_1] [TEL_1]")
    assert not entier["invalides"] and not entier["fuites"]
    # Entièrement annoté et sortie sans rapport : non vérifiable.
    assert _mesurer(_doc(tout, "Marie Dupont", "0612345678"), lambda t: "Bonjour tout le monde")["invalides"] == ["d1"]
    # Un document court dont la valeur reste lisible garde sa fuite.
    assert len(_mesurer(doc, lambda t: t.replace("0612345678", "[TEL_1]"))["fuites"]) == 1


@pytest.mark.parametrize("original, sortie", [
    ("06 12 34 56 78", "+33 6 12 34 56 78"),
    ("06 12 34 56 78", "+33612345678"),
    ("06 12 34 56 78", "0033 6 12 34 56 78"),
    ("06 12 34 56 78", "0033612345678"),
    ("06 12 34 56 78", "06.12.34.56.78"),
    ("06 12 34 56 78", "+33 (0)6 12 34 56 78"),
    ("+33 6 12 34 56 78", "0612345678"),
    ("+33612345678", "06 12 34 56 78"),
    ("0033 6 12 34 56 78", "06 12 34 56 78"),
])
def test_un_meme_numero_francais_est_reconnu_sous_toutes_ses_formes(original, sortie):
    texte = f"{FOND} Appelez le {original} pour confirmer."
    resultat = _mesurer(_doc(texte, original), lambda t: t.replace(original, sortie))
    assert not resultat["invalides"]
    assert len(resultat["fuites"]) == 1, sortie


def test_un_autre_numero_n_est_pas_une_fuite():
    texte = f"{FOND} Appelez le 06 12 34 56 78 pour confirmer."
    for autre in ("+33 1 98 76 54 32", "09 87 65 43 21", "[TEL_1]"):
        resultat = _mesurer(_doc(texte, "06 12 34 56 78"), lambda t, a=autre: t.replace("06 12 34 56 78", a))
        assert not resultat["fuites"], autre


def test_un_mot_de_la_valeur_ajoute_ailleurs_dans_la_sortie_est_une_fuite():
    texte = f"{FOND} Marie Dupont a présenté le budget."
    doc = _doc(texte, "Marie Dupont")
    fuite = _mesurer(doc, lambda t: t.replace("Marie Dupont", "[PERSONNE_1]") + " Dupont")
    assert not fuite["invalides"] and len(fuite["fuites"]) == 1
    # Un homonyme déjà présent dans le texte d'origine n'est pas compté.
    avec_homonyme = f"{FOND} Marie Dupont a présenté le budget de la société Dupont Frères."
    doc2 = _doc(avec_homonyme, "Marie Dupont")
    propre = _mesurer(doc2, lambda t: t.replace("Marie Dupont", "[PERSONNE_1]"))
    assert not propre["fuites"]
    # Mais un exemplaire de plus que ceux d'origine l'est.
    de_trop = _mesurer(doc2, lambda t: t.replace("Marie Dupont", "[PERSONNE_1]") + " Dupont")
    assert len(de_trop["fuites"]) == 1
    # Un faux nom différent ajouté ailleurs n'est pas une fuite.
    autre = _mesurer(doc, lambda t: t.replace("Marie Dupont", "[PERSONNE_1]") + " Durand")
    assert not autre["fuites"]


def test_un_rapport_refuse_renomme_l_ancien_avec_sa_date(tmp_path, capsys):
    from fuitometre.connecteurs import MesureInvalide
    from fuitometre.espace import enregistrer_annotation

    texte = f"{FOND} Marie Dupont a présenté le budget."
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text(texte, encoding="utf-8")
    espace = tmp_path / "espace"
    manifeste = importer_dossier(source, espace)
    d = texte.index("Marie")
    enregistrer_annotation(espace, manifeste["documents"][0]["id"], [{"type": "PERSONNE", "debut": d, "fin": d + 12}], relu=True)
    premier = generer_rapport(espace, pdf=False)
    html, js = Path(premier["html"]), Path(premier["json"])
    ancien = html.read_text(encoding="utf-8")
    for f in (html, js):
        os.utime(f, (1_699_963_200, 1_699_963_200))  # 14 novembre 2023, midi UTC
    with pytest.raises(MesureInvalide) as erreur:
        generer_rapport(espace, connecteur=Connecteur_vide())
    # Aucun fichier au nom du rapport : l'ancien ne peut plus passer pour le résultat.
    assert not html.exists() and not js.exists()
    archives = sorted(p.name for p in html.parent.iterdir())
    assert any("ANCIEN-20231114" in n and n.endswith(".html") for n in archives), archives
    assert any("ANCIEN-20231114" in n and n.endswith(".json") for n in archives), archives
    archive = next(p for p in html.parent.iterdir() if p.suffix == ".html")
    assert archive.read_text(encoding="utf-8") == ancien
    assert len(erreur.value.archives) == 2
    # La ligne de commande le dit clairement.
    generer_rapport(espace)  # nouveau rapport valable
    code = cli.main(["rapport", "--espace", str(espace), "--connecteur", f"cmd:{sys.executable} -c pass"])
    sortie = capsys.readouterr()
    assert code == 2
    assert "renommé" in sortie.err and "ANCIEN" in sortie.err and "ne correspond plus" in sortie.err
    assert not html.exists()


# --- commande « fuites » : liste locale des valeurs non masquées --------------------------------------------------

REF = "REF-7741"
TEXTE_FUITES = f"{FOND} Marie Dupont a présenté le budget. Le dossier {REF} est ouvert. Rappeler le 06 12 34 56 78."


def _espace_fuites(tmp_path, texte=TEXTE_FUITES, valeurs=(("PERSONNE", "Marie Dupont"), ("MATRICULE", REF), ("TELEPHONE", "06 12 34 56 78"))):
    from fuitometre.espace import enregistrer_annotation

    source = tmp_path / "src"
    source.mkdir(parents=True, exist_ok=True)
    (source / "a.txt").write_text(texte, encoding="utf-8")
    espace = tmp_path / "espace"
    manifeste = importer_dossier(source, espace)
    entites = [{"type": t, "debut": texte.index(v), "fin": texte.index(v) + len(v)} for t, v in valeurs]
    enregistrer_annotation(espace, manifeste["documents"][0]["id"], entites, relu=True)
    return espace


def _outil_fuites():
    from fuitometre.connecteurs import Connecteur

    # Masque le nom et le numéro, oublie la référence.
    return Connecteur("python", "essai", lambda t: t.replace("Marie Dupont", "[PERSONNE_1]").replace("06 12 34 56 78", "[TEL_1]"))


def test_fuites_donnent_les_memes_totaux_que_le_rapport(tmp_path):
    from fuitometre.fuites import lister_fuites

    espace = _espace_fuites(tmp_path)
    for connecteur in (_outil_fuites(), None):
        stats = construire_statistiques(espace, connecteur=connecteur)
        liste = lister_fuites(espace, connecteur=connecteur)
        assert liste["documents_avec_fuite"] == stats["taux_fuite"]["documents_avec_fuite"]
        assert liste["documents"] == stats["taux_fuite"]["documents"]
        assert liste["par_type"] == {t["type"]: t["non_masquees"] for t in stats["par_type"] if t["non_masquees"]}
        assert liste["valeurs_non_masquees"] == sum(t["non_masquees"] for t in stats["par_type"])
    assert liste["valeurs_non_masquees"] >= 0


def test_fuites_detail_type_valeur_contexte_document_et_cause(tmp_path):
    from fuitometre.fuites import lister_fuites

    espace = _espace_fuites(tmp_path)
    liste = lister_fuites(espace, connecteur=_outil_fuites())
    assert liste["par_type"] == {"MATRICULE": 1}
    fuite = liste["fuites"][0]
    assert fuite["type"] == "MATRICULE" and fuite["valeur"] == REF
    assert REF in fuite["contexte"] and "dossier" in fuite["contexte"] and len(fuite["contexte"]) < 120
    assert fuite["document"] == "a.txt"
    # Outil externe : rien ne démontre la cause, on ne l'invente pas.
    assert fuite["cause"] == "a_examiner"
    assert "à examiner" in fuite["cause_texte"].lower()


def test_fuites_cause_demontrable_seulement(tmp_path):
    from fuitometre.connecteurs import Connecteur
    from fuitometre.fuites import lister_fuites

    texte = f"{FOND} Marie Dupont a présenté le budget."
    espace = _espace_fuites(tmp_path, texte, (("PERSONNE", "Marie Dupont"),))
    ajoute = Connecteur("python", "x", lambda t: t.replace("Marie Dupont", "[P]") + " Dupont")
    assert lister_fuites(espace, connecteur=ajoute)["fuites"][0]["cause"] == "mot_ajoute"
    # Un mot resté en place : rien ne dit pourquoi, on ne l'invente pas.
    en_place = Connecteur("python", "x", lambda t: t.replace("Marie Dupont", "Marie [P]"))
    assert lister_fuites(espace, connecteur=en_place)["fuites"][0]["cause"] == "a_examiner"
    # Numéro retrouvé sous une autre écriture : démontrable.
    espace_tel = _espace_fuites(tmp_path / "t", f"{FOND} Rappeler le 06 12 34 56 78 demain.", (("TELEPHONE", "06 12 34 56 78"),))
    autre_ecriture = Connecteur("python", "x", lambda t: t.replace("06 12 34 56 78", "+33612345678"))
    assert lister_fuites(espace_tel, connecteur=autre_ecriture)["fuites"][0]["cause"] == "ecriture_differente"
    # Sas : la cause « non détecté » n'est donnée que si aucune règle ne couvre la valeur.
    espace2 = _espace_fuites(tmp_path / "b", f"{FOND} Le dossier ZX-9 est ouvert.", (("MATRICULE", "ZX-9"),))
    fuite = lister_fuites(espace2)["fuites"][0]
    assert fuite["cause"] == "non_detecte" and "aucune règle" in fuite["cause_texte"].lower()


def test_fuites_regroupent_les_cas_semblables_avec_une_piste_generique(tmp_path):
    from fuitometre.connecteurs import Connecteur
    from fuitometre.fuites import lister_fuites

    texte = f"{FOND} Dossiers REF-7741, REF-8812 et REF-9034 ouverts. Client Karim Benali."
    valeurs = (("MATRICULE", "REF-7741"), ("MATRICULE", "REF-8812"), ("MATRICULE", "REF-9034"), ("PERSONNE", "Karim Benali"))
    espace = _espace_fuites(tmp_path, texte, valeurs)
    outil = Connecteur("python", "x", lambda t: t)  # ne masque rien
    liste = lister_fuites(espace, connecteur=outil)
    groupes = {g["type"]: g for g in liste["groupes"]}
    assert groupes["MATRICULE"]["nombre"] == 3 and groupes["PERSONNE"]["nombre"] == 1
    assert groupes["MATRICULE"]["piste"].startswith("motif")
    assert groupes["PERSONNE"]["piste"].startswith("dictionnaire")
    assert len(liste["groupes"]) == 2


def test_fuites_fichier_local_protege_exclu_du_rapport_et_purge(tmp_path, capsys, caplog):
    from fuitometre.fuites import lister_fuites

    espace = _espace_fuites(tmp_path)
    with caplog.at_level("DEBUG"):
        liste = lister_fuites(espace, connecteur=_outil_fuites())
    fichiers = [Path(liste["fichier_md"]), Path(liste["fichier_json"])]
    donnees = (espace / "donnees").resolve()
    for f in fichiers:
        assert f.is_file() and donnees in f.resolve().parents            # 1. reste dans donnees/
        assert REF in f.read_text(encoding="utf-8")                      # données réelles
        if os.name != "nt":
            assert f.stat().st_mode & 0o777 == 0o600
    md = fichiers[0].read_text(encoding="utf-8")
    assert "ATTENTION" in md.splitlines()[0] and "valeurs réelles" in md.splitlines()[0]   # 2. avertissement visible
    assert json.loads(fichiers[1].read_text(encoding="utf-8"))["avertissement"].startswith("ATTENTION")
    # 3. exclu du rapport : ni valeur ni fichier
    rapport = generer_rapport(espace, connecteur=_outil_fuites(), pdf=False, dpia=True)
    for cle in ("html", "json", "dpia"):
        contenu = Path(rapport[cle]).read_text(encoding="utf-8")
        assert REF not in contenu and "Marie Dupont" not in contenu and "fuites.md" not in contenu, cle
    assert not any("fuites" in p.name for p in (espace / "rapports").iterdir())
    # Aucune valeur réelle dans les journaux.
    assert REF not in caplog.text and "Marie Dupont" not in caplog.text
    # 4. supprimé par purger
    assert cli.main(["purger", "--espace", str(espace), "--oui"]) == 0
    assert not any(f.exists() for f in fichiers)
    assert not (espace / "donnees").exists()


def test_fuites_console_sans_valeur_reelle(tmp_path, capsys):
    espace = _espace_fuites(tmp_path)
    # Connecteur de ligne de commande : écrit la sortie sans masquer la référence.
    script = tmp_path / "outil.py"
    script.write_text(
        "import sys\nt=sys.stdin.read()\nsys.stdout.write(t.replace('Marie Dupont','[P]').replace('06 12 34 56 78','[T]'))\n",
        encoding="utf-8",
    )
    code = cli.main(["fuites", "--espace", str(espace), "--connecteur", f"cmd:{sys.executable} {script}"])
    sortie = capsys.readouterr()
    assert code == 0
    for valeur in (REF, "Marie Dupont", "06 12 34 56 78", "dossier REF"):
        assert valeur not in sortie.out and valeur not in sortie.err
    assert "matricule" in sortie.out.lower() and "donnees" in sortie.out and "valeurs réelles" in sortie.out
    assert cli.main(["fuites", "--espace", str(tmp_path / "vide")]) == 2


def test_comparer_dit_ce_que_chaque_cas_permet_de_conclure(capsys):
    from fuitometre.comparaison import comparer, rendre_texte

    def mesure(taux, ic, empreinte):
        return {
            "date": "2027-01-02",
            "taux_fuite": {"taux_pourcent": taux, "ic95_pourcent": ic, "documents": 40, "documents_avec_fuite": round(taux * 0.4)},
            "par_type": [{"type": "MATRICULE", "taux_fuite_pourcent": taux}],
            "tracabilite": {"empreinte_jeu_mesure": empreinte},
        }

    avant = mesure(30.0, [18.0, 45.0], "a" * 64)
    # a) même échantillon : vérifie les fuites connues, ne prouve rien en général.
    meme = comparer(avant, mesure(5.0, [1.0, 16.0], "a" * 64))
    assert meme["lecture"] == "verification_corrections" and meme["preuve_generale"] is False
    assert "fuites connues" in meme["conclusion"] and "pas" in meme["conclusion"]
    assert "ne chevauchent pas" not in meme["verdict"]          # aucune significativité annoncée sur le même échantillon
    texte = rendre_texte(meme)
    assert "Même échantillon" in texte and "fuites connues" in texte
    # b) empreintes différentes : cela ne prouve pas un nouvel échantillon.
    autre = comparer(avant, mesure(5.0, [1.0, 16.0], "b" * 64))
    assert autre["lecture"] == "echantillons_differents_recouvrement_inconnu"
    assert autre["preuve_generale"] is False
    assert "recouvrement inconnu" in rendre_texte(autre)
    assert "ne prouve pas" in autre["conclusion"]
    # b') l'utilisateur atteste : c'est une déclaration, jamais une vérification.
    atteste = comparer(avant, mesure(5.0, [1.0, 16.0], "b" * 64), nouvel_echantillon=True)
    assert atteste["lecture"] == "estimation_nouveau_taux" and atteste["preuve_generale"] is True
    assert atteste["attestation"] == {"declaree": True, "verifiee": False}
    assert "déclaration" in atteste["conclusion"] and "non vérifiée" in atteste["conclusion"]
    assert "jamais servi à corriger" in atteste["conclusion"]
    # Le même résultat meilleur sur le même échantillon n'est jamais présenté comme une preuve générale.
    assert meme["preuve_generale"] is False and "preuve" in meme["conclusion"]
    # Même empreinte : l'attestation est refusée, avec une explication.
    from fuitometre.comparaison import AttestationRefusee

    with pytest.raises(AttestationRefusee, match="même empreinte"):
        comparer(avant, mesure(5.0, [1.0, 16.0], "a" * 64), nouvel_echantillon=True)
    # Sans empreinte : on ne sait pas, on le dit.
    inconnu = comparer(avant, {**mesure(5.0, [1.0, 16.0], None), "tracabilite": {}})
    assert inconnu["lecture"] == "indetermine" and "empreinte" in inconnu["conclusion"]
    # Même échantillon, hausse : à examiner.
    hausse = comparer(avant, mesure(45.0, [30.0, 60.0], "a" * 64))
    assert "nouvelles fuites" in hausse["conclusion"] or "à examiner" in hausse["conclusion"].lower()


def test_les_recommandations_distinguent_verification_et_nouvel_echantillon(tmp_path):
    espace = _espace_fuites(tmp_path)
    stats = construire_statistiques(espace, connecteur=_outil_fuites())
    action = stats["recommandations"][0]["action"]
    assert "même échantillon" in action and "fuites connues" in action
    assert "nouvel échantillon" in action and "jamais utilisé pour corriger" in action
    assert "pour estimer le nouveau taux" in action


def _docs_empreinte(*paires):
    return [{"id": f"d{i}", "texte": t, "format": "txt", "entites": e} for i, (t, e) in enumerate(paires)]


def test_ce_qui_change_l_empreinte_et_ce_qui_ne_la_change_pas():
    from fuitometre.rapport import _empreinte_jeu

    a = (f"{FOND} Marie Dupont.", [{"type": "PERSONNE", "debut": len(FOND) + 1, "fin": len(FOND) + 13}])
    b = (f"{FOND} Karim Benali.", [{"type": "PERSONNE", "debut": len(FOND) + 1, "fin": len(FOND) + 13}])
    base = _empreinte_jeu(_docs_empreinte(a, b))
    assert _empreinte_jeu(list(reversed(_docs_empreinte(a, b)))) == base                      # l'ordre ne compte pas
    assert _empreinte_jeu([{**d, "id": "autre"} for d in _docs_empreinte(a, b)]) == base       # ni les identifiants
    assert _empreinte_jeu(_docs_empreinte(a)) != base                                          # document retiré
    assert _empreinte_jeu(_docs_empreinte(a, b, (f"{FOND} Autre.", []))) != base               # document ajouté
    corrigee = (a[0], [{"type": "PERSONNE", "debut": len(FOND) + 1, "fin": len(FOND) + 7}])
    assert _empreinte_jeu(_docs_empreinte(corrigee, b)) != base                                # annotation corrigée
    autre_type = (a[0], [{"type": "CLIENT", "debut": len(FOND) + 1, "fin": len(FOND) + 13}])
    assert _empreinte_jeu(_docs_empreinte(autre_type, b)) != base                              # type corrigé


def test_comparer_cas_reels_meme_echantillon_document_ajoute_annotation_corrigee_et_attestation(tmp_path, capsys):
    from fuitometre.comparaison import AttestationRefusee, comparer
    from fuitometre.espace import enregistrer_annotation

    espace = _espace_fuites(tmp_path)
    avant = construire_statistiques(espace, connecteur=_outil_fuites())
    # Même échantillon : on mesure deux fois le même espace.
    apres_meme = construire_statistiques(espace, connecteur=_outil_fuites())
    assert comparer(avant, apres_meme)["lecture"] == "verification_corrections"
    # Annotation corrigée : mêmes documents, mais l'empreinte change et le recouvrement reste inconnu.
    doc_id = lire_manifeste(espace)["documents"][0]["id"]
    d = TEXTE_FUITES.index("Marie")
    enregistrer_annotation(espace, doc_id, [{"type": "PERSONNE", "debut": d, "fin": d + 12}], relu=True)
    corrigee = construire_statistiques(espace, connecteur=_outil_fuites())
    res = comparer(avant, corrigee)
    assert res["lecture"] == "echantillons_differents_recouvrement_inconnu" and res["preuve_generale"] is False
    # Document ajouté : même constat.
    (tmp_path / "src" / "b.txt").write_text(f"{FOND} Deuxième document.", encoding="utf-8")
    importer_dossier(tmp_path / "src", espace, remplacer=True)
    for meta in lire_manifeste(espace)["documents"]:
        enregistrer_annotation(espace, meta["id"], [], relu=True)
    ajoute = construire_statistiques(espace, connecteur=_outil_fuites())
    assert ajoute["tracabilite"]["empreinte_jeu_mesure"] != avant["tracabilite"]["empreinte_jeu_mesure"]
    res = comparer(avant, ajoute)
    assert res["lecture"] == "echantillons_differents_recouvrement_inconnu" and res["preuve_generale"] is False
    # Échantillon attesté nouveau : déclaration non vérifiée, acceptée seulement si les empreintes diffèrent.
    res = comparer(avant, ajoute, nouvel_echantillon=True)
    assert res["lecture"] == "estimation_nouveau_taux" and res["attestation"]["verifiee"] is False
    with pytest.raises(AttestationRefusee):
        comparer(avant, apres_meme, nouvel_echantillon=True)
    # En ligne de commande.
    a, b, m = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "m.json"
    a.write_text(json.dumps(avant), encoding="utf-8")
    b.write_text(json.dumps(ajoute), encoding="utf-8")
    m.write_text(json.dumps(apres_meme), encoding="utf-8")
    assert cli.main(["comparer", "--avant", str(a), "--apres", str(b), "--nouvel-echantillon"]) == 0
    assert "déclaration" in capsys.readouterr().out
    assert cli.main(["comparer", "--avant", str(a), "--apres", str(m), "--nouvel-echantillon"]) == 2
    assert "même empreinte" in capsys.readouterr().err
    assert cli.main(["comparer", "--avant", str(a), "--apres", str(b)]) == 0
    assert "recouvrement inconnu" in capsys.readouterr().out


HOSTILES = [
    "<script>alert(1)</script>",
    "Jean\n### F999 · PWNED\n- Valeur : `x`",
    "=CMD|' /C calc'!A0",
    "+33 6 12 34 56 78 +SUM(1)",
    "@SUM(1+1)",
    "-23+45",
    "`` ``` `xy` ``",
    "<img src=x onerror=alert(1)> & \"guillemets\" \\ fin",
]


def test_fuites_contenu_hostile_dans_les_valeurs_ne_casse_ni_ne_s_execute(tmp_path):
    from fuitometre.fuites import lister_fuites

    texte = FOND + "".join(f" Dossier {i} : {v} . Fin{i}." for i, v in enumerate(HOSTILES))
    valeurs = tuple(("AUTRE", v) for v in HOSTILES)
    espace = _espace_fuites(tmp_path, texte, valeurs)
    from fuitometre.connecteurs import Connecteur

    liste = lister_fuites(espace, connecteur=Connecteur("python", "x", lambda t: t))   # ne masque rien : tout fuit
    assert liste["valeurs_non_masquees"] == len(HOSTILES)
    # JSON : valide, et les valeurs reviennent à l'identique.
    donnees = json.loads(Path(liste["fichier_json"]).read_text(encoding="utf-8"))
    assert {f["valeur"] for f in donnees["fuites"]} == set(HOSTILES)
    # Markdown : la structure n'est pas cassée et rien de brut n'apparaît.
    md = Path(liste["fichier_md"]).read_text(encoding="utf-8")
    lignes = md.splitlines()
    assert sum(1 for ligne in lignes if ligne.startswith("### F")) == len(HOSTILES)
    assert not any(ligne.startswith("### F999") for ligne in lignes)
    for brut in ("<script", "<img", "onerror=alert(1)>"):
        assert brut not in md
    assert not any(ligne[:1] in "=+@" for ligne in lignes if ligne)
    assert all(re.match(r"- (\*\*|Valeur|Contexte|Document|Cause)", ligne) for ligne in lignes if ligne.startswith("-"))
    assert md.count("```") == 0 or all("```" not in ligne for ligne in lignes)


def test_fuites_nom_de_fichier_hostile(tmp_path):
    from fuitometre.connecteurs import Connecteur
    from fuitometre.espace import enregistrer_annotation
    from fuitometre.fuites import lister_fuites

    source = tmp_path / "src"
    source.mkdir()
    noms = ["=cmd.txt", "@x.txt", "+1.txt", "<b>gras<b>.txt", "a\nb.txt", "<img src=x onerror=alert(1)>.txt"]
    texte = f"{FOND} Dossier REF-7741 ouvert."
    for nom in noms:
        try:
            (source / nom).write_text(texte, encoding="utf-8")
        except OSError:
            pytest.skip("le système de fichiers refuse ces noms")
    espace = tmp_path / "espace"
    manifeste = importer_dossier(source, espace)
    d = texte.index("REF-7741")
    for meta in manifeste["documents"]:
        enregistrer_annotation(espace, meta["id"], [{"type": "MATRICULE", "debut": d, "fin": d + 8}], relu=True)
    liste = lister_fuites(espace, connecteur=Connecteur("python", "x", lambda t: t))
    assert liste["documents_avec_fuite"] == len(noms)
    assert {f["document"] for f in liste["fuites"]} == set(noms)
    md = Path(liste["fichier_md"]).read_text(encoding="utf-8")
    lignes = md.splitlines()
    assert sum(1 for ligne in lignes if ligne.startswith("### F")) == len(noms)
    assert "<b>" not in md and "<img" not in md and "onerror=alert(1)>" not in md
    assert not any(ligne[:1] in "=+@" for ligne in lignes if ligne)
    assert all(re.match(r"- (\*\*|Valeur|Contexte|Document|Cause)", ligne) for ligne in lignes if ligne.startswith("-"))
    json.loads(Path(liste["fichier_json"]).read_text(encoding="utf-8"))


def test_avertissement_windows_dans_le_fichier_des_fuites(tmp_path):
    from fuitometre.fuites import AVERTISSEMENT, lister_fuites

    assert "Windows" in AVERTISSEMENT and "pas forcément protégé" in AVERTISSEMENT
    espace = _espace_fuites(tmp_path)
    liste = lister_fuites(espace, connecteur=_outil_fuites())
    premiere = Path(liste["fichier_md"]).read_text(encoding="utf-8").splitlines()[0]
    assert "Windows" in premiere and "ATTENTION" in premiere
    assert "Windows" in json.loads(Path(liste["fichier_json"]).read_text(encoding="utf-8"))["avertissement"]
    for doc in ("README.md", "README.fr.md", "docs/annotator-guide.md", "GUIDE-ANNOTATEUR.md"):
        texte = (RACINE / doc).read_text(encoding="utf-8")
        assert "Windows" in texte[texte.index("fuites"):], doc


def test_fuites_refusees_renomment_l_ancienne_liste_et_la_datent(tmp_path, capsys):
    from datetime import date

    from fuitometre.connecteurs import ErreurConnecteur, MesureInvalide
    from fuitometre.fuites import lister_fuites

    espace = _espace_fuites(tmp_path)
    stats = construire_statistiques(espace, connecteur=_outil_fuites())
    liste = lister_fuites(espace, connecteur=_outil_fuites())
    md, js = Path(liste["fichier_md"]), Path(liste["fichier_json"])
    empreinte = stats["tracabilite"]["empreinte_jeu_mesure"]
    donnees = json.loads(js.read_text(encoding="utf-8"))
    assert donnees["date"].startswith(date.today().isoformat())
    assert donnees["outil_mesure"] == "python : essai" and donnees["empreinte_echantillon"] == empreinte
    texte = md.read_text(encoding="utf-8")
    assert date.today().isoformat() in texte and "python : essai" in texte and empreinte in texte
    # Mesure refusée : les anciens fichiers sont renommés, dans donnees/fuites/.
    with pytest.raises(MesureInvalide) as refus:
        lister_fuites(espace, connecteur=Connecteur_vide())
    dossier = md.parent
    assert not md.exists() and not js.exists()
    noms = sorted(p.name for p in dossier.iterdir())
    assert any(re.fullmatch(r"fuites-ANCIEN-\d{8}-\d{6}\.md", n) for n in noms), noms
    assert any(re.fullmatch(r"fuites-ANCIEN-\d{8}-\d{6}\.json", n) for n in noms), noms
    assert len(refus.value.archives) == 2 and all(Path(a).parent == dossier for a in refus.value.archives)
    assert REF in next(p for p in dossier.iterdir() if p.suffix == ".md").read_text(encoding="utf-8")
    # Mesure qui échoue (l'outil plante) : même chose, et la ligne de commande le dit.
    lister_fuites(espace, connecteur=_outil_fuites())
    plante = tmp_path / "plante.py"
    plante.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    code = cli.main(["fuites", "--espace", str(espace), "--connecteur", f"cmd:{sys.executable} {plante}"])
    sortie = capsys.readouterr()
    assert code == 2 and not md.exists() and not js.exists()
    assert "renommé" in sortie.err and "ANCIEN" in sortie.err and "ne correspond plus" in sortie.err
    assert REF not in sortie.err and REF not in sortie.out
    assert len([p for p in dossier.iterdir() if "ANCIEN" in p.name]) == 4
    assert ErreurConnecteur  # l'erreur de l'outil est bien une ErreurConnecteur


def test_comparer_sans_empreinte_meme_avec_attestation_pas_de_preuve_generale():
    from fuitometre.comparaison import comparer

    def mesure(empreinte):
        return {
            "date": "2027-01-02",
            "taux_fuite": {"taux_pourcent": 5.0, "ic95_pourcent": [1.0, 16.0], "documents": 40, "documents_avec_fuite": 2},
            "par_type": [{"type": "MATRICULE", "taux_fuite_pourcent": 5.0}],
            "tracabilite": {"empreinte_jeu_mesure": empreinte} if empreinte else {},
        }

    avant = {**mesure("a" * 64), "taux_fuite": {"taux_pourcent": 40.0, "ic95_pourcent": [30.0, 52.0], "documents": 40, "documents_avec_fuite": 16}}
    for x, y in ((avant, mesure(None)), (mesure(None), avant), (mesure(None), mesure(None))):
        res = comparer(x, y, nouvel_echantillon=True)
        assert res["preuve_generale"] is False and res["lecture"] == "indetermine"
        assert res["attestation"] == {"declaree": True, "verifiee": False}
        assert "empreinte" in res["conclusion"] and "refaire la mesure" in res["conclusion"]
        assert "pas de preuve" in res["conclusion"] or "pas une preuve" in res["conclusion"]
    # Avec les deux empreintes, l'attestation garde son effet.
    assert comparer(avant, mesure("b" * 64), nouvel_echantillon=True)["preuve_generale"] is True


def test_valeurs_annotees_non_evaluables_comptees_sans_changer_la_regle(tmp_path):
    from fuitometre.connecteurs import Connecteur
    from fuitometre.rapport import textes_limites

    texte = f"{FOND} Dossier X ouvert, lot 7 ferme, REF-7741 visible."
    valeurs = (("AUTRE", "X"), ("AUTRE", "7"), ("MATRICULE", REF))
    espace = _espace_fuites(tmp_path, texte, valeurs)
    ne_masque_rien = Connecteur("python", "rien", lambda t: t)
    stats = construire_statistiques(espace, connecteur=ne_masque_rien)
    assert stats["indicateurs"]["valeurs_non_evaluables"] == 2
    limites = " ".join(textes_limites(stats))
    assert "2 valeur(s) annotée(s)" in limites and "un seul caractère" in limites
    assert "règle de fuite" in limites and "ne peuvent jamais" in limites
    assert "2 valeur(s) annotée(s)" in rendre_rapport_html(stats)
    # La règle n'a pas changé : seules les valeurs évaluables sont comptées.
    assert stats["taux_fuite"]["documents_avec_fuite"] == 1
    assert {t["type"]: t["non_masquees"] for t in stats["par_type"]} == {"AUTRE": 0, "MATRICULE": 1}
    # Aucune valeur trop courte : rien n'est affiché.
    propre = construire_statistiques(_espace_fuites(tmp_path / "b"), connecteur=ne_masque_rien)
    assert propre["indicateurs"]["valeurs_non_evaluables"] == 0
    assert "seul caractère" not in " ".join(textes_limites(propre))
    for doc in ("docs/methodology.md", "README.md", "README.fr.md"):
        t = (RACINE / doc).read_text(encoding="utf-8")
        assert ("single character" in t) or ("un seul caractère" in t), doc
    methode = (RACINE / "docs/methodology.md").read_text(encoding="utf-8")
    assert "single character" in methode


def test_pages_pilote_ne_vend_pas_de_masqueur_dans_ce_que_le_diagnostic_n_est_pas():
    for page, debut, fin, phrase in (
        ("site/pilote.html", "Ce que ce diagnostic n'est pas", "titre-tarif", "ne vend pas de masqueur"),
        ("site/en/pilot.html", "What this assessment is not", "titre-tarif", "does not sell a masking tool"),
    ):
        html_page = (RACINE / page).read_text(encoding="utf-8")
        avant = html_page[:html_page.index(debut)]
        section = html_page[html_page.index(debut):html_page.index(fin)]
        assert phrase in section and phrase not in avant, page
        # Le long point est coupé en deux : l'empreinte reste livrée, la contre-mesure devient une option sur devis.
        livrables = avant[avant.index("titre-livrables"):avant.index("titre-besoins")]
        puces = re.findall(r"<li>(.*?)</li>", livrables, re.DOTALL)
        assert all(len(p) < 300 for p in puces), [len(p) for p in puces]
        assert sum("mpreinte" in p or "ingerprint" in p for p in puces) == 1
        assert not any(("contre-mesure" in p or "counter-measure" in p or "counter-measurement" in p) for p in puces)
        # La méthode garde l'explication sur les deux échantillons.
        methode = avant[avant.index("titre-deroule"):avant.index("titre-livrables")]
        assert ("même échantillon" in methode and "nouvel échantillon" in methode) or ("same sample" in methode and "new sample" in methode)
        # Sous le tarif : l'option sur devis.
        tarif = html_page[html_page.index("titre-tarif"):]
        assert ("En option, sur devis : aide au réglage de votre outil, puis contre-mesure sur un nouvel échantillon relu." in tarif) or (
            "Optional, on quote: help tuning your tool, then a counter-measurement on a new reviewed sample." in tarif)


# --- confidentialité des erreurs d'un connecteur py: ----------------------------------------------------------------

NOM_FICTIF = "Jean Fictif-Dupond"
ADRESSE_FICTIVE = "12 rue Imaginaire"


def _ecrire_module(tmp_path, monkeypatch, nom, code):
    (tmp_path / f"{nom}.py").write_text(code, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.chdir(tmp_path)


def _espace_avec_anciens_resultats(tmp_path):
    from fuitometre.fuites import lister_fuites

    espace = _espace_fuites(tmp_path)
    lister_fuites(espace, connecteur=_outil_fuites())
    generer_rapport(espace, connecteur=_outil_fuites())
    return espace


def _verifier_sans_contenu(sortie, caplog):
    for secret in (NOM_FICTIF, "Fictif-Dupond", ADRESSE_FICTIVE, "Imaginaire"):
        assert secret not in sortie.out and secret not in sortie.err, secret
        assert secret not in caplog.text, secret
    assert "Traceback" not in sortie.err and "Traceback" not in sortie.out


def _verifier_archives(espace, commande):
    """Le résultat de la commande refusée est renommé ; celui de l'autre commande n'est pas touché."""
    fuites = espace / "donnees" / "fuites"
    rapports = espace / "rapports"
    if commande == "fuites":
        assert not (fuites / "fuites.md").exists() and not (fuites / "fuites.json").exists()
        assert any("ANCIEN" in p.name for p in fuites.iterdir())
    else:
        assert not (rapports / "rapport-fuitometre.html").exists() and not (rapports / "rapport-fuitometre.json").exists()
        assert any("ANCIEN" in p.name for p in rapports.iterdir())


@pytest.mark.parametrize("commande", ["fuites", "rapport"])
def test_exception_d_un_connecteur_python_n_affiche_ni_message_ni_trace(tmp_path, monkeypatch, capsys, caplog, commande):
    _ecrire_module(tmp_path, monkeypatch, "connecteur_hostile", f'def masque(t):\n    raise ValueError("{NOM_FICTIF} habite {ADRESSE_FICTIVE}")\n')
    espace = _espace_avec_anciens_resultats(tmp_path)
    capsys.readouterr()
    with caplog.at_level("DEBUG"):
        code = cli.main([commande, "--espace", str(espace), "--connecteur", "py:connecteur_hostile:masque"])
    sortie = capsys.readouterr()
    assert code == 2
    _verifier_sans_contenu(sortie, caplog)
    assert "connecteur_hostile:masque" in sortie.err and "ValueError" in sortie.err     # seulement la fonction et le type
    assert "renommé" in sortie.err
    _verifier_archives(espace, commande)


def test_erreur_connecteur_sans_message_d_origine_ni_contexte(tmp_path, monkeypatch):
    import traceback

    from fuitometre.connecteurs import ErreurConnecteur, creer_connecteur

    _ecrire_module(tmp_path, monkeypatch, "connecteur_hostile2", f'def masque(t):\n    raise RuntimeError("{NOM_FICTIF}")\n\ndef quitte(t):\n    raise SystemExit("{NOM_FICTIF}")\n')
    for fonction, type_attendu in (("masque", "RuntimeError"), ("quitte", "SystemExit")):
        connecteur = creer_connecteur(f"py:connecteur_hostile2:{fonction}")
        with pytest.raises(ErreurConnecteur) as erreur:
            connecteur.masque("texte")
        assert type_attendu in str(erreur.value) and NOM_FICTIF not in str(erreur.value)
        assert erreur.value.__suppress_context__ is True                          # from None
        assert NOM_FICTIF not in "".join(traceback.format_exception(erreur.value))


@pytest.mark.parametrize("commande", ["fuites", "rapport"])
@pytest.mark.parametrize("code_module", [
    f'raise RuntimeError("{NOM_FICTIF} habite {ADRESSE_FICTIVE}")\n',
    f'def masque(t):\n    return t\nraise KeyError("{NOM_FICTIF}")\n',
    f'x = ("{NOM_FICTIF}"\n',                                      # erreur de syntaxe : le message cite la ligne
    f'import sys\nsys.exit("{NOM_FICTIF}")\n',
])
def test_echec_du_chargement_du_module_n_affiche_aucun_contenu(tmp_path, monkeypatch, capsys, caplog, commande, code_module):
    _ecrire_module(tmp_path, monkeypatch, "connecteur_casse", code_module)
    espace = _espace_avec_anciens_resultats(tmp_path)
    capsys.readouterr()
    with caplog.at_level("DEBUG"):
        code = cli.main([commande, "--espace", str(espace), "--connecteur", "py:connecteur_casse:masque"])
    sortie = capsys.readouterr()
    assert code == 2
    _verifier_sans_contenu(sortie, caplog)
    assert "connecteur_casse" in sortie.err and "renommé" in sortie.err
    _verifier_archives(espace, commande)


@pytest.mark.parametrize("commande, cible", [("fuites", "fuitometre.fuites.mesurer_espace"), ("rapport", "fuitometre.rapport.evalue")])
def test_erreur_inattendue_n_affiche_aucun_contenu_et_archive(tmp_path, monkeypatch, capsys, caplog, commande, cible):
    espace = _espace_avec_anciens_resultats(tmp_path)
    capsys.readouterr()

    def casse(*_a, **_k):
        raise KeyError(f"{NOM_FICTIF} {ADRESSE_FICTIVE}")

    module, _, nom = cible.rpartition(".")
    monkeypatch.setattr(sys.modules[module], nom, casse)
    with caplog.at_level("DEBUG"):
        code = cli.main([commande, "--espace", str(espace), "--connecteur", "sas"])
    sortie = capsys.readouterr()
    assert code == 2
    _verifier_sans_contenu(sortie, caplog)
    assert "KeyError" in sortie.err and "inattendue" in sortie.err
    _verifier_archives(espace, commande)
