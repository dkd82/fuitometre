"""PDF version of the aggregated report, with a signature block.

The PDF is built from the same aggregates as the HTML report: it contains no
real value, no document identifier and no file name. It requires the optional
``reportlab`` dependency (``pip install "fuitometre[pdf]"``) and uses only the
standard PDF fonts, so no font file is needed on the machine.

Example:
    >>> from fuitometre.rapport_pdf import ecrire_rapport_pdf
    >>> ecrire_rapport_pdf(stats, "rapport-fuitometre.pdf")
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from .espace import creer_dossier_prive, proteger_fichier


class PdfIndisponible(RuntimeError):
    """Raised when the optional ``reportlab`` dependency is not installed."""


def verifier_disponible() -> None:
    """Check that PDF generation is possible.

    Raises:
        PdfIndisponible: If ``reportlab`` cannot be imported.
    """
    try:
        import reportlab  # noqa: F401
    except ImportError as e:
        raise PdfIndisponible(
            'La génération PDF demande reportlab : pip install "fuitometre[pdf]"'
        ) from e


def _t(valeur: object) -> str:
    """Make a value safe for standard PDF fonts and ReportLab markup."""
    texte = str(valeur).replace("\u202f", " ").replace("\u00a0", " ")
    return escape(texte)


def _pc(valeur: float | None) -> str:
    """Format a percentage with one decimal, French style."""
    return "sans objet" if valeur is None else f"{valeur:.1f} %".replace(".", ",")


def _ic(ic: list[float]) -> str:
    """Format a confidence interval."""
    return f"{ic[0]:.1f} % à {ic[1]:.1f} %".replace(".", ",")


def ecrire_rapport_pdf(stats: dict, chemin: str | Path) -> str:
    """Write the PDF report.

    Arguments:
        stats: Dictionary returned by ``construire_statistiques``.
        chemin: Destination file.

    Returns:
        Path of the written file.

    Raises:
        PdfIndisponible: If ``reportlab`` is not installed.
    """
    verifier_disponible()
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    from .rapport import est_sas, textes_limites

    nuit = colors.HexColor("#12302d")
    vert = colors.HexColor("#0b6b57")
    ambre = colors.HexColor("#ffc247")
    doux = colors.HexColor("#54635f")
    trait = colors.HexColor("#cfd8d5")
    base = getSampleStyleSheet()["Normal"]
    st = {
        "marque": ParagraphStyle("m", parent=base, fontName="Helvetica-Bold", fontSize=9, textColor=vert),
        "titre": ParagraphStyle("t", parent=base, fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=nuit),
        "sous": ParagraphStyle("s", parent=base, fontSize=9.5, textColor=doux, spaceAfter=6),
        "h2": ParagraphStyle("h", parent=base, fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=nuit, spaceBefore=12, spaceAfter=5),
        "corps": ParagraphStyle("c", parent=base, fontSize=9, leading=12),
        "puce": ParagraphStyle("p", parent=base, fontSize=9, leading=12, leftIndent=11, firstLineIndent=-9, spaceAfter=3),
        "cell": ParagraphStyle("ce", parent=base, fontSize=8.5, leading=10.5),
        "cellg": ParagraphStyle("cg", parent=base, fontName="Helvetica-Bold", fontSize=8.5, leading=10.5, textColor=doux),
        "gros": ParagraphStyle("g", parent=base, fontName="Helvetica-Bold", fontSize=34, leading=38, textColor=ambre),
        "bloc": ParagraphStyle("b", parent=base, fontSize=9, leading=12, textColor=colors.HexColor("#d9ebe6")),
        "mono": ParagraphStyle("mo", parent=base, fontName="Courier", fontSize=7.5, leading=9.5),
    }

    def tableau(entetes: list[str], lignes: list[list[str]], largeurs: list[float]) -> Table:
        """Build a styled table; the first column is left-aligned."""
        donnees = [[Paragraph(_t(e), st["cellg"]) for e in entetes]]
        donnees += [[Paragraph(_t(c), st["cell"]) for c in ligne] for ligne in lignes]
        tab = Table(donnees, colWidths=largeurs, repeatRows=1)
        tab.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, trait),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return tab

    def pied(canvas, doc) -> None:
        """Draw the footer on each page."""
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(doux)
        canvas.drawString(18 * mm, 10 * mm, "Fuitomètre : la fuite ne se suppose pas, elle se mesure. Document agrégé, sans valeur réelle.")
        canvas.drawRightString(192 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    t = stats["taux_fuite"]
    d = stats["documents"]
    ind = stats["indicateurs"]
    trace = stats["tracabilite"]
    largeur = 174 * mm
    el: list = [
        Paragraph("FUITOMÈTRE", st["marque"]),
        Paragraph(_t(stats["titre"]), st["titre"]),
        Paragraph(_t(f"Rapport destiné à la {stats['destinataires']}, le {stats['date']}"), st["sous"]),
    ]
    if stats.get("fictif"):
        el.append(Paragraph("<b>Exemple fictif.</b> Ce rapport ne mesure aucun document réel.", st["corps"]))
    if stats["partiel"]:
        el.append(Paragraph("<b>Rapport partiel.</b> Les documents non relus sont exclus du calcul.", st["corps"]))
    bloc = Table([[
        Paragraph(_t(_pc(t["taux_pourcent"])), st["gros"]),
        Paragraph(_t(
            f"des documents analysés conservent au moins un fragment de donnée annotée après masquage "
            f"({t['documents_avec_fuite']} sur {t['documents']}).<br/>"
            f"Intervalle de confiance à 95 % ({t['methode_intervalle']}) : {_ic(t['ic95_pourcent'])}."
        ).replace("&lt;br/&gt;", "<br/>"), st["bloc"]),
    ]], colWidths=[52 * mm, largeur - 52 * mm])
    bloc.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), nuit),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
    ]))
    el += [Spacer(1, 6), bloc]

    formats = ", ".join(f"{k} : {v}" for k, v in d["formats"].items()) or "aucun"
    el.append(Paragraph("Périmètre", st["h2"]))
    el.append(tableau(["Élément", "Valeur"], [
        ["Documents analysés", str(t["documents"])],
        ["Documents importés", str(d["importes"])],
        ["Formats importés", formats],
        ["PDF scannés exclus", str(d["scannes_exclus"])],
        ["Pack et détection", f"{stats['pack']} : {stats['mode_detection']}"],
    ], [70 * mm, largeur - 70 * mm]))

    el.append(Paragraph("Résultats par type de donnée", st["h2"]))
    lignes = [
        [x["type"].lower().replace("_", " "), str(x["presentes"]), str(x["non_masquees"]), _pc(x["taux_protection_pourcent"])]
        for x in stats["par_type"]
    ] or [["Aucune donnée annotée", "", "", ""]]
    el.append(tableau(["Type", "Présentes", "Non masquées", "Protégées"], lignes, [64 * mm, 36 * mm, 38 * mm, 36 * mm]))

    el.append(Paragraph("Résultats par format de fichier", st["h2"]))
    lignes = [
        [x["format"], str(x["documents"]), str(x["avec_fuite"]), _pc(x["taux_fuite_pourcent"]), _ic(x["ic95_pourcent"])]
        for x in stats["par_format"]
    ] or [["Aucun document analysé", "", "", "", ""]]
    el.append(tableau(["Format", "Documents", "Avec fuite", "Taux", "IC 95 %"], lignes,
                      [34 * mm, 30 * mm, 30 * mm, 30 * mm, 50 * mm]))

    el.append(Paragraph("Indicateurs complémentaires", st["h2"]))
    lignes_ind = [
        ["Données annotées présentes", str(ind["donnees_presentes"])],
        ["Données non masquées", f"{ind['donnees_non_masquees']} ({_pc(ind['taux_donnees_non_masquees_pourcent'])})"],
    ]
    if est_sas(stats):
        lignes_ind += [
            ["Masquages inutiles", f"{ind['masquages_inutiles']} sur {ind['jetons_produits']} jetons ({_pc(ind['taux_masquages_inutiles_pourcent'])})"],
            ["Restaurations exactes", f"{ind['restaurations_exactes']} ({_pc(ind['taux_restauration_exacte_pourcent'])})"],
            ["Documents bloqués par le contrôle", str(ind["documents_bloques"])],
            ["Documents avec au moins une alerte", str(ind["documents_avec_alerte"])],
        ]
    el.append(tableau(["Indicateur", "Valeur"], lignes_ind, [90 * mm, largeur - 90 * mm]))

    accords = (stats.get("annotation") or {}).get("accords") or []
    if accords:
        el.append(Paragraph("Accord entre annotateurs", st["h2"]))
        lignes_accord = []
        for a in accords:
            kappa = "sans objet" if a["kappa"] is None else f"{a['kappa']:.2f}".replace(".", ",")
            f1 = a["entites"]["f1_recouvrement"]
            lignes_accord.append([
                f"{a['annotateurs'][0]} et {a['annotateurs'][1]}", str(a["documents_compares"]),
                f"{kappa} ({a['interpretation']})", "sans objet" if f1 is None else _pc(100 * f1),
            ])
        el.append(tableau(["Annotateurs", "Documents", "Kappa", "F1 entités"], lignes_accord,
                          [50 * mm, 30 * mm, 56 * mm, 38 * mm]))

    el.append(Paragraph("Recommandations", st["h2"]))
    for r in stats["recommandations"]:
        el.append(Paragraph(_t(f"• Priorité {r['priorite']}. {r['sujet']}. {r['action']}"), st["puce"]))

    el.append(Paragraph("Limites", st["h2"]))
    for texte in textes_limites(stats):
        el.append(Paragraph(_t(f"• {texte}"), st["puce"]))

    el.append(Paragraph("Traçabilité", st["h2"]))
    el.append(Paragraph(_t(
        f"Version de l'outil : {trace['version_outil']}. Empreinte {trace['empreinte_algorithme']} du jeu mesuré "
        "(identique si le même échantillon relu est mesuré à nouveau ; ne révèle aucun contenu) :"
    ), st["corps"]))
    el.append(Paragraph(_t(trace["empreinte_jeu_mesure"]), st["mono"]))

    signatures = Table([
        [Paragraph("Établi par", st["cellg"]), Paragraph("Validé par le DPO", st["cellg"])],
        [Paragraph("Nom, date, signature :<br/><br/><br/>", st["cell"]), Paragraph("Nom, date, signature :<br/><br/><br/>", st["cell"])],
    ], colWidths=[largeur / 2, largeur / 2])
    signatures.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, trait),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, trait),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    el.append(Spacer(1, 10))
    el.append(KeepTogether([Paragraph("Validation", st["h2"]), signatures]))

    destination = Path(chemin)
    creer_dossier_prive(destination.parent)
    SimpleDocTemplate(
        str(destination), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=18 * mm,
        title=stats["titre"], author="Fuitomètre", subject=stats["sous_titre"],
    ).build(el, onFirstPage=pied, onLaterPages=pied)
    proteger_fichier(destination)
    return str(destination)
