"""Generation of strictly fictitious documents for the demo and the tests.

The produced files contain invented identities and contact details (``.test``
domains, example addresses) and are used only to check the complete workflow
without ever handling real data.
"""
from __future__ import annotations

import shutil
import zipfile
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape


def pdf_avec_texte(lignes: list[str]) -> bytes:
    """Build a small valid text PDF, without external dependency.

    Arguments:
        lignes: Lines of text to write on a single page.

    Returns:
        Binary content of the PDF file.
    """
    contenu = ["BT", "/F1 12 Tf", "72 760 Td", "16 TL"]
    for ligne in lignes:
        propre = ligne.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        contenu.append(f"({propre}) Tj")
        contenu.append("T*")
    contenu.append("ET")
    flux = "\n".join(contenu).encode("cp1252", errors="replace")
    objets = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(flux)).encode() + b" >>\nstream\n" + flux + b"\nendstream",
    ]
    sortie = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for numero, corps in enumerate(objets, start=1):
        offsets.append(len(sortie))
        sortie += f"{numero} 0 obj\n".encode() + corps + b"\nendobj\n"
    xref = len(sortie)
    sortie += f"xref\n0 {len(objets) + 1}\n".encode()
    sortie += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        sortie += f"{offset:010d} 00000 n \n".encode()
    sortie += (
        f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(sortie)


def pdf_sans_texte() -> bytes:
    """Build a single-page blank PDF, without any extractable text.

    Returns:
        Binary content of a PDF intended to be flagged as probably scanned.
    """
    objets = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length 0 >>\nstream\n\nendstream",
    ]
    sortie = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for numero, corps in enumerate(objets, start=1):
        offsets.append(len(sortie))
        sortie += f"{numero} 0 obj\n".encode() + corps + b"\nendobj\n"
    xref = len(sortie)
    sortie += f"xref\n0 {len(objets) + 1}\n".encode()
    sortie += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        sortie += f"{offset:010d} 00000 n \n".encode()
    sortie += (
        f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(sortie)


def document_docx(paragraphes: list[str], tableau: list[list[str]]) -> bytes:
    """Assemble a minimal DOCX readable by Word and by the local extractor.

    Arguments:
        paragraphes: Paragraphs written before the table.
        tableau: Rows of the table, each made of its cells.

    Returns:
        Binary content of the DOCX archive.
    """

    def para(texte: str) -> str:
        """Turn a text into a WordprocessingML paragraph."""
        return f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(texte)}</w:t></w:r></w:p>"

    corps = "".join(para(p) for p in paragraphes)
    lignes = []
    for ligne in tableau:
        cellules = "".join(f"<w:tc>{para(cellule)}</w:tc>" for cellule in ligne)
        lignes.append(f"<w:tr>{cellules}</w:tr>")
    corps += f"<w:tbl>{''.join(lignes)}</w:tbl>"
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{corps}</w:body></w:document>"
    )
    tampon = BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        ))
        archive.writestr("_rels/.rels", (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>'
        ))
        archive.writestr("word/document.xml", xml)
    return tampon.getvalue()


def email_fictif() -> bytes:
    """Build a fictitious EML e-mail in plain text and in HTML.

    Returns:
        Complete MIME message with headers, text body and HTML alternative.
    """
    msg = EmailMessage()
    msg["From"] = "Camille Durand <camille.durand@exemple.test>"
    msg["To"] = "Service RH <rh@exemple.test>"
    msg["Cc"] = "Noah Petit <noah.petit@exemple.test>"
    msg["Subject"] = "Dossier fictif de Camille Durand"
    msg["Date"] = "Mon, 14 Dec 2026 09:30:00 +0100"
    msg.set_content(
        "Bonjour,\n\n"
        "Le dossier fictif de Camille Durand est prêt. Son numéro de téléphone est le 06 12 34 56 78 "
        "et son adresse est 12 rue des Exemples, 44000 Nantes.\n\n"
        "Bien cordialement,\nCamille Durand"
    )
    msg.add_alternative(
        "<html><body><p>Bonjour,</p><p>Le dossier fictif de Camille Durand est prêt. "
        "Téléphone : 06 12 34 56 78. Adresse : 12 rue des Exemples, 44000 Nantes.</p>"
        "<p>Bien cordialement,<br>Camille Durand</p></body></html>",
        subtype="html",
    )
    return msg.as_bytes()


def generer_documents_fictifs(destination: str | Path) -> Path:
    """Write a complete fictitious corpus (TXT, DOCX, text PDF, EML and scanned PDF).

    The destination folder is recreated on each call.

    Arguments:
        destination: Folder in which to write the examples.

    Returns:
        Path of the created folder.
    """
    sortie = Path(destination)
    if sortie.exists():
        shutil.rmtree(sortie)
    (sortie / "archives").mkdir(parents=True, exist_ok=True)

    (sortie / "note_rh.txt").write_text(
        "NOTE INTERNE FICTIVE\n\n"
        "La salariée fictive Camille Durand (matricule MAT-00412) prépare son entretien.\n"
        "Référence interne fictive : REF-7741.\n"
        "Courriel : camille.durand@exemple.test ; téléphone : 06 12 34 56 78.\n"
        "Adresse : 12 rue des Exemples, 44000 Nantes.\n"
        "Le dossier est suivi par le Projet Mistigri pour le client Verlaine Mécanique.\n\n"
        "Cordialement,\nNoah Petit\n",
        encoding="utf-8",
    )
    (sortie / "entretien.docx").write_bytes(document_docx(
        [
            "COMPTE RENDU D'ENTRETIEN FICTIF",
            "Collaboratrice : Camille Durand",
            "Évaluateur : Noah Petit",
            "Camille Durand demande une mobilité au 2e trimestre.",
        ],
        [
            ["Nom", "Prénom", "Courriel"],
            ["Durand", "Camille", "camille.durand@exemple.test"],
            ["Petit", "Noah", "noah.petit@exemple.test"],
        ],
    ))
    (sortie / "courrier.pdf").write_bytes(pdf_avec_texte([
        "COURRIER FICTIF - CONFIDENTIEL",
        "",
        "Madame Camille Durand",
        "12 rue des Exemples",
        "44000 Nantes",
        "",
        "Objet : dossier de mobilite fictif",
        "",
        "Nous confirmons votre rendez-vous du 15 janvier 2027.",
        "Courriel : camille.durand@exemple.test",
        "Telephone : 06 12 34 56 78",
    ]))
    (sortie / "message.eml").write_bytes(email_fictif())
    (sortie / "archives" / "avenant.txt").write_text(
        "AVENANT FICTIF\n\n"
        "Le présent avenant fictif concerne Noah Petit, joignable à noah.petit@exemple.test.\n"
        "Il prend effet le 1er février 2027.\n",
        encoding="utf-8",
    )
    (sortie / "scan_sans_texte.pdf").write_bytes(pdf_sans_texte())
    return sortie
