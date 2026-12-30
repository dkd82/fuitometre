"""Local annotation page.

The server listens only on ``127.0.0.1`` and loads no remote resource. It
exposes the review state, the list of documents and the routes for reading and
saving annotations. The security headers forbid any external loading and any
caching.

Example:
    >>> from fuitometre.web import creer_app
    >>> app = creer_app("espace-fuitometre")
"""
from __future__ import annotations

import threading
import webbrowser
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .espace import (
    AnnotationInvalide,
    DocumentIntrouvable,
    ErreurMesure,
    charger_document,
    enregistrer_annotation,
    lister_documents,
    normaliser_annotateur,
    resume_annotations,
)

STATIC = Path(__file__).parent / "static"
CORPS_JSON = Body(...)
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def creer_app(espace: str | Path, annotateur: str | None = None) -> FastAPI:
    """Create the annotation FastAPI application for a given workspace.

    Arguments:
        espace: Workspace folder containing the imported documents and their annotations.
        annotateur: Name of the person annotating, or ``None`` for the default annotator.

    Returns:
        FastAPI application with the static files, the local headers and the
        routes ``/api/etat``, ``/api/documents`` and ``/api/documents/{doc_id}``.
    """
    espace = Path(espace).expanduser().resolve()
    annotateur = normaliser_annotateur(annotateur)
    app = FastAPI(title="Fuitomètre : annotation des documents", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def entetes_locaux(request, call_next):
        """Add the security headers and disable caching."""
        reponse = await call_next(request)
        reponse.headers["Cache-Control"] = "no-store"
        reponse.headers["Content-Security-Policy"] = CSP
        reponse.headers["Referrer-Policy"] = "no-referrer"
        reponse.headers["X-Content-Type-Options"] = "nosniff"
        reponse.headers["X-Frame-Options"] = "DENY"
        return reponse

    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    @app.get("/")
    def accueil():
        """Serve the single annotation page."""
        return FileResponse(STATIC / "annotateur.html", media_type="text/html; charset=utf-8")

    @app.get("/favicon.ico")
    def favicon():
        """Serve the logo of the local application."""
        return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/sante")
    def sante():
        """Confirm that the local server is responding."""
        return {"etat": "ok", "local": True}

    @app.get("/api/etat")
    def etat():
        """Return the review progress and the flagged items."""
        try:
            return resume_annotations(espace, annotateur)
        except ErreurMesure as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/documents")
    def documents():
        """List the imported documents with their review status."""
        try:
            return {"documents": lister_documents(espace, annotateur)}
        except ErreurMesure as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/documents/{doc_id}")
    def document(doc_id: str):
        """Return the text, the proposals and the annotation of a document."""
        try:
            return charger_document(espace, doc_id, annotateur)
        except DocumentIntrouvable as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except ErreurMesure as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.put("/api/documents/{doc_id}")
    def enregistrer(doc_id: str, corps: dict = CORPS_JSON):
        """Save the corrected entities and the review status of a document."""
        if not isinstance(corps, dict) or "entites" not in corps:
            raise HTTPException(status_code=400, detail="Corps attendu : {entites: [...], relu: bool}.")
        try:
            return enregistrer_annotation(
                espace, doc_id, corps.get("entites"), corps.get("relu", False), annotateur,
            )
        except DocumentIntrouvable as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except (AnnotationInvalide, ErreurMesure) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    return app


def lancer_annotation(
    espace: str | Path, port: int = 8765, ouvrir: bool = False, hote: str = "127.0.0.1",
    annotateur: str | None = None,
) -> None:
    """Start the local server, on the loopback interface unless told otherwise.

    Arguments:
        espace: Working folder to annotate.
        port: TCP port between 1024 and 65535.
        ouvrir: Open the default browser as soon as the server starts.
        hote: Interface to listen on. Keep ``127.0.0.1`` except inside a container
            whose port is published on the host loopback only.
        annotateur: Name of the person annotating, or ``None`` for the default annotator.

    Raises:
        ErreurMesure: If the port is invalid or if uvicorn is not installed.
    """
    try:
        import uvicorn
    except ImportError as e:
        raise ErreurMesure("La page d'annotation nécessite uvicorn (pip install -r requirements.txt).") from e
    app = creer_app(espace, annotateur)
    if not 1024 <= int(port) <= 65535:
        raise ErreurMesure("Le port doit être compris entre 1024 et 65535.")
    if ouvrir:
        minuteur = threading.Timer(0.9, lambda: webbrowser.open(f"http://127.0.0.1:{int(port)}/"))
        minuteur.daemon = True
        minuteur.start()
    uvicorn.run(app, host=hote, port=int(port), access_log=False, log_level="warning")
