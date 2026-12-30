"""Page locale d'annotation.

Le serveur écoute uniquement sur ``127.0.0.1`` et ne charge aucune ressource
distante. Il expose l'état de la relecture, la liste des documents et les routes
de lecture et d'enregistrement des annotations. Les en-têtes de sécurité
interdisent tout chargement externe et toute mise en cache.

Exemple :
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
    resume_annotations,
)

STATIC = Path(__file__).parent / "static"
CORPS_JSON = Body(...)
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def creer_app(espace: str | Path) -> FastAPI:
    """Crée l'application FastAPI d'annotation pour un espace donné.

    Arguments :
        espace: Dossier de travail contenant les documents importés et leurs annotations.

    Retours :
        Application FastAPI avec les fichiers statiques, les en-têtes locaux et
        les routes ``/api/etat``, ``/api/documents`` et ``/api/documents/{doc_id}``.
    """
    espace = Path(espace).expanduser().resolve()
    app = FastAPI(title="Fuitomètre : annotation des documents", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def entetes_locaux(request, call_next):
        """Ajoute les en-têtes de sécurité et désactive le cache."""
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
        """Sert la page unique d'annotation."""
        return FileResponse(STATIC / "annotateur.html", media_type="text/html; charset=utf-8")

    @app.get("/favicon.ico")
    def favicon():
        """Sert le logo de l'application locale."""
        return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/sante")
    def sante():
        """Confirme que le serveur local répond."""
        return {"etat": "ok", "local": True}

    @app.get("/api/etat")
    def etat():
        """Renvoie la progression de la relecture et les points signalés."""
        try:
            return resume_annotations(espace)
        except ErreurMesure as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/documents")
    def documents():
        """Liste les documents importés avec leur statut de relecture."""
        try:
            return {"documents": lister_documents(espace)}
        except ErreurMesure as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/documents/{doc_id}")
    def document(doc_id: str):
        """Renvoie le texte, les propositions et l'annotation d'un document."""
        try:
            return charger_document(espace, doc_id)
        except DocumentIntrouvable as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except ErreurMesure as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.put("/api/documents/{doc_id}")
    def enregistrer(doc_id: str, corps: dict = CORPS_JSON):
        """Enregistre les entités corrigées et le statut de relecture d'un document."""
        if not isinstance(corps, dict) or "entites" not in corps:
            raise HTTPException(status_code=400, detail="Corps attendu : {entites: [...], relu: bool}.")
        try:
            return enregistrer_annotation(espace, doc_id, corps.get("entites"), corps.get("relu", False))
        except DocumentIntrouvable as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except (AnnotationInvalide, ErreurMesure) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    return app


def lancer_annotation(espace: str | Path, port: int = 8765, ouvrir: bool = False) -> None:
    """Démarre le serveur local sur la boucle locale uniquement.

    Arguments :
        espace: Dossier de travail à annoter.
        port: Port TCP compris entre 1024 et 65535.
        ouvrir: Ouvre le navigateur par défaut dès que le serveur démarre.

    Lève :
        ErreurMesure: Si le port est invalide ou si uvicorn n'est pas installé.
    """
    try:
        import uvicorn
    except ImportError as e:
        raise ErreurMesure("La page d'annotation nécessite uvicorn (pip install -r requirements.txt).") from e
    app = creer_app(espace)
    if not 1024 <= int(port) <= 65535:
        raise ErreurMesure("Le port doit être compris entre 1024 et 65535.")
    if ouvrir:
        minuteur = threading.Timer(0.9, lambda: webbrowser.open(f"http://127.0.0.1:{int(port)}/"))
        minuteur.daemon = True
        minuteur.start()
    uvicorn.run(app, host="127.0.0.1", port=int(port), access_log=False, log_level="warning")
