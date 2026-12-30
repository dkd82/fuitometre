"""Extraction locale des documents à annoter.

Aucun fichier n'est envoyé sur le réseau. Les formats pris en charge sont TXT,
DOCX, PDF contenant du texte et EML. Un PDF sans texte extractible n'est pas
ignoré : il est signalé comme probablement scanné. Les erreurs de lecture et les
formats inconnus remontent sous forme d':class:`ErreurExtraction` ou de résultat
explicite, afin que l'import puisse les lister dans le manifeste.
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
    """Le fichier est lisible sur le disque mais son contenu ne peut pas être extrait."""


@dataclass
class ResultatExtraction:
    """Résultat de l'extraction d'un fichier.

    Attributes :
        format: Format court du fichier (``TXT``, ``DOCX``, ``PDF`` ou ``EML``).
        texte: Texte extrait et normalisé, vide si aucun contenu n'a été trouvé.
        scanne: Vrai lorsque le PDF ne contient aucun texte extractible.
        pages: Nombre de pages pour un PDF, ``None`` pour les autres formats.
        pages_vides: Nombre de pages PDF sans texte extractible.
        avertissements: Messages non bloquants à remonter à l'utilisateur.
    """

    format: str
    texte: str = ""
    scanne: bool = False
    pages: int | None = None
    pages_vides: int = 0
    avertissements: list[str] = field(default_factory=list)


def format_fichier(chemin: str | Path) -> str | None:
    """Renvoie le format court d'un fichier d'après son extension, ou ``None`` s'il est inconnu."""
    return FORMATS_SUPPORTES.get(Path(chemin).suffix.lower())


def normaliser_texte(texte: str) -> str:
    """Normalise les fins de ligne et retire les caractères nuls."""
    return texte.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


def _decoder_texte(brut: bytes) -> str:
    """Décode un fichier texte en détectant les BOM UTF-8 et UTF-16, puis plusieurs encodages courants."""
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
    """Lit un fichier TXT et le décode avec le premier encodage reconnu.

    Lève :
        ErreurExtraction: Si le fichier est illisible ou si son encodage est inconnu.
    """
    try:
        brut = Path(chemin).read_bytes()
    except OSError as e:
        raise ErreurExtraction(f"Lecture impossible : {e.strerror or e}") from e
    return _decoder_texte(brut)


def _texte_paragraphe_docx(p: ET.Element) -> str:
    """Concatène les fragments texte, tabulations et sauts d'un paragraphe WordprocessingML."""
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
    """Parcourt une cellule DOCX et ajoute ses paragraphes et tableaux imbriqués."""
    for enfant in parent:
        if enfant.tag == W + "p":
            blocs.append(_texte_paragraphe_docx(enfant))
        elif enfant.tag == W + "tbl":
            blocs.append(_texte_table_docx(enfant))
        elif enfant.tag in (W + "sdt", W + "sdtContent"):
            _parcourir_cellule_docx(enfant, blocs)


def _texte_table_docx(table: ET.Element) -> str:
    """Met en forme un tableau DOCX ligne par ligne, avec des barres verticales entre les cellules."""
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
    """Parcourt le corps d'un DOCX et ajoute ses paragraphes et tableaux dans l'ordre."""
    for enfant in parent:
        if enfant.tag == W + "p":
            lignes.append(_texte_paragraphe_docx(enfant))
        elif enfant.tag == W + "tbl":
            lignes.append(_texte_table_docx(enfant))
        elif enfant.tag in (W + "sdt", W + "sdtContent"):
            _parcourir_corps_docx(enfant, lignes)


