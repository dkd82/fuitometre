"""Optional local OCR for scanned PDFs, based on Tesseract.

Nothing is sent over the network: the pages are rendered locally with
``pypdfium2`` and read by the ``tesseract`` program installed on the machine.
The feature needs the ``ocr`` extra (``pip install "fuitometre[ocr]"``) and
the Tesseract program with the French language data (``tesseract-ocr-fra`` on
Debian and Ubuntu).

Example:
    >>> from fuitometre.ocr import verifier_disponible, ocr_pdf
    >>> verifier_disponible()
    >>> texte, pages = ocr_pdf("scan.pdf")
"""
from __future__ import annotations

from pathlib import Path

LANGUE_DEFAUT = "fra"
RESOLUTION_DPI = 300


class OcrIndisponible(RuntimeError):
    """Raised when the OCR dependencies or the Tesseract program are missing."""


def verifier_disponible(langue: str = LANGUE_DEFAUT) -> None:
    """Check that OCR can run on this machine.

    Arguments:
        langue: Tesseract language code that must be installed.

    Raises:
        OcrIndisponible: If a Python dependency, the Tesseract program or the
            language data is missing.
    """
    try:
        import pypdfium2  # noqa: F401
        import pytesseract
    except ImportError as e:
        raise OcrIndisponible(
            'L\'OCR demande des dépendances optionnelles : pip install "fuitometre[ocr]"'
        ) from e
    try:
        langues = pytesseract.get_languages(config="")
    except pytesseract.TesseractNotFoundError as e:
        raise OcrIndisponible(
            "Le programme Tesseract est introuvable : installez-le (Debian, Ubuntu : "
            "apt install tesseract-ocr tesseract-ocr-fra)."
        ) from e
    if langue not in langues:
        raise OcrIndisponible(
            f"La langue Tesseract « {langue} » n'est pas installée (Debian, Ubuntu : apt install tesseract-ocr-fra)."
        )


def ocr_pdf(chemin: str | Path, langue: str = LANGUE_DEFAUT) -> tuple[str, int]:
    """Read every page of a PDF with Tesseract.

    Arguments:
        chemin: Local PDF file.
        langue: Tesseract language code.

    Returns:
        The recognized text, pages separated by a blank line, and the number
        of pages read.

    Raises:
        OcrIndisponible: If OCR is not available.
    """
    verifier_disponible(langue)
    import pypdfium2
    import pytesseract

    pdf = pypdfium2.PdfDocument(str(chemin))
    pages = []
    try:
        for page in pdf:
            image = page.render(scale=RESOLUTION_DPI / 72).to_pil()
            texte = pytesseract.image_to_string(image, lang=langue).replace("\x00", "").strip()
            if texte:
                pages.append(texte)
        nb_pages = len(pdf)
    finally:
        pdf.close()
    return "\n\n".join(pages), nb_pages
