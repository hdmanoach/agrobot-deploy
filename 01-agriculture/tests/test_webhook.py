"""Tests du webhook : signature Twilio et cas de traitement."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from twilio.request_validator import RequestValidator

from app.channels.base import CanalTexte
from app.config import settings
from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.db.session import get_session
from app.main import app
from app.routes.webhook import get_canal
from app.services.orchestrateur import _oublier_positions

URL_WEBHOOK = "http://testserver/webhook/whatsapp"
TOKEN_TEST = "jeton_twilio_de_test"


class FauxCanal(CanalTexte):
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        self.messages.append((destinataire, texte))


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def donnees(session):
    bohicon = Commune(nom="Bohicon", latitude=6.63, longitude=2.08)
    session.add(bohicon)
    session.flush()
    marche = Marche(
        nom="Marché de Bohicon", commune_id=bohicon.id, latitude=6.63, longitude=2.08
    )
    soja = Produit(nom="soja", synonymes_fr="soja")
    session.add_all([marche, soja])
    session.flush()
    session.add(
        RelevePrix(
            produit_id=soja.id,
            marche_id=marche.id,
            prix_fcfa=400,
            unite="kg",
            date_releve=date(2026, 11, 18),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.commit()


@pytest.fixture
def client(session, monkeypatch):
    """Client de test : session en mémoire + faux canal + jeton Twilio connu."""
    monkeypatch.setattr(settings, "twilio_auth_token", TOKEN_TEST)
    monkeypatch.setattr(settings, "webhook_base_url", "")
    canal = FauxCanal()
    _oublier_positions()

    def _session():
        yield session

    def _canal():
        return canal

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_canal] = _canal
    with TestClient(app) as c:
        c.canal = canal  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    _oublier_positions()


def _signature(params: dict) -> str:
    return RequestValidator(TOKEN_TEST).compute_signature(URL_WEBHOOK, params)


def test_signature_invalide_rejetee(client, donnees):
    """Une signature absente ou fausse → 403, aucun traitement."""
    params = {"Body": "prix soja Bohicon", "From": "whatsapp:+22990000001"}
    r = client.post("/webhook/whatsapp", data=params)
    assert r.status_code == 403

    r = client.post(
        "/webhook/whatsapp",
        data=params,
        headers={"X-Twilio-Signature": "n_importe_quoi"},
    )
    assert r.status_code == 403
    assert client.canal.messages == []


def test_message_texte_valide(client, donnees):
    """Signature correcte + « prix soja Bohicon » → 200 et réponse envoyée."""
    params = {
        "Body": "prix soja Bohicon",
        "From": "whatsapp:+22990000001",
        "NumMedia": "0",
    }
    r = client.post(
        "/webhook/whatsapp",
        data=params,
        headers={"X-Twilio-Signature": _signature(params)},
    )
    assert r.status_code == 200
    assert r.json() == {"statut": "recu"}
    assert len(client.canal.messages) == 1
    destinataire, texte = client.canal.messages[0]
    assert destinataire == "whatsapp:+22990000001"
    assert "400 FCFA" in texte
    assert "DONNEES_TEST" in texte


def test_audio_repond_bientot(client, donnees):
    """Message audio → réponse « bientôt », signature valide."""
    params = {
        "Body": "",
        "From": "whatsapp:+22990000001",
        "NumMedia": "1",
        "MediaUrl0": "https://api.twilio.com/medias/fake.ogg",
        "MediaContentType0": "audio/ogg",
    }
    r = client.post(
        "/webhook/whatsapp",
        data=params,
        headers={"X-Twilio-Signature": _signature(params)},
    )
    assert r.status_code == 200
    assert "vocales" in client.canal.messages[0][1]


def test_position_gps(client, donnees):
    """La GPS ne remplace pas la commune demandée avant la recherche de prix."""
    params_gps = {
        "Body": "",
        "From": "whatsapp:+22990000001",
        "Latitude": "6.63",
        "Longitude": "2.08",
        "NumMedia": "0",
    }
    r = client.post(
        "/webhook/whatsapp",
        data=params_gps,
        headers={"X-Twilio-Signature": _signature(params_gps)},
    )
    assert r.status_code == 200

    params_texte = {
        "Body": "prix soja",
        "From": "whatsapp:+22990000001",
        "NumMedia": "0",
    }
    r = client.post(
        "/webhook/whatsapp",
        data=params_texte,
        headers={"X-Twilio-Signature": _signature(params_texte)},
    )
    assert r.status_code == 200
    assert "commune" in client.canal.messages[-1][1].lower()

    params_commune = {
        "Body": "Bohicon",
        "From": "whatsapp:+22990000001",
        "NumMedia": "0",
    }
    r = client.post(
        "/webhook/whatsapp",
        data=params_commune,
        headers={"X-Twilio-Signature": _signature(params_commune)},
    )
    assert r.status_code == 200
    assert "400 FCFA" in client.canal.messages[-1][1]
