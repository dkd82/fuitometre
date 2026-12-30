#!/usr/bin/env python3
"""Génère le guide annotateur d'une page au format PDF (nécessite reportlab).

Le texte source est celui de ``GUIDE-ANNOTATEUR.md``, condensé pour tenir sur une
seule page A4. Le PDF produit est copié dans ``site/assets/guide-annotateur.pdf``
afin d'être proposé au téléchargement sur le site vitrine.
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "site" / "assets" / "guide-annotateur.pdf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REGULIER = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

VERT = colors.HexColor("#12302d")
VERT_CLAIR = colors.HexColor("#0b6b57")
AMBRE = colors.HexColor("#ffc247")
DOUX = colors.HexColor("#54635f")
TRAIT = colors.HexColor("#cfd8d5")
PAPIER = colors.HexColor("#f3f5f4")


def styles():
    """Déclare les polices locales et retourne les styles de paragraphe du guide.

    Retours :
        Dictionnaire des styles ReportLab utilisés par :func:`main`.
    """
    pdfmetrics.registerFont(TTFont("Fuitometre", REGULIER))
    pdfmetrics.registerFont(TTFont("Fuitometre-Bold", BOLD))
    base = getSampleStyleSheet()
    return {
        "marque": ParagraphStyle("marque", parent=base["Normal"], fontName="Fuitometre-Bold", fontSize=8, leading=10, textColor=VERT_CLAIR, spaceAfter=2),
        "titre": ParagraphStyle("titre", parent=base["Normal"], fontName="Fuitometre-Bold", fontSize=17, leading=20, textColor=VERT, spaceAfter=4),
        "intro": ParagraphStyle("intro", parent=base["Normal"], fontName="Fuitometre", fontSize=8.4, leading=10.8, textColor=colors.HexColor("#16211f"), spaceAfter=7),
        "h2": ParagraphStyle("h2", parent=base["Normal"], fontName="Fuitometre-Bold", fontSize=9.6, leading=12, textColor=VERT, spaceBefore=6, spaceAfter=3),
        "corps": ParagraphStyle("corps", parent=base["Normal"], fontName="Fuitometre", fontSize=8.1, leading=10.3, textColor=colors.HexColor("#16211f"), alignment=TA_LEFT),
        "puce": ParagraphStyle("puce", parent=base["Normal"], fontName="Fuitometre", fontSize=8.1, leading=10.3, textColor=colors.HexColor("#16211f"), leftIndent=10, firstLineIndent=-8, spaceAfter=1.6),
        "cellule": ParagraphStyle("cellule", parent=base["Normal"], fontName="Fuitometre", fontSize=7.6, leading=9.3, textColor=colors.HexColor("#16211f")),
        "cellule_gras": ParagraphStyle("cellule_gras", parent=base["Normal"], fontName="Fuitometre-Bold", fontSize=7.6, leading=9.3, textColor=VERT),
        "pied": ParagraphStyle("pied", parent=base["Normal"], fontName="Fuitometre", fontSize=7, leading=9, textColor=DOUX),
    }


def main() -> None:
    """Construit et écrit le PDF une page du guide de l'annotateur."""
    st = styles()
    doc = SimpleDocTemplate(
        str(SORTIE), pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm, bottomMargin=11 * mm,
        title="Guide de l'annotateur : Fuitomètre",
        author="Optidata Services",
        subject="Relecture et annotation des documents pour la mesure des fuites",
    )
    histoire = []
    histoire.append(Paragraph("FUITOMÈTRE : GUIDE DE L'ANNOTATEUR", st["marque"]))
    histoire.append(Paragraph("Guide de l'annotateur : une page avant de commencer", st["titre"]))
    histoire.append(Paragraph(
        "<b>Votre rôle.</b> Vous relisez des documents et marquez les données personnelles ou confidentielles qu'ils contiennent. "
        "Ces marques servent de référence pour mesurer ce que le Sas laisse passer. <b>Le Sas propose des passages, mais il peut se tromper "
        "et surtout oublier.</b> Votre relecture du texte entier est donc indispensable. Fuitomètre transforme ensuite votre travail en taux de fuite, "
        "intervalle de confiance et rapport pour la DSI et le DPO.", st["intro"]))

    histoire.append(Paragraph("Avant de commencer", st["h2"]))
    for texte in [
        "- L'outil tourne uniquement sur cette machine : aucun document n'est envoyé sur Internet.",
        "- Documents et annotations restent dans l'espace de travail local. Ne les copiez pas ailleurs.",
        "- L'export JSONL contient les textes réels : ne le transmettez pas. Seul le rapport DSI/DPO, agrégé, peut être partagé.",
        "- Travaillez uniquement dans la page locale fournie, sans ouvrir les documents par un autre moyen.",
    ]:
        histoire.append(Paragraph(texte, st["puce"]))

    histoire.append(Paragraph("Ce qu'il faut marquer", st["h2"]))
    donnees = [
        ["Type", "Exemples"],
        ["PERSONNE", "nom, prénom, nom seul, initiales, « Mme Durand », signature"],
        ["EMAIL, TELEPHONE", "adresses électroniques, numéros de téléphone"],
        ["ADRESSE, VILLE", "adresse postale, code postal et ville"],
        ["DATE_NAISSANCE", "date de naissance"],
        ["NIR, IBAN, SIRET, CARTE", "numéros administratifs, bancaires ou professionnels"],
        ["MATRICULE, PROJET, CLIENT", "identifiants internes, noms de projets ou de clients"],
        ["AUTRE", "autre donnée directement identifiante prévue par le responsable"],
    ]
    table = Table(
        [[Paragraph(c, st["cellule_gras"] if i else st["cellule"]) for c in ligne] for i, ligne in enumerate(donnees)],
        colWidths=[49 * mm, 130 * mm],
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PAPIER),
        ("TEXTCOLOR", (0, 0), (-1, 0), VERT),
        ("FONTNAME", (0, 0), (-1, 0), "Fuitometre-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, TRAIT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fbfcfc")]),
    ]))
    histoire.append(table)
    histoire.append(Spacer(1, 4))
    histoire.append(Paragraph(
        "Marquez chaque occurrence, même partielle. Ne marquez pas les mots ordinaires (« bonjour », « contrat », « service »), "
        "les dates sans lien avec une personne, ni les données indirectes (salaire, fonction, santé, motif d'absence). "
        "En cas de doute sur un mot réellement identifiant, marquez-le et signalez-le au responsable ; sur un mot ordinaire, ne le marquez pas.",
        st["corps"]))

    histoire.append(Paragraph("Déroulé sur la page locale", st["h2"]))
    for texte in [
        ("<b>1. Relire le texte brut.</b> À l'ouverture, la page affiche <b>tout le texte sans surlignage</b>. Lisez-le ligne par ligne, "
        "y compris les lignes qui ne semblent pas contenir de données. Cochez « J'ai relu tout le texte », puis cliquez sur « Continuer vers les propositions du Sas »."),
        ("<b>2. Corriger les propositions.</b> Le texte complet réapparaît avec les passages proposés : <b>Retirer</b> (cliquez sur le passage, puis « Retirer ») ; "
        "<b>Changer de type</b> (cliquez sur le passage, choisissez le type, puis « Changer le type ») ; <b>Ajouter un oubli</b> (choisissez d'abord le type dans "
        "« Type pour un ajout », sélectionnez le passage à la souris, puis « Ajouter la sélection »). En cas de chevauchement, retirez d'abord l'ancien passage."),
        ("<b>3. Confirmer et enregistrer.</b> Cochez « Je confirme avoir relu tout le texte et vérifié chaque passage », puis « Enregistrer et marquer relu ». "
        "Toute modification décoche la confirmation : relisez et reconfirmez. Un document non marqué « Relu » n'est pas compté."),
        ("<b>4. Continuer</b> jusqu'à ce que tous les documents soient relus. Les PDF signalés comme probablement scannés n'apparaissent pas : "
        "l'administrateur doit les traiter par OCR puis les réimporter."),
    ]:
        histoire.append(Paragraph(texte, st["puce"]))

    histoire.append(Paragraph("Points de vigilance", st["h2"]))
    for texte in [
        "- <b>Ne vous limitez pas aux passages surlignés</b> : un nom, un e-mail ou un numéro peut se trouver dans une phrase non proposée. C'est précisément ce que la mesure cherche à compter.",
        "- Marquez <b>toutes</b> les occurrences d'une même donnée, pas seulement la première. Vérifiez les bords : un prénom seul, un nom seul ou une adresse sur deux lignes comptent.",
        "- Ne modifiez pas le texte : la page ne le permet pas ; les positions sont enregistrées en caractères. En cas d'erreur, ne fermez pas l'onglet avant d'avoir noté le message et prévenu le responsable.",
    ]:
        histoire.append(Paragraph(texte, st["puce"]))

    histoire.append(Paragraph("À la fin", st["h2"]))
    histoire.append(Paragraph(
        "Le responsable exporte le JSONL, produit le rapport DSI/DPO, puis lance la commande de purge du README pour supprimer documents importés, "
        "annotations et exports locaux. Le rapport agrégé peut être conservé : il ne contient aucune valeur réelle.",
        st["corps"]))
    histoire.append(Spacer(1, 8))
    histoire.append(Paragraph(
        "Fuitomètre. « La fuite ne se suppose pas, elle se mesure. » Ce guide ne contient aucune donnée réelle.",
        st["pied"]))

    def pied_de_page(canvas, doc_):
        """Dessine le filet et le pied de page sur chaque page du PDF."""
        canvas.saveState()
        canvas.setStrokeColor(TRAIT)
        canvas.setLineWidth(0.5)
        canvas.line(15 * mm, 8 * mm, A4[0] - 15 * mm, 8 * mm)
        canvas.setFont("Fuitometre", 7)
        canvas.setFillColor(DOUX)
        canvas.drawString(15 * mm, 5 * mm, "Fuitomètre, Optidata Services")
        canvas.drawRightString(A4[0] - 15 * mm, 5 * mm, "Page 1")
        canvas.restoreState()

    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    doc.build(histoire, onFirstPage=pied_de_page, onLaterPages=pied_de_page)
    print("Guide PDF écrit :", SORTIE)


if __name__ == "__main__":
    main()
