"""Interface de canal d'envoi : tout canal (Twilio, Meta…) l'implémente."""

from abc import ABC, abstractmethod


class CanalTexte(ABC):
    """Canal de messagerie WhatsApp (texte + audio)."""

    @abstractmethod
    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        """Envoie un message texte au destinataire.

        destinataire : identifiant canal complet, tel que reçu du webhook.
        texte : message déjà rédigé (comparatif, question, erreur…).
        """

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        """Envoie un fichier audio (réponse vocale).

        Non-abstraite : un canal sans audio peut lever NotImplementedError ;
        l'orchestrateur retombe alors sur le texte.
        """
        raise NotImplementedError(f"Audio non supporté par {type(self).__name__}")
