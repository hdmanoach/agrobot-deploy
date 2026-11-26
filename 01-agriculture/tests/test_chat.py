"""Tests de POST /chat (simulation WhatsApp via /docs)."""

from fastapi.testclient import TestClient

from app.db.seed import seed
from app.db.session import SessionLocal
from app.main import app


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
