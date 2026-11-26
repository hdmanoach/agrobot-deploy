"""Page de démo vocale (micro navigateur → POST /chat/voice)."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter(tags=["simulation"])

_DEMO = Path(__file__).resolve().parent.parent / "static" / "demo.html"


@router.get(
    "/demo",
    include_in_schema=False,
    summary="Démo vocale (micro type WhatsApp)",
)
def demo() -> FileResponse:
    """Interface micro : enregistre, envoie à /chat/voice, affiche la réponse."""
    return FileResponse(_DEMO, media_type="text/html; charset=utf-8")