def extraire_docx(chemin: str | Path) -> str:
    """Extrait paragraphes et tableaux dans l'ordre du document, sans dépendance externe.

    Lève :
        ErreurExtraction: Si l'archive DOCX est corrompue, incomplète ou illisible.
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
    """Extrait le texte page par page d'un PDF avec pypdf.

    Un PDF sans aucun texte extractible est renvoyé avec ``scanne=True`` afin
    d'être signalé. Les pages vides sont comptées séparément.

    Lève :
        ErreurExtraction: Si pypdf est absent, si le PDF est illisible ou s'il est
            chiffré par un mot de passe.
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
            except Exception:  # noqa: BLE001 - une page illisible ne doit pas masquer les autres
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
    """Transforme un corps HTML d'e-mail en texte lisible, sans exécuter ni charger rien."""

    def __init__(self):
        """Initialise les tampons de texte et le compteur de balises ignorées."""
        super().__init__(convert_charrefs=True)
        self.morceaux: list[str] = []
        self._ignorer = 0

    def handle_starttag(self, tag, attrs):
        """Ouvre un bloc, un séparateur de cellules ou une zone ignorée."""
        if tag in ("script", "style", "head", "title"):
            self._ignorer += 1
        elif tag == "br" or tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"):
            self.morceaux.append("\n")
        elif tag in ("td", "th"):
            self.morceaux.append(" ")

    def handle_endtag(self, tag):
        """Ferme un bloc ou une zone ignorée et ajoute les séparateurs de ligne."""
        if tag in ("script", "style", "head", "title"):
            self._ignorer = max(0, self._ignorer - 1)
        elif tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"):
            self.morceaux.append("\n")

    def handle_data(self, data):
        """Collecte le texte hors des balises ignorées."""
        if not self._ignorer:
            self.morceaux.append(data)

    def texte(self) -> str:
        """Assemble le texte collecté et supprime les espaces et lignes vides en trop."""
        texte = "".join(self.morceaux)
        texte = re.sub(r"[ \t]+\n", "\n", texte)
        texte = re.sub(r"\n{3,}", "\n\n", texte)
        return texte.strip()


def _html_vers_texte(source: str) -> str:
    """Convertit un fragment HTML en texte brut, avec un repli par expression régulière."""
    extracteur = _ExtracteurHTML()
    try:
        extracteur.feed(source)
        extracteur.close()
    except Exception:  # noqa: BLE001 - repli sur un nettoyage HTML simple
        return html.unescape(re.sub(r"<[^>]+>", " ", source))
    return extracteur.texte()


def _contenu_partie(partie) -> str:
    """Décode le contenu texte d'une partie MIME, avec repli sur la charge utile brute."""
    try:
        contenu = partie.get_content()
    except Exception:  # noqa: BLE001 - on retente avec le payload décodé manuellement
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
    """Lit un en-tête MIME et lisse ses espaces, ou renvoie une chaîne vide s'il est absent."""
    try:
        valeur = msg.get(nom)
    except Exception:  # noqa: BLE001 - en-tête exotique : on l'ignore
        return ""
    if valeur is None:
        return ""
    return re.sub(r"\s+", " ", str(valeur)).strip()


def extraire_eml(chemin: str | Path) -> str:
    """Extrait les en-têtes utiles et le corps texte ou HTML d'un e-mail EML.

    Les pièces jointes sont ignorées. Le corps texte est préféré au corps HTML
    lorsqu'il est présent.

    Lève :
        ErreurExtraction: Si le fichier est illisible ou ne peut pas être analysé.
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


def extraire_document(chemin: str | Path) -> ResultatExtraction:
    """Extrait un fichier selon son extension.

    Arguments :
        chemin: Fichier TXT, DOCX, PDF ou EML à lire localement.

    Retours :
        Résultat normalisé indiquant le format, le texte et les pages éventuelles.

    Lève :
        ErreurExtraction: Si le format n'est pas pris en charge ou si l'extraction échoue.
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
        resultat.texte = normaliser_texte(resultat.texte)
        return resultat
    if fmt == "EML":
        return ResultatExtraction(fmt, normaliser_texte(extraire_eml(chemin)))
    raise ErreurExtraction(f"Format non pris en charge : {fmt}.")
