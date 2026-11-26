"""Webhook WhatsApp : réception Twilio (formulaire) et Meta (JSON).

POST /webhook/whatsapp
- Meta  : JSON Graph API + signature X-Hub-Signature-256 ;
          audio téléchargé (Graph API) puis traité ;
- Twilio : formulaire + signature X-Twilio-Signature (phase 2).
GET  /webhook/whatsapp
- Vérification Meta (hub.challenge / hub.verify_token).

Réponse 200 rapide ; la sortie passe par l'API REST du canal.
"""

import hashlib
import hmac
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.channels.base import CanalTexte
from app.channels.factory import creer_canal
from app.config import settings
from app.db.session import get_session
from app.services.orchestrateur import traiter_message
from app.utils import hash_numero

logger = logging.getLogger("app.webhook")

router = APIRouter(tags=["whatsapp"])


def get_canal() -> CanalTexte:
    """Dépendance FastAPI : canal d'envoi (remplaçable en test)."""
    return creer_canal()


# ---------------------------------------------------------------------------
# Signatures
# ---------------------------------------------------------------------------


def _url_signature(request: Request) -> str:
    """URL exacte que Twilio a appelée (utile derrière ngrok/proxy)."""
    if settings.webhook_base_url:
        base = settings.webhook_base_url.rstrip("/")
        return f"{base}/webhook/whatsapp"
    return str(request.url)


def _verifier_signature_twilio(request: Request, form: dict) -> None:
    """Rejette toute requête Twilio dont la signature est invalide."""
    from twilio.request_validator import RequestValidator

    if not settings.twilio_auth_token:
        logger.warning("TWILIO_AUTH_TOKEN absent : webhook Twilio refusé.")
        raise HTTPException(status_code=403, detail="Signature non vérifiable.")

    signature = request.headers.get("X-Twilio-Signature", "")
    validateur = RequestValidator(settings.twilio_auth_token)
    if not validateur.validate(_url_signature(request), form, signature):
        logger.warning(
            "signature Twilio invalide ip=%s",
            request.client.host if request.client else "?",
        )
        raise HTTPException(status_code=403, detail="Signature invalide.")


def _verifier_signature_meta(request: Request, corps: bytes) -> None:
    """Vérifie X-Hub-Signature-256 (HMAC-SHA256 du corps, app secret Meta).

    Sans WHATSAPP_APP_SECRET en .env, la vérification est ignorée (dev).
    """
    secret = settings.whatsapp_app_secret
    if not secret:
        logger.warning("WHATSAPP_APP_SECRET absent : signature Meta non vérifiée.")
        return
    signature = request.headers.get("X-Hub-Signature-256", "")
    attendue = (
        "sha256=" + hmac.new(secret.encode("utf-8"), corps, hashlib.sha256).hexdigest()
    )
    if not hmac.compare_digest(signature, attendue):
        logger.warning(
            "signature Meta invalide ip=%s",
            request.client.host if request.client else "?",
        )
        raise HTTPException(status_code=403, detail="Signature invalide.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _nombre(valeur) -> float | None:
    """Convertit un champ GPS (chaîne ou float) en float, ou None."""
    if valeur is None or valeur == "":
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Vérification Meta (GET) : hub.mode / hub.verify_token / hub.challenge
# ---------------------------------------------------------------------------


@router.get("/webhook/whatsapp")
async def verifier_webhook(request: Request) -> dict | str:
    """Validation de l'URL du webhook par Meta Cloud API."""
    params = request.query_params
    mode = params.get("hub.mode")
    jeton = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")
    if mode == "subscribe" and jeton == settings.whatsapp_verify_token:
        logger.info("webhook Meta vérifié")
        return challenge or ""
    raise HTTPException(status_code=403, detail="Vérification échouée.")


# ---------------------------------------------------------------------------
# POST : détection Meta (JSON) vs Twilio (formulaire)
# ---------------------------------------------------------------------------


@router.post("/webhook/whatsapp")
async def webhook_whatsapp(
    request: Request,
    canal: CanalTexte = Depends(get_canal),
    session: Session = Depends(get_session),
) -> dict:
    """Réception d'un message WhatsApp (Meta JSON ou Twilio form)."""
    content_type = request.headers.get("content-type", "")
    corps = await request.body()

    if "application/json" in content_type:
        return await _webhook_meta(request, corps, canal, session)
    return await _webhook_twilio(request, canal, session)


# ---------------------------------------------------------------------------
# Meta WhatsApp Cloud API
# ---------------------------------------------------------------------------


async def _webhook_meta(
    request: Request, corps: bytes, canal: CanalTexte, session: Session
) -> dict:
    """Messages JSON Meta : texte, localisation ou audio (téléchargé)."""
    _verifier_signature_meta(request, corps)

    import json as _json

    try:
        donnees = _json.loads(corps)
    except _json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="JSON invalide.") from exc

    for entree in donnees.get("entry", []):
        for changement in entree.get("changes", []):
            valeur = changement.get("value", {})
            for message in valeur.get("messages", []):
                await _traiter_message_meta(message, canal, session)

    return {"statut": "recu"}


