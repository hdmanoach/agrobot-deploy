"""Route de démo interactive : simule un message WhatsApp.

POST /chat        — texte  (Swagger /docs)
POST /chat/voice  — note vocale (upload audio → STT → réponse)

Démo coach :
    1. uvicorn app.main:app --reload
    2. http://127.0.0.1:8000/docs
    3. POST /chat/voice → Try it out → choisir un .ogg/.wav → Execute
"""

import base64
import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.channels.simulation import SimulationCanal
from app.db.session import get_session
from app.observability.trace import (
    ignorer_etape,
    record_event,
    set_language,
)
from app.services.orchestrateur import _oublier_positions, traiter_message

logger = logging.getLogger("app.routes.chat")
router = APIRouter(tags=["simulation"])
DESTINATAIRE_SIMULATION = "simulation-docs"


class ChatEntrant(BaseModel):
    """Message tel qu'un producteur l'enverrait sur WhatsApp."""

    message: str = Field(
        ...,
        examples=["prix soja Bohicon", "combien coûte le maïs à Bohicon ?"],
        description="Texte du producteur (fr / fon / yoruba)",
    )
    latitude: float | None = Field(
        None, examples=[6.63], description="GPS optionnel (comme une position partagée)"
    )
    longitude: float | None = Field(None, examples=[2.08])
    # Mémoire de conversation conservée d'un appel à l'autre (produit/commune
    # posés en attendant la suite). true = nouveau sujet → on oublie.
    nouvelle_conversation: bool = Field(
        False,
        description="true = nouvelle conversation (oublie produit/commune/GPS)",
    )


class ChatSortant(BaseModel):
    """Réponse de l'assistant, prête à être affichée.

    Texte toujours en français ; vocal optionnel (langue d'initiation).
    """

    reponse: str = Field(..., description="Texte renvoyé au producteur (FR)")
    reponse_audio: bool = Field(
        False, description="True si une note vocale accompagne la réponse"
    )
    audio_reponse_base64: str | None = Field(
        None,
        description="Réponse vocale (ogg) en base64 — à jouer dans le navigateur",
    )
    audio_reponse_mime: str = Field("audio/ogg")
    extraits: list[str] = Field(
        default_factory=list, description="Tous les messages émis (journal)"
    )
    trace_id: str | None = Field(
        None,
        description="ID de trace pour le panneau debug (?debug=1)",
    )


class ChatVoixSortant(ChatSortant):
    """Réponse à une note vocale : texte FR + vocal + transcription."""

    transcription: str = Field(
        "", description="Ce que le STT a compris de la note vocale"
    )
    langue_detectee: str = Field("fr", description="fr | fon | yoruba")


def _audio_du_canal(canal: SimulationCanal) -> tuple[str | None, str]:
    """Dernière note vocale du canal → (base64, mime)."""
    if not canal.audios:
        return None, "audio/ogg"
    return base64.b64encode(canal.audios[-1]).decode("ascii"), "audio/ogg"


@router.post(
    "/chat",
    response_model=ChatSortant,
    summary="Simuler un message WhatsApp",
    description=(
        "Envoie un message comme sur WhatsApp et renvoie la réponse de "
        "l'assistant (texte FR + vocal optionnel). Aucun prix inventé : "
        "base + comparatif uniquement."
    ),
)
def chat(
    corps: ChatEntrant,
    session: Session = Depends(get_session),
) -> ChatSortant:
    record_event(
        "TEXTE_ENTRANT",
        service="demo",
        direction="entrant",
        data_type="texte",
        size_bytes=len(corps.message.encode("utf-8")),
        content=corps.message,
    )
    ignorer_etape(
        "ASR",
        "message_texte",
        service="huggingface",
        data_type="texte",
        size_bytes=len(corps.message.encode("utf-8")),
    )
    if corps.nouvelle_conversation:
        _oublier_positions()

    canal = SimulationCanal()

    traiter_message(
        DESTINATAIRE_SIMULATION,
        texte=corps.message,
        latitude=corps.latitude,
        longitude=corps.longitude,
        est_audio=False,
        canal=canal,
        session=session,
    )

    from app.observability.trace import current_trace

    trace = current_trace()
    audio_b64, audio_mime = _audio_du_canal(canal)
    return ChatSortant(
        reponse=canal.derniere_reponse,
        reponse_audio=audio_b64 is not None,
        audio_reponse_base64=audio_b64,
        audio_reponse_mime=audio_mime,
        extraits=canal.textes,
        trace_id=trace.trace_id if trace else None,
    )


_MAX_OCTETS_AUDIO = 5 * 1024 * 1024  # 5 Mo


@router.post(
    "/chat/voice",
    response_model=ChatVoixSortant,
    summary="Simuler une note vocale WhatsApp",
    description=(
        "Upload d'un fichier audio (.ogg, .wav, .mp3…) → transcription (HF) "
        "→ comparatif des prix → réponse texte (+ vocal si dispo). "
        "Nécessite HF_TOKEN pour la transcription."
    ),
)
async def chat_voice(
    fichier: UploadFile = File(..., description="Note vocale (ogg/wav/mp3)"),
    session: Session = Depends(get_session),
) -> ChatVoixSortant:
    octets = await fichier.read()
    record_event(
        "AUDIO_ENTRANT",
        service="demo",
        direction="entrant",
        data_type="audio",
        size_bytes=len(octets),
        mime_type=fichier.content_type,
    )
    if not octets:
        raise HTTPException(400, "Fichier audio vide.")
    if len(octets) > _MAX_OCTETS_AUDIO:
        raise HTTPException(413, "Audio trop volumineux (max 5 Mo).")

    # 1. STT — échec → message court, pas de crash ni de JSON d'API
    try:
        from app.services.traduction_voix import stt

        transcription, langue = stt(octets)
        set_language(langue)
    except Exception as exc:  # noqa: BLE001
        logger.error("STT échoué; réponse générique renvoyée")
        detail = (
            "Transcription indisponible : HF_TOKEN absent."
            if str(exc) == "HF_TOKEN absent"
            else "Transcription indisponible. Réessayez ou envoyez un message texte."
        )
        raise HTTPException(
            503,
            detail,
        ) from exc

    # 2. Orchestrateur complet (même chaîne que WhatsApp)
    # (pas d'oubli de contexte : conversation multi-tours, comme /chat)
    # Il renvoie le texte FR + la note vocale dans la langue d'initiation.
    canal = SimulationCanal()
    traiter_message(
        DESTINATAIRE_SIMULATION,
        texte=transcription,
        latitude=None,
        longitude=None,
        est_audio=False,  # déjà transcrit → pas de 2e STT
        langue=langue,  # langue du STT → langue d'initiation si 1er message
        canal=canal,
        session=session,
    )

    from app.observability.trace import current_trace

    trace = current_trace()
    audio_b64, audio_mime = _audio_du_canal(canal)
    return ChatVoixSortant(
        reponse=canal.derniere_reponse,
        reponse_audio=audio_b64 is not None,
        audio_reponse_base64=audio_b64,
        audio_reponse_mime=audio_mime,
        extraits=canal.textes,
        transcription=transcription,
        langue_detectee=langue,
        trace_id=trace.trace_id if trace else None,
    )
