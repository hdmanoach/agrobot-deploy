"""Télécharge les modèles au build de l'image Docker (puis : offline).

Exécuté par le Dockerfile via `python telecharger_modeles.py`.
Les révisions sont pinées (config) : le build est reproductible.
Chaque modèle est ensuite chargeable sans réseau (TRANSFORMERS_OFFLINE=1).
"""

import logging
import os

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("telecharger_modeles")


def telecharger() -> None:
    from config import reglages
    from transformers import (
        AutoModelForCTC,
        AutoProcessor,
        AutoTokenizer,
        VitsModel,
    )

    # 1. ASR : mms-1b-all + adapters fra / fon
    logger.info("1/4 ASR %s", reglages.modele_asr)
    processor = AutoProcessor.from_pretrained(
        reglages.modele_asr, revision=reglages.revision_asr
    )
    modele_asr = AutoModelForCTC.from_pretrained(
        reglages.modele_asr, revision=reglages.revision_asr
    )
    for iso in ("fra", "fon"):
        logger.info("  adapter %s", iso)
        modele_asr.load_adapter(iso)
        processor.tokenizer.set_target_lang(iso)
    del modele_asr, processor

    # 2. Traduction fr ↔ fon (finanfa, CTranslate2 int8)
    logger.info("2/3 traduction fon %s", reglages.modele_trad_fon)
    from huggingface_hub import snapshot_download

    chemin = snapshot_download(
        reglages.modele_trad_fon, revision=reglages.revision_trad_fon
    )
    AutoTokenizer.from_pretrained(chemin, revision=reglages.revision_trad_fon)
    del chemin

    # 3. TTS français / fon
    for nom, modele, revision in (
        ("fr", reglages.modele_tts_fr, reglages.revision_tts_fr),
        ("fon", reglages.modele_tts_fon, reglages.revision_tts_fon),
    ):
        logger.info("3/3 TTS %s %s", nom, modele)
        AutoTokenizer.from_pretrained(modele, revision=revision)
        VitsModel.from_pretrained(modele, revision=revision)

    logger.info("Tous les modèles sont dans %s", os.environ.get("HF_HOME", "?"))


if __name__ == "__main__":
    telecharger()
