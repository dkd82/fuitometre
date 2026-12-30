"""Local extraction of the documents to annotate.

No file is sent over the network. The supported formats are TXT, DOCX, PDF
containing text and EML. A PDF without extractable text is not ignored: it is
flagged as probably scanned, unless the optional local OCR is enabled. Read errors and unknown formats are raised as
:class:`ErreurExtraction` or as an explicit result, so that the import can list
them in the manifest.
"""
from __future__ import annotations

import codecs
import html
import re
import zipfile
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

FORMATS_SUPPORTES = {".txt": "TXT", ".docx": "DOCX", ".pdf": "PDF", ".eml": "EML"}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ErreurExtraction(Exception):
    """The file is readable on disk but its content cannot be extracted."""


@dataclass
class ResultatExtraction:
    """Result of extracting a file.

    Attributes:
        format: Short format of the file (``TXT``, ``DOCX``, ``PDF`` or ``EML``).
        texte: Extracted and normalized text, empty if no content was found.
        scanne: True when the PDF contains no extractable text.
        pages: Number of pages for a PDF, ``None`` for the other formats.
        pages_vides: Number of PDF pages without extractable text.
        ocr: True when the text comes from the optional OCR instead of a text layer.
        avertissements: Non-blocking messages to report to the user.
    """

    format: str
    texte: str = ""
    scanne: bool = False
    pages: int | None = None
    pages_vides: int = 0
    ocr: bool = False
    avertissements: list[str] = field(default_factory=list)


def format_fichier(chemin: str | Path) -> str | None:
    """Return the short format of a file based on its extension, or ``None`` if it is unknown."""
    return FORMATS_SUPPORTES.get(Path(chemin).suffix.lower())


def normaliser_texte(texte: str) -> str:
    """Normalize line endings and remove null characters."""
    return texte.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


