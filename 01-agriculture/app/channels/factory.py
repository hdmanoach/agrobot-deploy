"""Fabrique de canal : Meta si configuré, sinon Twilio, sinon console."""

import logging

from app.channels.base import CanalTexte
from app.channels.console import ConsoleCanal
from app.config import settings

logger = logging.getLogger("app.channels")


def creer_canal() -> CanalTexte:
    """Retourne le canal d'envoi selon la configuration (.env).

    Priorité : Meta WhatsApp Cloud API → Twilio → console (dev).
    """
    if settings.whatsapp_token and settings.whatsapp_phone_number_id:
        from app.channels.meta_client import MetaWhatsAppClient

        return MetaWhatsAppClient()

    if settings.twilio_account_sid and settings.twilio_auth_token:
        from app.channels.twilio_client import TwilioWhatsAppClient

        return TwilioWhatsAppClient()

    logger.warning(
        "Aucun canal configuré (Meta/Twilio) : canal console activé "
        "(aucun envoi réel)."
    )
    return ConsoleCanal()