async def _traiter_message_meta(
    message: dict, canal: CanalTexte, session: Session
) -> None:
    """Un message Meta → paramètres d'orchestrateur."""
    destinataire = message.get("from", "")
    if not destinataire:
        logger.warning("message Meta sans champ from")
        return

    type_msg = message.get("type")
    texte = None
    latitude = None
    longitude = None
    est_audio = False
    audio_bytes = None

    if type_msg == "text":
        texte = message.get("text", {}).get("body")
    elif type_msg == "location":
        loc = message.get("location", {})
        latitude = _nombre(loc.get("latitude"))
        longitude = _nombre(loc.get("longitude"))
    elif type_msg == "audio":
        est_audio = True
        media_id = message.get("audio", {}).get("id")
        if media_id:
            try:
                # Téléchargement hors thread (API réseau)
                import anyio

                from app.channels.meta_client import telecharger_media_meta

                audio_bytes, _mime = await anyio.to_thread.run_sync(
                    telecharger_media_meta, media_id
                )
                logger.info(
                    "audio Meta téléchargé msg=%s octets=%d",
                    hash_numero(destinataire),
                    len(audio_bytes),
                )
            except Exception:  # noqa: BLE001
                logger.exception("téléchargement audio Meta échoué")
                audio_bytes = None
    else:
        logger.info("type Meta ignoré : %s", type_msg)
        return

    logger.info(
        "webhook Meta from=%s type=%s gps=%s audio=%s corps=%d",
        hash_numero(destinataire),
        type_msg,
        latitude is not None,
        est_audio,
        len(texte or ""),
    )

    traiter_message(
        destinataire,
        texte=texte,
        latitude=latitude,
        longitude=longitude,
        est_audio=est_audio,
        audio_bytes=audio_bytes,
        canal=canal,
        session=session,
    )


# ---------------------------------------------------------------------------
# Twilio (phase 2, inchangé)
# ---------------------------------------------------------------------------


async def _webhook_twilio(
    request: Request, canal: CanalTexte, session: Session
) -> dict:
    """Messages formulaire Twilio."""
    form = dict(await request.form())
    _verifier_signature_twilio(request, form)

    destinataire = form.get("From", "")
    if not destinataire:
        raise HTTPException(status_code=400, detail="Champ From manquant.")

    texte = form.get("Body") or None
    latitude = _nombre(form.get("Latitude"))
    longitude = _nombre(form.get("Longitude"))
    num_media = int(form.get("NumMedia") or 0)
    media_type = form.get("MediaContentType0") or ""
    est_audio = num_media > 0 and media_type.startswith("audio")

    logger.info(
        "webhook Twilio from=%s gps=%s audio=%s media=%d corps=%d",
        hash_numero(destinataire),
        latitude is not None and longitude is not None,
        est_audio,
        num_media,
        len(texte or ""),
    )

    traiter_message(
        destinataire,
        texte=texte,
        latitude=latitude,
        longitude=longitude,
        est_audio=est_audio,
        canal=canal,
        session=session,
    )
    return {"statut": "recu"}
