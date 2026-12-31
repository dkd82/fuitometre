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

import secrets
import threading
import webbrowser
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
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


ENTETE_JETON = "X-Fuitometre-Jeton"


def _refus(code: int, message: str) -> JSONResponse:
    """Refusal that carries no document data, only the reason."""
    return JSONResponse({"detail": message}, status_code=code, headers={"Cache-Control": "no-store"})


def creer_app(espace: str | Path, annotateur: str | None = None, port: int = 8765, jeton: str | None = None) -> FastAPI:
    """Create the annotation FastAPI application for a given workspace.

    Three checks protect the local server from other web pages and other machines:
    the ``Host`` header must be the loopback address with the right port (against DNS
    rebinding), a foreign ``Origin`` is refused (against cross-site requests), and every
    ``/api`` route requires a random token created at launch.

    Arguments:
        espace: Workspace folder containing the imported documents and their annotations.
        annotateur: Name of the person annotating, or ``None`` for the default annotator.
        port: Port the browser uses to reach the server, checked in ``Host`` and ``Origin``.
        jeton: Token required by the API; random if omitted. Available as ``app.state.jeton``.

    Returns:
        FastAPI application with the static files, the local headers and the
        routes ``/api/etat``, ``/api/documents`` and ``/api/documents/{doc_id}``.
    """
    espace = Path(espace).expanduser().resolve()
    annotateur = normaliser_annotateur(annotateur)
    app = FastAPI(title="Fuitomètre : annotation des documents", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.jeton = jeton or secrets.token_urlsafe(32)
    hotes = {f"{nom}:{int(port)}" for nom in ("127.0.0.1", "localhost", "[::1]")}
    origines = {f"http://{h}" for h in hotes}

    @app.middleware("http")
    async def entetes_locaux(request, call_next):
        """Check the host, the origin and the token, add the security headers and disable caching."""
        if request.headers.get("host", "").lower() not in hotes:
            return _refus(403, "Adresse refusée : utilisez http://127.0.0.1 avec le port affiché par la commande annoter.")
        origine = request.headers.get("origin")
        if origine is not None and origine.lower() not in origines:
            return _refus(403, "Origine refusée : cette page n'accepte que les requêtes de sa propre adresse.")
        if request.url.path.startswith("/api/"):
            fourni = request.headers.get(ENTETE_JETON, "")
            if not secrets.compare_digest(fourni.encode(), app.state.jeton.encode()):
                return _refus(401, "Jeton manquant ou invalide : ouvrez l'adresse affichée par la commande annoter.")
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
    if not 1024 <= int(port) <= 65535:
        raise ErreurMesure("Le port doit être compris entre 1024 et 65535.")
    app = creer_app(espace, annotateur, port=int(port))
    adresse = f"http://127.0.0.1:{int(port)}/#jeton={app.state.jeton}"
    print(f"Ouvrez cette adresse dans votre navigateur (elle contient un jeton valable pour ce lancement) : {adresse}", flush=True)
    if ouvrir:
        minuteur = threading.Timer(0.9, lambda: webbrowser.open(adresse))
        minuteur.daemon = True
        minuteur.start()
    uvicorn.run(app, host=hote, port=int(port), access_log=False, log_level="warning")
