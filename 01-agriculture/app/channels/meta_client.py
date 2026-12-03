"""Canal WhatsApp via la Meta WhatsApp Cloud API (Graph API).

Envoi texte + audio (.ogg) et téléchargement des médias entrants.
"""

import logging

from app.channels.base import CanalTexte
from app.config import settings
from app.observability.http import ExternalCall, get_http_client, observed_http_request
from app.utils import hash_numero

logger = logging.getLogger("app.channels.meta")

GRAPH_BASE = "https://graph.facebook.com/v21.0"


class MetaWhatsAppClient(CanalTexte):
    """Envoi via Graph API Meta (token + phone_number_id en .env)."""

    def __init__(
        self,
        token: str | None = None,
        phone_number_id: str | None = None,
    ) -> None:
        self._token = token or settings.whatsapp_token
        self._phone_number_id = phone_number_id or settings.whatsapp_phone_number_id
        if not self._token or not self._phone_number_id:
            raise ValueError(
                "WHATSAPP_TOKEN et WHATSAPP_PHONE_NUMBER_ID sont requis "
                "pour le canal Meta."
            )

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token}"}

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        """POST /messages type=text."""
        payload = {
            "messaging_product": "whatsapp",
            "to": _nettoyer_numero(destinataire),
            "type": "text",
            "text": {"body": texte},
        }
        url = f"{GRAPH_BASE}/{self._phone_number_id}/messages"
        reponse = observed_http_request(
            get_http_client(),
            "POST",
            url,
            call=ExternalCall(
                stage="WHATSAPP_META_TEXTE",
                service="meta",
                host=url,
                data_type="json",
                size_bytes=len(texte.encode("utf-8")),
            ),
            json=payload,
            headers=self._headers(),
            timeout=30.0,
        )
        reponse.raise_for_status()
        logger.info(
            "Meta texte envoyé à=%s longueur=%d",
            hash_numero(destinataire),
            len(texte),
        )

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        """Upload du média puis envoi type=audio."""
        media_id = self._uploader_audio(audio, mime_type)
        payload = {
            "messaging_product": "whatsapp",
            "to": _nettoyer_numero(destinataire),
            "type": "audio",
            "audio": {"id": media_id},
        }
        url = f"{GRAPH_BASE}/{self._phone_number_id}/messages"
        reponse = observed_http_request(
            get_http_client(),
            "POST",
            url,
            call=ExternalCall(
                stage="WHATSAPP_META_AUDIO",
                service="meta",
                host=url,
                data_type="json",
                size_bytes=len(audio),
                mime_type=mime_type or "audio/ogg",
            ),
            json=payload,
            headers=self._headers(),
            timeout=60.0,
        )
        reponse.raise_for_status()
        logger.info(
            "Meta audio envoyé à=%s octets=%d", hash_numero(destinataire), len(audio)
        )

    def _uploader_audio(self, audio: bytes, mime_type: str) -> str:
        """Upload multipart vers /media → media_id."""
        url = f"{GRAPH_BASE}/{self._phone_number_id}/media"
        reponse = observed_http_request(
            get_http_client(),
            "POST",
            url,
            call=ExternalCall(
                stage="WHATSAPP_META_UPLOAD",
                service="meta",
                host=url,
                data_type="audio",
                size_bytes=len(audio),
                mime_type=mime_type or "audio/ogg",
            ),
            headers=self._headers(),
            data={
                "messaging_product": "whatsapp",
                "type": mime_type or "audio/ogg",
            },
            files={"file": ("reponse.ogg", audio, mime_type or "audio/ogg")},
            timeout=60.0,
        )
        reponse.raise_for_status()
        return reponse.json()["id"]


def _nettoyer_numero(destinataire: str) -> str:
    """Meta attend uniquement les chiffres (sans « whatsapp:+ »)."""
    return destinataire.replace("whatsapp:", "").replace("+", "").strip()


def telecharger_media_meta(
    media_id: str, token: str | None = None
) -> tuple[bytes, str]:
    """Télécharge un média entrant Meta → (octets, mime_type).

    1. GET /{media_id} → URL de téléchargement + type ;
    2. GET de cette URL → le binaire (.ogg pour une note vocale).
    """
    jeton = token or settings.whatsapp_token
    if not jeton:
        raise ValueError("WHATSAPP_TOKEN requis pour télécharger un média Meta.")
    headers = {"Authorization": f"Bearer {jeton}"}
    client = get_http_client()
    meta_url = f"{GRAPH_BASE}/{media_id}"
    meta = observed_http_request(
        client,
        "GET",
        meta_url,
        call=ExternalCall(
            stage="WHATSAPP_META_MEDIA_INFO",
            service="meta",
            host=meta_url,
            data_type="json",
        ),
        headers=headers,
        timeout=60.0,
    )
    meta.raise_for_status()
    infos = meta.json()
    url = infos["url"]
    mime = infos.get("mime_type", "application/octet-stream")
    fichier = observed_http_request(
        client,
        "GET",
        url,
        call=ExternalCall(
            stage="WHATSAPP_META_MEDIA_DOWNLOAD",
            service="meta",
            host=url,
            data_type="audio",
            mime_type=mime,
        ),
        headers=headers,
        timeout=60.0,
    )
    fichier.raise_for_status()
    return fichier.content, mime
