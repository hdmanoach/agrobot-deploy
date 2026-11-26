"""Route de santé : vérifie que l'API répond."""

from fastapi import APIRouter

router = APIRouter(tags=["sante"])


@router.get("/health")
def health() -> dict:
    """Minimal, sans base : suffit pour un monitoring."""
    return {"statut": "ok"}
