"""Isolation réseau des tests : aucune clé externe active par défaut.

Un test qui a besoin de Gemini/HF doit le dire explicitement :
    monkeypatch.setattr(settings, "gemini_api_key", "cle-de-test")
et mocker la fonction d'appel (llm / traduction_voix).
"""

import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def _cles_externes_inactives(monkeypatch):
    """Vide les clés réseau sauf si le test les redéfinit après (ordre : autouse = premier)."""
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "hf_token", "")
    monkeypatch.setattr(settings, "agroflux_api_key", "")
    monkeypatch.setattr(settings, "whatsapp_token", "")
    monkeypatch.setattr(settings, "twilio_auth_token", "")
    # Mode déterministe : pas d'appel LLM résiduel
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
