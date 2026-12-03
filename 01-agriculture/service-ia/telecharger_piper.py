"""Télécharge le modèle TTS Piper fr_FR (siwis-medium, ~63 Mo) au build.

Couche Docker DÉDIÉE (voir Dockerfile) : changer ce script n'invalide pas la
couche des ~9 Go de modèles Hugging Face téléchargés par `telecharger_modeles.py`.
"""

import logging
import os
import shutil

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("telecharger_piper")


def telecharger() -> None:
    from config import reglages
    from huggingface_hub import hf_hub_download

    dossier = os.path.dirname(reglages.modele_piper_fr)
    os.makedirs(dossier, exist_ok=True)
    for nom_fichier in ("fr_FR-siwis-medium.onnx", "fr_FR-siwis-medium.onnx.json"):
        logger.info("Piper %s", nom_fichier)
        chemin = hf_hub_download(
            "rhasspy/piper-voices",
            f"fr/fr_FR/siwis/medium/{nom_fichier}",
            local_dir=os.path.join(dossier, "_dl"),
        )
        shutil.move(chemin, os.path.join(dossier, nom_fichier))
    shutil.rmtree(os.path.join(dossier, "_dl"), ignore_errors=True)
    logger.info("Piper prêt : %s", reglages.modele_piper_fr)


if __name__ == "__main__":
    telecharger()
