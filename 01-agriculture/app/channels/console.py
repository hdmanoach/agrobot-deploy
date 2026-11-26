"""Canal de développement : journalise au lieu d'envoyer (aucune API requise)."""

import logging

from app.channels.base import CanalTexte
from app.utils import hash_numero

logger = logging.getLogger("app.channels.console")


class ConsoleCanal(CanalTexte):
    """Affiche les réponses dans les logs — utile hors Meta/Twilio."""

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        logger.info("→ texte à %s :\n%s", hash_numero(destinataire), texte)

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        logger.info(
            "→ audio à %s : %d octets (%s)",
            hash_numero(destinataire),
            len(audio),
            mime_type,
        )
