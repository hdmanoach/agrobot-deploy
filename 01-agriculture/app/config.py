"""Configuration par variables d'environnement (.env). Jamais de clé en dur."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Racine du projet (dossier qui contient app/)
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    """Lecture de .env et de variables d'environnement du système."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SQLite en dev ; PostgreSQL/Supabase via DATABASE_URL (pooler :6543)
    database_url: str = f"sqlite:///{DATA_DIR / 'poc.db'}"
    rayon_recherche_km: float = 50.0
    delai_prix_ancien_jours: int = 7

    # WhatsApp / Twilio (jamais de clé dans le code)
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    # Numéro sandbox Twilio par défaut (à remplacer par le vôtre)
    twilio_whatsapp_number: str = "whatsapp:+14155238886"
    # URL publique du webhook (optionnel, utile derrière ngrok)
    webhook_base_url: str = ""

    # Meta WhatsApp Cloud API (phase 3)
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = "poc-verify"
    whatsapp_app_secret: str = ""

    # LLM : Google Gemini (gratuit) pour les phrases complexes
    gemini_api_key: str = ""
    # auto = mots-clés puis LLM si manque ; mots-cles ; llm
    extraction_mode: str = "auto"

    # Hugging Face Inference API (STT / traduction / TTS)
    hf_token: str = ""

    # AgroFlux Bénin (référentiel public + API prix avec clé)
    agroflux_base_url: str = "https://agrofluxdata.com"
    # Clé gratuite demandée sur /api/access — sans clé : référentiel seul
    agroflux_api_key: str = ""

    # Traces de démonstration — les contenus texte restent désactivés par défaut.
    trace_token: str = ""
    trace_retention_days: int = 7
    trace_log_content: bool = False
    gemini_rpm_max: int = 15
    hf_req_jour_max: int = 1000

    # Service IA local (STT / traduction / TTS hors ligne) — Option B
    # URL publique du tunnel cloudflared ; vide = service désactivé (repli HF/Gemini)
    ai_service_url: str = ""
    ai_service_key: str = ""
    # 90 s : le 1er appel STT charge le modèle à froid (>30 s sous charge disque)
    ai_timeout_s: float = 90.0
    ai_retries: int = 1
    # Après un échec définitif, on n'appelle plus le service pendant N secondes
    ai_disjoncteur_s: float = 60.0
    # Précharger les modèles au démarrage de l'API (POST /admin/prechauffer)
    ai_prechauffer: bool = False


settings = Settings()
