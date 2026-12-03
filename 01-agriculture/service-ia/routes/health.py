"""Routes de santé du service IA."""

import logging

from config import reglages
from fastapi import APIRouter, Depends, HTTPException, Request
from securite import exiger_cle

logger = logging.getLogger("service.ia.sante")

router = APIRouter(tags=["sante"])


@router.get("/health")
def health(request: Request, prechauffer: bool = False) -> dict:
    """Statut + modèles chargés (ouvert : sondes, tunnel).

    `?prechauffer=1` charge tous les modèles — exige alors X-API-Key.
    """
    from inference import modeles_chargees

    if prechauffer:
        exiger_cle(request)
        from inference import prechauffer as charger_tout

        charger_tout()

    return {
        "statut": "ok",
        "service": "service-ia",
        "modeles_chargees": modeles_chargees(),
        "concurrence_max": reglages.ai_max_concurrent,
        "prechauffage_demarrage": reglages.prechauffer_demarrage,
    }


@router.post("/admin/prechauffer", summary="Charge tous les modèles")
def prechauffer(request: Request) -> dict:
    """Précharge les modèles en mémoire (requis X-API-Key)."""
    exiger_cle(request)
    from inference import prechauffer as charger_tout

    reussis = charger_tout()
    from inference import modeles_chargees

    return {
        "statut": "ok",
        "charges": reussis,
        "modeles_chargees": modeles_chargees(),
    }
