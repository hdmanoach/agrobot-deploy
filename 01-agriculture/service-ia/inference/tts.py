"""TTS local : MMS-TTS (VITS, 36 M) pour fra / fon / yor → OGG Opus.

Sortie OGG/Opus (format des notes vocales WhatsApp) via ffmpeg, à partir
du WAV 16 kHz produit par le modèle.
"""

import logging
import subprocess

# Enregistre tts_fr_piper (Piper siwis) : préféré pour le français.
import inference.tts_piper  # noqa: F401
from config import reglages
from inference import enregistrer, obtenir

logger = logging.getLogger("service.ia.tts")

_MODELES = {
    "fr": ("tts_fr", lambda: reglages.modele_tts_fr, lambda: reglages.revision_tts_fr),
    "fon": (
        "tts_fon",
        lambda: reglages.modele_tts_fon,
        lambda: reglages.revision_tts_fon,
    ),
    "yoruba": (
        "tts_yor",
        lambda: reglages.modele_tts_yor,
        lambda: reglages.revision_tts_yor,
    ),
}


class LangueNonSupportee(ValueError):
    """Pas de modèle TTS pour cette langue."""


class _ModeleTTS:
    """VITS MMS-TTS : texte → forme d'onde 16 kHz."""

    def __init__(self, modele: str, revision: str) -> None:
        from transformers import AutoTokenizer, VitsModel

        self.tokenizer = AutoTokenizer.from_pretrained(modele, revision=revision)
        self.model = VitsModel.from_pretrained(modele, revision=revision)
        self.model.eval()
        self.echantillonnage = int(self.model.config.sampling_rate)

    def synthetiser(self, texte: str) -> tuple[bytes, int]:
        """Texte → (WAV brut s16le mono, fréquence)."""
        import torch

        entree = self.tokenizer(texte, return_tensors="pt")
        with torch.no_grad():
            forme = self.model(**entree).waveform
        pcm = forme.squeeze().cpu().numpy()
        import struct

        entiers = [max(-32767, min(32767, int(v * 32767))) for v in pcm]
        return struct.pack(f"<{len(entiers)}h", *entiers), self.echantillonnage


def _wav_vers_ogg(wav: bytes, frequence: int) -> bytes:
    """WAV s16le → OGG Opus (ffmpeg requis, présent dans l'image)."""
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "s16le",
                "-ar",
                str(frequence),
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-c:a",
                "libopus",
                "-b:a",
                "32k",
                "-f",
                "ogg",
                "pipe:1",
            ],
            input=wav,
            capture_output=True,
            timeout=30,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffmpeg absent sur le serveur") from exc
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("encodage OGG impossible")
    return proc.stdout


def _fabricant(cle: str, id_variable, revision_variable) -> None:
    def _charger() -> _ModeleTTS:
        return _ModeleTTS(id_variable(), revision_variable())

    enregistrer(cle, _charger)


def synthetiser(texte: str, langue: str) -> bytes:
    """Texte → octets audio OGG Opus pour WhatsApp.

    Français : Piper d'abord (~0,5 s), repli MMS-TTS si Piper échoue.
    Fon / yoruba : MMS-TTS (pas d'équivalent Piper pour ces langues).
    """
    entree = _MODELES.get(langue)
    if entree is None:
        raise LangueNonSupportee(f"TTS indisponible pour « {langue} ».")
    if not texte.strip():
        raise ValueError("texte vide")
    cle = entree[0]
    if langue == "fr":
        try:
            modele_piper = obtenir("tts_fr_piper")
            wav, frequence = modele_piper.synthetiser(texte)
            return _wav_vers_ogg(wav, frequence)
        except Exception as exc:  # noqa: BLE001 — repli MMS si Piper absent
            logger.warning("Piper indisponible → repli MMS fr : %s", exc)
    modele: _ModeleTTS = obtenir(cle)
    wav, frequence = modele.synthetiser(texte)
    return _wav_vers_ogg(wav, frequence)


for _cle, _id_variable, _revision_variable in _MODELES.values():
    _fabricant(_cle, _id_variable, _revision_variable)
