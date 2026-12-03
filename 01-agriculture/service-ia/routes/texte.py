"""Endpoint texte : traduction fr / fon / yoruba."""

import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from normalisation import TraductionInvalide, verifier_marqueurs
from pool import ServiceOccupe, occuper_place
from pydantic import BaseModel, Field
from securite import proteger

logger = logging.getLogger("service.ia.texte")

router = APIRouter(prefix="/texte", tags=["texte"], dependencies=[Depends(proteger)])

Langue = Literal["fr", "fon", "yoruba"]


class TraduireCorps(BaseModel):
    """Corps de POST /texte/traduire."""

    texte: str = Field(
        ..., min_length=1, max_length=4000, examples=["prix du soja à Bohicon"]
    )
    src: Langue = Field(..., description="Langue du texte")
    tgt: Langue = Field(..., description="Langue cible")


class TraduireReponse(BaseModel):
    texte: str = Field(..., description="Texte traduit")


@router.post(
    "/traduire",
    response_model=TraduireReponse,
    summary="Traduire un texte",
    description=(
        "Traduction locale (NLLB pour yoruba, finanfa pour fon). Les "
        "marqueurs {produit}/{marche}/{prix}/{date} doivent passer une "
        "occurrence exactement, sinon 422 traduction_invalide."
    ),
)
def traduire(corps: TraduireCorps) -> TraduireReponse:
    if not corps.texte.strip():
        raise HTTPException(422, "texte vide.")
    if corps.src == corps.tgt:
        return TraduireReponse(texte=corps.texte)

    import cache
    from inference import traduction

    cle = cache.empreinte(
        b"trad",
        corps.texte.encode("utf-8"),
        corps.src.encode("utf-8"),
        corps.tgt.encode("utf-8"),
    )
    touche = cache.obtenir(cle)
    if touche is not None:
        return TraduireReponse(texte=json.loads(touche[0])["texte"])

    try:
        with occuper_place():
            traduit = traduction.traduire(corps.texte, corps.src, corps.tgt)
            verifier_marqueurs(corps.texte, traduit)
    except ServiceOccupe as exc:
        raise HTTPException(503, str(exc)) from exc
    except TraductionInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    except traduction.PaireNonSupportee as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    cache.poser(
        cle,
        json.dumps({"texte": traduit}, ensure_ascii=False).encode("utf-8"),
        "application/json",
    )
    return TraduireReponse(texte=traduit)
