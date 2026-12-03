"""Canal WhatsApp via le sandbox Twilio (API REST)."""

import logging

from twilio.rest import Client

from app.channels.base import CanalTexte
from app.config import settings
from app.observability.http import service_call
from app.utils import hash_numero

logger = logging.getLogger("app.channels.twilio")


class TwilioWhatsAppClient(CanalTexte):
    """Envoi de messages WhatsApp avec Twilio (Cloud API ou sandbox)."""

    def __init__(
        self,
        account_sid: str | None = None,
        auth_token: str | None = None,
        from_number: str | None = None,
    ) -> None:
        sid = account_sid or settings.twilio_account_sid
        token = auth_token or settings.twilio_auth_token
        self._from = from_number or settings.twilio_whatsapp_number
        self._client = Client(sid, token)

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        """Appel REST Twilio. Le numéro n'est jamais loggé en clair."""
        service_call(
            lambda: self._client.messages.create(
                from_=self._from,
                to=destinataire,
                body=texte,
            ),
            stage="WHATSAPP_TWILIO_TEXTE",
            service="twilio",
            host="api.twilio.com",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        logger.info(
            "WhatsApp envoyé à=%s longueur=%d", hash_numero(destinataire), len(texte)
        )

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        """Twilio exige une URL publique pour le média → non supporté.

        Le texte a déjà été envoyé par l'orchestrateur : on lève simplement
        (aucun doublon) et il se contente du texte.
        """
        raise NotImplementedError("audio Twilio sans URL publique")
