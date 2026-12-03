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
        AutoModelForSeq2SeqLM,
        AutoProcessor,
        AutoTokenizer,
        VitsModel,
    )

    # 1. ASR : mms-1b-all + adapters fra / fon / yor
    logger.info("1/4 ASR %s", reglages.modele_asr)
    processor = AutoProcessor.from_pretrained(
        reglages.modele_asr, revision=reglages.revision_asr
    )
    modele_asr = AutoModelForCTC.from_pretrained(
        reglages.modele_asr, revision=reglages.revision_asr
    )
    for iso in ("fra", "fon", "yor"):
        logger.info("  adapter %s", iso)
        modele_asr.load_adapter(iso)
        processor.tokenizer.set_target_lang(iso)
    del modele_asr, processor

    # 2. Traduction yoruba ↔ fr (NLLB-200)
    logger.info("2/4 traduction yor %s", reglages.modele_trad_yor)
    AutoTokenizer.from_pretrained(
        reglages.modele_trad_yor, revision=reglages.revision_trad_yor
    )
    AutoModelForSeq2SeqLM.from_pretrained(
        reglages.modele_trad_yor, revision=reglages.revision_trad_yor
    )

    # 3. Traduction fr ↔ fon (finanfa, CTranslate2 int8)
    logger.info("3/4 traduction fon %s", reglages.modele_trad_fon)
    from huggingface_hub import snapshot_download

    chemin = snapshot_download(
        reglages.modele_trad_fon, revision=reglages.revision_trad_fon
    )
    AutoTokenizer.from_pretrained(chemin, revision=reglages.revision_trad_fon)
    del chemin

    # 4. TTS fra / fon / yor
    for nom, modele, revision in (
        ("fr", reglages.modele_tts_fr, reglages.revision_tts_fr),
        ("fon", reglages.modele_tts_fon, reglages.revision_tts_fon),
        ("yoruba", reglages.modele_tts_yor, reglages.revision_tts_yor),
    ):
        logger.info("4/4 TTS %s %s", nom, modele)
        AutoTokenizer.from_pretrained(modele, revision=revision)
        VitsModel.from_pretrained(modele, revision=revision)

    logger.info("Tous les modèles sont dans %s", os.environ.get("HF_HOME", "?"))


if __name__ == "__main__":
    telecharger()