def _decoder_texte(brut: bytes) -> str:
    """Decode a text file by detecting UTF-8 and UTF-16 BOMs, then several common encodings."""
    if brut.startswith(codecs.BOM_UTF8):
        return brut.decode("utf-8-sig")
    if brut.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return brut.decode("utf-16")
    for encodage in ("utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            texte = brut.decode(encodage)
        except (UnicodeDecodeError, LookupError):
            continue
        if "\x00" not in texte:
            return texte
    raise ErreurExtraction("Encodage du fichier texte non reconnu (fichier binaire ?).")


def extraire_txt(chemin: str | Path) -> str:
    """Read a TXT file and decode it with the first recognized encoding.

    Raises:
        ErreurExtraction: If the file is unreadable or if its encoding is unknown.
    """
    try:
        brut = Path(chemin).read_bytes()
    except OSError as e:
        raise ErreurExtraction(f"Lecture impossible : {e.strerror or e}") from e
    return _decoder_texte(brut)


def _texte_paragraphe_docx(p: ET.Element) -> str:
    """Concatenate the text runs, tabs and breaks of a WordprocessingML paragraph."""
    morceaux: list[str] = []
    for el in p.iter():
        if el.tag == W + "t":
            morceaux.append(el.text or "")
        elif el.tag == W + "tab":
            morceaux.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            morceaux.append("\n")
        elif el.tag == W + "noBreakHyphen":
            morceaux.append("-")
    return "".join(morceaux)


def _parcourir_cellule_docx(parent: ET.Element, blocs: list[str]) -> None:
    """Traverse a DOCX cell and add its paragraphs and nested tables."""
    for enfant in parent:
        if enfant.tag == W + "p":
            blocs.append(_texte_paragraphe_docx(enfant))
        elif enfant.tag == W + "tbl":
            blocs.append(_texte_table_docx(enfant))
        elif enfant.tag in (W + "sdt", W + "sdtContent"):
            _parcourir_cellule_docx(enfant, blocs)


def _texte_table_docx(table: ET.Element) -> str:
    """Format a DOCX table row by row, with vertical bars between cells."""
    lignes = []
    for ligne in table.findall(W + "tr"):
        cellules = []
        for cellule in ligne.findall(W + "tc"):
            blocs: list[str] = []
            _parcourir_cellule_docx(cellule, blocs)
            cellules.append(" ".join(x.strip() for x in blocs if x.strip()))
        if any(cellules):
            lignes.append(" | ".join(cellules))
    return "\n".join(lignes)


def _parcourir_corps_docx(parent: ET.Element, lignes: list[str]) -> None:
    """Traverse the body of a DOCX and add its paragraphs and tables in order."""
    for enfant in parent:
        if enfant.tag == W + "p":
            lignes.append(_texte_paragraphe_docx(enfant))
        elif enfant.tag == W + "tbl":
            lignes.append(_texte_table_docx(enfant))
        elif enfant.tag in (W + "sdt", W + "sdtContent"):
            _parcourir_corps_docx(enfant, lignes)


def extraire_docx(chemin: str | Path) -> str:
    """Extract paragraphs and tables in document order, without external dependency.

    Raises:
        ErreurExtraction: If the DOCX archive is corrupted, incomplete or unreadable.
    """
    try:
        with zipfile.ZipFile(chemin) as archive:
            try:
                xml = archive.read("word/document.xml")
            except KeyError as e:
                raise ErreurExtraction("DOCX invalide : word/document.xml est absent.") from e
    except zipfile.BadZipFile as e:
        raise ErreurExtraction("DOCX invalide ou corrompu.") from e
    except OSError as e:
        raise ErreurExtraction(f"Lecture impossible : {e.strerror or e}") from e
    try:
        racine = ET.fromstring(xml)
    except ET.ParseError as e:
        raise ErreurExtraction("DOCX invalide : XML illisible.") from e
    corps = racine.find(W + "body")
    if corps is None:
        return ""
    lignes: list[str] = []
    _parcourir_corps_docx(corps, lignes)
    return "\n".join(lignes)


def extraire_pdf(chemin: str | Path) -> ResultatExtraction:
    """Extract the text of a PDF page by page with pypdf.

    A PDF without any extractable text is returned with ``scanne=True`` so that
    it is flagged. Empty pages are counted separately.

    Raises:
        ErreurExtraction: If pypdf is missing, if the PDF is unreadable or if it
            is password encrypted.
    """
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise ErreurExtraction("Lecture PDF impossible : installez la dépendance pypdf.") from e

    try:
        lecteur = PdfReader(str(chemin))
    except Exception as e:
        raise ErreurExtraction(f"PDF illisible : {type(e).__name__}.") from e

    if lecteur.is_encrypted:
        try:
            lecteur.decrypt("")
        except Exception as e:
            raise ErreurExtraction("PDF chiffré : mot de passe requis.") from e
        if lecteur.is_encrypted:
            raise ErreurExtraction("PDF chiffré : mot de passe requis.")

    pages = []
    pages_vides = 0
    try:
        nb_pages = len(lecteur.pages)
        for page in lecteur.pages:
            try:
                texte = page.extract_text() or ""
            except Exception:  # noqa: BLE001 - an unreadable page must not hide the others
                texte = ""
            texte = texte.replace("\x00", "").strip("\n")
            if texte.strip():
                pages.append(texte)
            else:
                pages_vides += 1
    except Exception as e:
        raise ErreurExtraction(f"Extraction PDF impossible : {type(e).__name__}.") from e

    if not pages:
        return ResultatExtraction("PDF", "", scanne=True, pages=nb_pages, pages_vides=nb_pages)
    return ResultatExtraction("PDF", "\n\n".join(pages), scanne=False, pages=nb_pages, pages_vides=pages_vides)


class _ExtracteurHTML(HTMLParser):
    """Turn an e-mail HTML body into readable text, without executing or loading anything."""

    def __init__(self):
        """Initialize the text buffers and the ignored tag counter."""
        super().__init__(convert_charrefs=True)
        self.morceaux: list[str] = []
        self._ignorer = 0

    def handle_starttag(self, tag, attrs):
        """Open a block, a cell separator or an ignored zone."""
        if tag in ("script", "style", "head", "title"):
            self._ignorer += 1
        elif tag == "br" or tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"):
            self.morceaux.append("\n")
        elif tag in ("td", "th"):
            self.morceaux.append(" ")

    def handle_endtag(self, tag):
        """Close a block or an ignored zone and add line separators."""
        if tag in ("script", "style", "head", "title"):
            self._ignorer = max(0, self._ignorer - 1)
        elif tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"):
            self.morceaux.append("\n")

    def handle_data(self, data):
        """Collect text outside ignored tags."""
        if not self._ignorer:
            self.morceaux.append(data)

    def texte(self) -> str:
        """Assemble the collected text and remove extra spaces and empty lines."""
        texte = "".join(self.morceaux)
        texte = re.sub(r"[ \t]+\n", "\n", texte)
        texte = re.sub(r"\n{3,}", "\n\n", texte)
        return texte.strip()


def _html_vers_texte(source: str) -> str:
    """Convert an HTML fragment to plain text, with a regular expression fallback."""
    extracteur = _ExtracteurHTML()
    try:
        extracteur.feed(source)
        extracteur.close()
    except Exception:  # noqa: BLE001 - fallback to simple HTML cleanup
        return html.unescape(re.sub(r"<[^>]+>", " ", source))
    return extracteur.texte()


def _contenu_partie(partie) -> str:
    """Decode the text content of a MIME part, with a fallback to the raw payload."""
    try:
        contenu = partie.get_content()
    except Exception:  # noqa: BLE001 - retry with the manually decoded payload
        contenu = None
    if isinstance(contenu, str):
        return contenu
    brut = partie.get_payload(decode=True)
    if not isinstance(brut, (bytes, bytearray)):
        return ""
    encodage = partie.get_content_charset() or "utf-8"
    try:
        return bytes(brut).decode(encodage, errors="replace")
    except LookupError:
        return bytes(brut).decode("utf-8", errors="replace")


def _entete(msg, nom: str) -> str:
    """Read a MIME header and flatten its spaces, or return an empty string if it is absent."""
    try:
        valeur = msg.get(nom)
    except Exception:  # noqa: BLE001 - exotic header: ignore it
        return ""
    if valeur is None:
        return ""
    return re.sub(r"\s+", " ", str(valeur)).strip()


def extraire_eml(chemin: str | Path) -> str:
    """Extract the useful headers and the text or HTML body of an EML e-mail.

    Attachments are ignored. The text body is preferred over the HTML body when
    it is present.

    Raises:
        ErreurExtraction: If the file is unreadable or cannot be parsed.
    """
    try:
        brut = Path(chemin).read_bytes()
    except OSError as e:
        raise ErreurExtraction(f"Lecture impossible : {e.strerror or e}") from e
    try:
        msg = BytesParser(policy=policy.default).parsebytes(brut)
    except Exception as e:
        raise ErreurExtraction(f"EML illisible : {type(e).__name__}.") from e

    entetes = []
    for cle, libelle in (("From", "De"), ("To", "À"), ("Cc", "Cc"), ("Reply-To", "Répondre à"),
                         ("Subject", "Objet"), ("Date", "Date")):
        valeur = _entete(msg, cle)
        if valeur:
            entetes.append(f"{libelle} : {valeur}")

    textes_simples: list[str] = []
    textes_html: list[str] = []
    for partie in msg.walk():
        if partie.is_multipart():
            continue
        if (partie.get_content_disposition() or "").lower() == "attachment":
            continue
        type_contenu = partie.get_content_type()
        if type_contenu == "text/plain":
            contenu = _contenu_partie(partie)
            if contenu.strip():
                textes_simples.append(contenu)
        elif type_contenu == "text/html":
            contenu = _html_vers_texte(_contenu_partie(partie))
            if contenu:
                textes_html.append(contenu)

    corps = "\n\n".join(textes_simples) if textes_simples else "\n\n".join(textes_html)
    morceaux = []
    if entetes:
        morceaux.append("\n".join(entetes))
    if corps.strip():
        morceaux.append(corps)
    return "\n\n".join(morceaux)


def extraire_document(chemin: str | Path, ocr: bool = False) -> ResultatExtraction:
    """Extract a file according to its extension.

    Arguments:
        chemin: TXT, DOCX, PDF or EML file to read locally.
        ocr: Run the optional local OCR on PDFs without a text layer.

    Returns:
        Normalized result indicating the format, the text and any pages.

    Raises:
        ErreurExtraction: If the format is not supported or if extraction fails.
        OcrIndisponible: If ``ocr`` is requested and OCR cannot run.
    """
    chemin = Path(chemin)
    fmt = format_fichier(chemin)
    if fmt is None:
        raise ErreurExtraction(f"Format non pris en charge : {chemin.suffix or 'sans extension'}.")
    if fmt == "TXT":
        return ResultatExtraction(fmt, normaliser_texte(extraire_txt(chemin)))
    if fmt == "DOCX":
        return ResultatExtraction(fmt, normaliser_texte(extraire_docx(chemin)))
    if fmt == "PDF":
        resultat = extraire_pdf(chemin)
        if ocr and resultat.scanne:
            from .ocr import ocr_pdf

            texte, _ = ocr_pdf(chemin)
            if texte.strip():
                resultat.texte = texte
                resultat.scanne = False
                resultat.ocr = True
                resultat.pages_vides = 0
                resultat.avertissements.append("Texte reconnu par OCR : des erreurs de lecture sont possibles.")
        resultat.texte = normaliser_texte(resultat.texte)
        return resultat
    if fmt == "EML":
        return ResultatExtraction(fmt, normaliser_texte(extraire_eml(chemin)))
    raise ErreurExtraction(f"Format non pris en charge : {fmt}.")
