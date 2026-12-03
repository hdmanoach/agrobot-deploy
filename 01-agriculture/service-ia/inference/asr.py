"""STT local : MMS-1b-all (965 M) + adapters fra / fon / yor.

- ffmpeg décode n'importe quel envoi WhatsApp (.ogg opus, .wav, .mp4…) en
  PCM 16 kHz mono ;
- l'adapter est changé à la volée (load_adapter) ; sans indice de langue,
  on transcrit en français, puis si le texte est sans indice on interroge
  les adapters locaux et on départage par confiance (voir transcrire).
"""

import logging
import subprocess

from inference import enregistrer, obtenir
from inference.langues import VERS_ISO, deviner_langue, francais_reconnu

logger = logging.getLogger("service.ia.asr")

_ECHANTILLONNAGE = 16_000


class AudioIllisible(ValueError):
    """ffmpeg n'a pas pu décoder l'audio fourni."""


def decoder_vers_pcm(audio: bytes) -> list[float]:
    """Octets (ogg/wav/mp4…) → échantillons mono 16 kHz normalisés [-1, 1].

    ffmpeg fait partie de l'image Docker ; hors Docker il doit être installé.
    """
    if not audio:
        raise AudioIllisible("audio vide")
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                "pipe:0",
                "-f",
                "f32le",
                "-ac",
                "1",
                "-ar",
                str(_ECHANTILLONNAGE),
                "pipe:1",
            ],
            input=audio,
            capture_output=True,
            timeout=30,
        )
    except FileNotFoundError as exc:  # pas de ffmpeg sur l'hôte
        raise AudioIllisible("ffmpeg absent sur le serveur") from exc
    except subprocess.TimeoutExpired as exc:
        raise AudioIllisible("décodage audio trop long") from exc
    if proc.returncode != 0 or not proc.stdout:
        raise AudioIllisible("format audio non reconnu")
    import struct

    n = len(proc.stdout) // 4
    return list(struct.unpack(f"<{n}f", proc.stdout[: n * 4]))


class _ModeleASR:
    """Wrapper paresseux autour de Wav2Vec2-CTC + adapters MMS."""

    def __init__(self) -> None:
        import torch
        from config import reglages
        from transformers import AutoModelForCTC, AutoProcessor

        self._torch = torch
        self._actif: str | None = None
        self.processor = AutoProcessor.from_pretrained(
            reglages.modele_asr, revision=reglages.revision_asr
        )
        self.model = AutoModelForCTC.from_pretrained(
            reglages.modele_asr, revision=reglages.revision_asr
        )
        self.model.eval()

    def _activer(self, iso: str) -> None:
        if self._actif == iso:
            return
        self.model.load_adapter(iso)
        self.processor.tokenizer.set_target_lang(iso)
        self._actif = iso

    def transcrire(self, pcm: list[float], iso: str) -> str:
        return self.transcrire_confiant(pcm, iso)[0]

    def transcrire_confiant(self, pcm: list[float], iso: str) -> tuple[str, float]:
        """Texte + confiance moyenne (softmax max) : sert à départager les
        adapters locaux, qui écrivent tous avec leur alphabet propre."""
        torch = self._torch
        self._activer(iso)
        inputs = self.processor(
            pcm, sampling_rate=_ECHANTILLONNAGE, return_tensors="pt"
        )
        with torch.no_grad():
            logits = self.model(**inputs).logits
        probabilites = torch.nn.functional.softmax(logits, dim=-1)
        confiance = float(probabilites.max(dim=-1).values.mean())
        ids = torch.argmax(logits, dim=-1)[0]
        return self.processor.decode(ids).strip(), confiance


def _charger() -> _ModeleASR:
    return _ModeleASR()


def _essayer(modele: "_ModeleASR", pcm: list[float], iso: str) -> tuple[str, float]:
    """Adapter → (texte, confiance) ; 1.0 pour un double sans confiance."""
    confiant = getattr(modele, "transcrire_confiant", None)
    if confiant is None:
        return modele.transcrire(pcm, iso), 1.0
    return confiant(pcm, iso)


def transcrire(audio: bytes, langue: str | None = None) -> tuple[str, str]:
    """Note vocale → (texte, langue).

    Sans indice de langue :
    1. adapter français → si le texte sent le fon/yoruba, on réessaie avec
       cet adapter ;
    2. marqueurs français nets → français (le cas le plus fréquent) ;
    3. sinon on interroge les adapters locaux : chacun écrit avec ses
       lettres caractéristiques, on retient ceux qui se reconnaissent
       eux-mêmes, et le plus confiant l'emporte (au moins égal au français).
    """
    pcm = decoder_vers_pcm(audio)
    modele = obtenir("asr")

    iso = VERS_ISO.get(langue) if langue else None
    if iso:
        texte = modele.transcrire(pcm, iso)
        if not texte:
            raise ValueError("transcription vide")
        return texte, langue

    texte_fr, conf_fr = _essayer(modele, pcm, "fra")
    devinee = deviner_langue(texte_fr)
    if devinee != "fr":
        retry = modele.transcrire(pcm, VERS_ISO[devinee])
        if retry:
            return retry, devinee

    if francais_reconnu(texte_fr):
        if not texte_fr:
            raise ValueError("transcription vide")
        return texte_fr, "fr"

    meilleur: tuple[float, str, str] | None = None
    for locale in ("fon", "yoruba"):
        essai, confiance = _essayer(modele, pcm, VERS_ISO[locale])
        if essai and deviner_langue(essai) == locale:
            if meilleur is None or confiance > meilleur[0]:
                meilleur = (confiance, essai, locale)
    if meilleur is not None and meilleur[0] >= conf_fr:
        return meilleur[1], meilleur[2]

    if not texte_fr:
        raise ValueError("transcription vide")
    return texte_fr, "fr"


# Enregistrement paresseux : l'import du module suffit, torch reste tardif
enregistrer("asr", _charger)
