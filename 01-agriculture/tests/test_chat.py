"""Tests de POST /chat (simulation WhatsApp via /docs)."""

import base64

from fastapi.testclient import TestClient

from app.db.seed import seed
from app.db.session import SessionLocal
from app.main import app
from app.services import traduction_voix as tv


def _client() -> TestClient:
    with SessionLocal() as s:
        seed(s)
    return TestClient(app)


def test_chat_prix_soja_bohicon():
    client = _client()
    r = client.post("/chat", json={"message": "prix soja Bohicon"})
    assert r.status_code == 200
    body = r.json()
    assert body["reponse"]  # jamais vide
    assert "soja" in body["reponse"].lower() or "FCFA" in body["reponse"]


def test_chat_message_vide_accueil():
    client = _client()
    r = client.post("/chat", json={"message": ""})
    assert r.status_code == 200
    assert r.json()["reponse"]


def test_chat_produit_inconnu_demande_precision():
    client = _client()
    r = client.post("/chat", json={"message": "prix de la fusée lunaire"})
    assert r.status_code == 200
    # jamais de prix inventé → message de précision
    assert r.json()["reponse"]


def test_chat_avec_gps():
    client = _client()
    r = client.post(
        "/chat",
        json={"message": "prix du maïs", "latitude": 6.63, "longitude": 2.08},
    )
    assert r.status_code == 200
    assert r.json()["reponse"]


def test_chat_renvoie_audio_si_tts_disponible(monkeypatch):
    """Chaque sortie peut porter un vocal (base64) en plus du texte FR."""
    monkeypatch.setattr(tv, "tts", lambda texte, langue: b"OGG_REPONSE")
    client = _client()
    r = client.post("/chat", json={"message": "prix soja Bohicon"})
    assert r.status_code == 200
    body = r.json()
    assert body["reponse_audio"] is True
    assert body["audio_reponse_base64"] == base64.b64encode(b"OGG_REPONSE").decode()
    assert body["audio_reponse_mime"] == "audio/ogg"
    # le texte reste affiché en français
    assert "FCFA" in body["reponse"]


def test_chat_sans_tts_texte_seul(monkeypatch):
    """TTS en échec → réponse texte seule, jamais d'erreur."""

    def _boom(texte, langue):
        raise RuntimeError("TTS hors service")

    monkeypatch.setattr(tv, "tts", _boom)
    client = _client()
    r = client.post("/chat", json={"message": "prix soja Bohicon"})
    assert r.status_code == 200
    body = r.json()
    assert body["reponse"]
    assert body["reponse_audio"] is False
    assert body["audio_reponse_base64"] is None
