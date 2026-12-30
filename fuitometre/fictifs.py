"""Génération de documents strictement fictifs pour la démo et les tests.

Les fichiers produits contiennent des identités et des coordonnées inventées
(domaines ``.test``, adresses d'exemple) et servent uniquement à vérifier le
parcours complet sans jamais manipuler de données réelles.
"""
from __future__ import annotations

import shutil
import zipfile
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape


def pdf_avec_texte(lignes: list[str]) -> bytes:
    """Construit un petit PDF texte valide, sans dépendance externe.

    Arguments :
        lignes: Lignes de texte à écrire sur une seule page.

    Retours :
        Contenu binaire du fichier PDF.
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
    """Construit un PDF d'une page blanche, sans aucun texte extractible.

    Retours :
        Contenu binaire d'un PDF destiné à être signalé comme probablement scanné.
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
    """Assemble un DOCX minimal lisible par Word et par l'extracteur local.

    Arguments :
        paragraphes: Paragraphes écrits avant le tableau.
        tableau: Lignes du tableau, chacune composée de ses cellules.

    Retours :
        Contenu binaire de l'archive DOCX.
    """

    def para(texte: str) -> str:
        """Transforme un texte en paragraphe WordprocessingML."""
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
    """Construit un e-mail EML fictif en texte brut et en HTML.

    Retours :
        Message MIME complet avec en-têtes, corps texte et alternative HTML.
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
    """Écrit un corpus fictif complet (TXT, DOCX, PDF texte, EML et PDF scanné).

    Le dossier de destination est recréé à chaque appel.

    Arguments :
        destination: Dossier dans lequel écrire les exemples.

    Retours :
        Chemin du dossier créé.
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
