"""Tests du webhook Meta Cloud API (JSON + vérification GET)."""

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.channels.base import CanalTexte
from app.config import settings
from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.db.session import get_session
from app.main import app
from app.routes.webhook import get_canal
from app.services.orchestrateur import _oublier_positions

URL = "http://testserver/webhook/whatsapp"
APP_SECRET = "secret_app_meta_de_test"


class FauxCanal(CanalTexte):
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []
        self.audios: list[tuple[str, bytes, str]] = []

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        self.messages.append((destinataire, texte))

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        self.audios.append((destinataire, audio, mime_type))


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
            date_releve=__import__("datetime").date(2026, 11, 18),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.commit()


@pytest.fixture
def client(session, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_app_secret", APP_SECRET)
    monkeypatch.setattr(settings, "whatsapp_verify_token", "poc-verify")
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
    canal = FauxCanal()
    _oublier_positions()

    def _session():
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_canal] = lambda: canal
    with TestClient(app) as c:
        c.canal = canal  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    _oublier_positions()


def _meta_payload(messages: list[dict]) -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": messages}}]}],
        }
    ).encode()


def _meta_headers(corps: bytes) -> dict:
    signature = (
        "sha256=" + hmac.new(APP_SECRET.encode(), corps, hashlib.sha256).hexdigest()
    )
    return {
        "content-type": "application/json",
        "X-Hub-Signature-256": signature,
    }


def test_verification_get(client):
    """Meta vérifie l'URL : bon jeton → challenge, mauvais → 403."""
    r = client.get(
        "/webhook/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "poc-verify",
            "hub.challenge": "def456",
        },
    )
    assert r.status_code == 200
    assert "def456" in r.text

    r = client.get(
        "/webhook/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "mauvais",
            "hub.challenge": "x",
        },
    )
    assert r.status_code == 403


def test_signature_meta_invalide_rejetee(client, donnees):
    """X-Hub-Signature-256 incorrecte → 403, aucun message envoyé."""
    corps = _meta_payload(
        [{"type": "text", "from": "22990000001", "text": {"body": "prix soja Bohicon"}}]
    )
    r = client.post(
        "/webhook/whatsapp",
        content=corps,
        headers={
            "content-type": "application/json",
            "X-Hub-Signature-256": "sha256=factice",
        },
    )
    assert r.status_code == 403
    assert client.canal.messages == []


def test_message_texte_meta(client, donnees):
    """JSON valide + bonne signature → comparatif renvoyé."""
    corps = _meta_payload(
        [{"type": "text", "from": "22990000001", "text": {"body": "prix soja Bohicon"}}]
    )
    r = client.post("/webhook/whatsapp", content=corps, headers=_meta_headers(corps))
    assert r.status_code == 200
    assert r.json() == {"statut": "recu"}
    assert len(client.canal.messages) == 1
    destinataire, texte = client.canal.messages[0]
    assert destinataire == "22990000001"
    assert "400 FCFA" in texte
    assert "DONNEES_TEST" in texte


def test_message_localisation_meta(client, donnees):
    """Localisation Meta → coordonnées transmises à l'orchestrateur."""
    corps = _meta_payload(
        [
            {
                "type": "location",
                "from": "22990000001",
                "location": {"latitude": 6.63, "longitude": 2.08},
            }
        ]
    )
    r = client.post("/webhook/whatsapp", content=corps, headers=_meta_headers(corps))
    assert r.status_code == 200
    assert "produit" in client.canal.messages[0][1].lower()


def test_message_audio_meta_chaine_complete(client, donnees, monkeypatch):
    """Audio Meta → téléchargement mocké → STT mocké → réponse vocale."""
    from app.channels import meta_client

    # 1. Téléchargement du média mocké (octets factices)
    monkeypatch.setattr(
        meta_client,
        "telecharger_media_meta",
        lambda media_id, token=None: (b"OGG_FACTICE", "audio/ogg"),
    )
    # Le webhook importe la fonction dans la fonction → on monkeypatch l'endroit
    # où elle est résolue : app.channels.meta_client.telecharger_media_meta
    import app.routes.webhook as webhook_mod

    # 2. STT mocké : la note vocale dit « prix soja Bohicon »
    import app.services.traduction_voix as tv

    monkeypatch.setattr(
        tv, "stt", lambda audio, langue=None: ("prix soja Bohicon", "fr")
    )
    monkeypatch.setattr(tv, "detecter_langue", lambda texte: "fr")

    corps = _meta_payload(
        [
            {
                "type": "audio",
                "from": "22990000001",
                "audio": {"id": "MEDIA123", "mime_type": "audio/ogg"},
            }
        ]
    )
    r = client.post("/webhook/whatsapp", content=corps, headers=_meta_headers(corps))
    assert r.status_code == 200

    # La réponse doit être un audio (TTS échoue sans HF → repli texte acceptable)
    if client.canal.audios:
        destinataire, audio, mime = client.canal.audios[0]
        assert destinataire == "22990000001"
    else:
        # Repli texte autorisé sans token HF/TTS
        assert "400 FCFA" in client.canal.messages[0][1]
