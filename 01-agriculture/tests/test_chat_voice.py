"""Tests de POST /chat/voice (démo voix — STT mocké)."""

from fastapi.testclient import TestClient

from app.db.seed import seed
from app.db.session import SessionLocal
from app.main import app
from app.services import traduction_voix as tv


def _client() -> TestClient:
    with SessionLocal() as s:
        seed(s)
    return TestClient(app)


def test_chat_voice_transcrit_et_repond(monkeypatch):
    monkeypatch.setattr(
        tv, "stt", lambda audio, langue=None: ("prix soja Bohicon", "fr")
    )
    # pas de TTS en démo texte
    monkeypatch.setattr(
        tv,
        "tts",
        lambda texte, langue: (_ for _ in ()).throw(RuntimeError("pas de tts")),
    )

    client = _client()
    r = client.post(
        "/chat/voice",
        files={"fichier": ("note.ogg", b"OggSfakeaudio", "audio/ogg")},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transcription"] == "prix soja Bohicon"
    assert body["langue_detectee"] == "fr"
    assert body["reponse"]
    assert body["reponse_audio"] is False  # TTS échoué → texte


def test_chat_voice_sans_hf_reponse_503(monkeypatch):
    def _boom(audio, langue=None):
        raise RuntimeError("HF_TOKEN absent")

    monkeypatch.setattr(tv, "stt", _boom)
    client = _client()
    r = client.post(
        "/chat/voice",
        files={"fichier": ("note.ogg", b"OggSfake", "audio/ogg")},
    )
    assert r.status_code == 503
    assert "HF_TOKEN" in r.json()["detail"]


def test_chat_voice_fichier_vide():
    client = _client()
    r = client.post("/chat/voice", files={"fichier": ("n.ogg", b"", "audio/ogg")})
    assert r.status_code == 400
