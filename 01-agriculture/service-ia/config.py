"""Configuration du service IA par variables d'environnement (.env).

Jamais de clé en dur : SERVICE_IA_CLE vient de l'environnement.
"""

from pathlib import Path
from tempfile import gettempdir

from pydantic_settings import BaseSettings, SettingsConfigDict


class ReglagesIA(BaseSettings):
    """Réglages du service (env + .env du répertoire courant)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Sécurité : clé exigée sur tous les endpoints métier ; vide = tout 401
    service_ia_cle: str = ""

    # Limites
    taille_max_octets: int = 2 * 1024 * 1024  # 2 Mo
    duree_max_s: int = 30
    ai_max_concurrent: int = 1
    ai_attente_s: float = 20.0  # attente max sur la sémaphore avant 503
    requetes_par_minute: int = 60

    # Cache disque (gettempdir() = /tmp sous Linux, sans chemin codé en dur)
    cache_dir: Path = Path(gettempdir()) / "agrobot-ia"
    cache_ttl_s: int = 3600

    # Modèles (téléchargés au build, offline ensuite)
    modele_asr: str = "facebook/mms-1b-all"
    modele_trad_yor: str = "facebook/nllb-200-distilled-600M"
    modele_trad_fon: str = "finanfa-tech/nllb-fr-fon-v1"
    modele_tts_fr: str = "facebook/mms-tts-fra"
    modele_tts_fon: str = "facebook/mms-tts-fon"
    modele_tts_yor: str = "facebook/mms-tts-yor"
    # Piper fr_FR (siwis-medium) : synthèse ~0,5 s (MMS fr = ~9 s sur CPU)
    modele_piper_fr: str = "/models/piper/fr_FR-siwis-medium.onnx"

    # Révisions pinées (SHA Hugging Face) : builds reproductibles + bandit B615
    revision_asr: str = "3d33597edbdaaba14a8e858e2c8caa76e3cec0cd"
    revision_trad_yor: str = "f8d333a098d19b4fd9a8b18f94170487ad3f821d"
    revision_trad_fon: str = "c152a815e5b77617b205cf5ea818bf995b2d896f"
    revision_tts_fr: str = "5806d92d6247218c0e81e5f1a7462f6f636f70a2"
    revision_tts_fon: str = "b2ea765ae302ce62329221efe6e6dec928c60b97"
    revision_tts_yor: str = "d359e06b481cb5402e2e4215475b90c07a3f12e2"

    # Préchauffage au démarrage (optionnel, lourd)
    prechauffer_demarrage: bool = False


reglages = ReglagesIA()
