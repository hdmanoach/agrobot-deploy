"""Canal de simulation : capture les réponses au lieu d'envoyer (tests /docs)."""

from app.channels.base import CanalTexte


class SimulationCanal(CanalTexte):
    """Mémorise texte/audio — utilisé par POST /chat pour afficher la réponse."""

    def __init__(self) -> None:
        self.textes: list[str] = []
        self.audios: list[bytes] = []

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        self.textes.append(texte)

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        self.audios.append(audio)

    @property
    def derniere_reponse(self) -> str:
        if self.textes:
            return self.textes[-1]
        if self.audios:
            return f"[réponse vocale : {len(self.audios[-1])} octets]"
        return ""
