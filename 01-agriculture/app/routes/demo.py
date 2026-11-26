"""Page de démo vocale (micro navigateur → POST /chat/voice) + favicon."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter(tags=["simulation"])

_STATIC = Path(__file__).resolve().parent.parent / "static"
_DEMO = _STATIC / "demo.html"
_FAVICON = _STATIC / "favicon.svg"


@router.get(
    "/demo",
    include_in_schema=False,
    summary="Démo vocale (micro type WhatsApp)",
)
def demo() -> FileResponse:
    """Interface micro : enregistre, envoie à /chat/voice, affiche la réponse."""
    return FileResponse(_DEMO, media_type="text/html; charset=utf-8")


@router.get(
    "/favicon.svg",
    include_in_schema=False,
    summary="Icône AgroBot (onglet du navigateur)",
)
def favicon() -> FileResponse:
    """SVG léger pour l'onglet / favori du navigateur."""
    return FileResponse(_FAVICON, media_type="image/svg+xml")
