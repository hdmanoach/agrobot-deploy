"""Isolation réseau des tests : aucune clé externe active par défaut.

Un test qui a besoin de Gemini/HF doit le dire explicitement :
    monkeypatch.setattr(settings, "gemini_api_key", "cle-de-test")
et mocker la fonction d'appel (llm / traduction_voix).
"""

import os
import tempfile

# BDD locale jetable : DOIT précéder l'import d'app.config (l'engine se crée
# à l'import) — sans cela, le DATABASE_URL du .env (Supabase) ralentit/grille
# les tests sur le réseau distant.
os.environ["DATABASE_URL"] = (
    f"sqlite:///{tempfile.mkdtemp(prefix='agrobot-tests-')}/poc.db"
)

import pytest  # noqa: E402

from app.config import settings  # noqa: E402


@pytest.fixture(autouse=True)
def _cles_externes_inactives(monkeypatch):
    """Vide les clés réseau sauf si le test les redéfinit après (ordre : autouse = premier)."""
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "hf_token", "")
    monkeypatch.setattr(settings, "agroflux_api_key", "")
    monkeypatch.setattr(settings, "whatsapp_token", "")
    monkeypatch.setattr(settings, "twilio_auth_token", "")
    # Service IA local : désactivé par défaut (un test l'active explicitement)
    monkeypatch.setattr(settings, "ai_service_url", "")
    monkeypatch.setattr(settings, "ai_service_key", "")
    # Mode déterministe : pas d'appel LLM résiduel
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
