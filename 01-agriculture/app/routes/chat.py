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
from app.services.orchestrateur import _oublier_positions, traiter_message

logger = logging.getLogger("app.routes.chat")
router = APIRouter(tags=["simulation"])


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
    # Simule une conversation neuve à chaque appel (mémoire GPS éphémère)
    nouvelle_conversation: bool = Field(
        True, description="Oublie la position GPS précédente de ce destinataire"
    )


class ChatSortant(BaseModel):
    """Réponse de l'assistant, prête à être affichée."""

    reponse: str = Field(..., description="Texte renvoyé au producteur")
    reponse_audio: bool = Field(
        False, description="True si l'orchestrateur a renvoyé un vocal"
    )
    extraits: list[str] = Field(
        default_factory=list, description="Tous les messages émis (journal)"
    )


class ChatVoixSortant(ChatSortant):
    """Réponse à une note vocale : texte + vocal optionnel (base64)."""

    transcription: str = Field(
        "", description="Ce que le STT a compris de la note vocale"
    )
    langue_detectee: str = Field("fr", description="fr | fon | yoruba")
    audio_reponse_base64: str | None = Field(
        None,
        description="Réponse vocale (ogg) en base64 — à jouer dans le navigateur",
    )
    audio_reponse_mime: str = Field("audio/ogg")


@router.post(
    "/chat",
    response_model=ChatSortant,
    summary="Simuler un message WhatsApp",
    description=(
        "Envoie un message comme sur WhatsApp et renvoie la réponse de "
        "l'assistant. Aucun prix inventé : base + comparatif uniquement."
    ),
)
def chat(
    corps: ChatEntrant,
    session: Session = Depends(get_session),
) -> ChatSortant:
    if corps.nouvelle_conversation:
        _oublier_positions()

    canal = SimulationCanal()
    destinataire = "simulation-docs"

    traiter_message(
        destinataire,
        texte=corps.message,
        latitude=corps.latitude,
        longitude=corps.longitude,
        est_audio=False,
        canal=canal,
        session=session,
    )

    return ChatSortant(
        reponse=canal.derniere_reponse,
        reponse_audio=bool(canal.audios),
        extraits=canal.textes,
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
    if not octets:
        raise HTTPException(400, "Fichier audio vide.")
    if len(octets) > _MAX_OCTETS_AUDIO:
        raise HTTPException(413, "Audio trop volumineux (max 5 Mo).")

    # 1. STT — échec → message court, pas de crash ni de JSON d'API
    try:
        from app.services.traduction_voix import stt

        transcription, langue = stt(octets)
    except Exception as exc:  # noqa: BLE001
        logger.exception("STT échoué")
        detail = str(exc)
        # Ne jamais exposer le corps d'une erreur d'API externe dans l'UI
        if "UNAVAILABLE" in detail or "503" in detail or len(detail) > 160:
            detail = (
                "Transcription indisponible (service momentanément saturé). "
                "Réessayez, ou envoyez un message texte via POST /chat."
            )
        raise HTTPException(503, detail) from exc

    # 2. Orchestrateur complet (même chaîne que WhatsApp)
    # (pas d'oubli de contexte : conversation multi-tours, comme /chat)
    canal = SimulationCanal()
    traiter_message(
        "simulation-voix",
        texte=transcription,
        latitude=None,
        longitude=None,
        est_audio=False,  # déjà transcrit → pas de 2e STT
        canal=canal,
        session=session,
    )
    reponse = canal.derniere_reponse

    # 3. TTS de la réponse (fon/yoruba) — best effort
    audio_b64 = None
    mime = "audio/ogg"
    try:
        from app.services.traduction_voix import tts

        audio = tts(reponse, langue)
        audio_b64 = base64.b64encode(audio).decode("ascii")
    except Exception:  # noqa: BLE001 — pas de TTS → réponse texte seule
        logger.info("TTS non disponible → réponse texte")

    return ChatVoixSortant(
        reponse=reponse,
        reponse_audio=audio_b64 is not None,
        extraits=canal.textes,
        transcription=transcription,
        langue_detectee=langue,
        audio_reponse_base64=audio_b64,
        audio_reponse_mime=mime,
    )
