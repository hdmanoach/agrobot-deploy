"""TTS français Piper (siwis-medium) : ~0,5 s sur CPU contre ~9 s pour MMS.

Le modèle (onnx ~63 Mo) est téléchargé au build par `telecharger_modeles.py`.
Inscrit sous la clé `tts_fr_piper` : `inference.tts` le préfère pour le
français et retombe sur MMS-TTS si Piper est indisponible.
"""

import io
import logging
import wave

from config import reglages
from inference import enregistrer

logger = logging.getLogger("service.ia.tts_piper")


class _ModelePiper:
    """PiperVoice chargé une fois (via le registre d'inference)."""

    def __init__(self) -> None:
        from piper import PiperVoice

        self._voix = PiperVoice.load(reglages.modele_piper_fr)

    def synthetiser(self, texte: str) -> tuple[bytes, int]:
        """Texte → (WAV s16le mono, fréquence)."""
        tampon = io.BytesIO()
        with wave.open(tampon, "wb") as fichier:
            self._voix.synthesize_wav(texte, fichier)
        tampon.seek(0)
        with wave.open(tampon, "rb") as fichier:
            wav = fichier.readframes(fichier.getnframes())
            frequence = fichier.getframerate()
        return wav, frequence


def _fabricant() -> None:
    def _charger() -> _ModelePiper:
        return _ModelePiper()

    enregistrer("tts_fr_piper", _charger)


_fabricant()
