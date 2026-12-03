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


def test_chat_voice_complete_demande_commencee_en_texte(monkeypatch):
    monkeypatch.setattr(tv, "stt", lambda audio, langue=None: ("Cotonou", "fr"))
    monkeypatch.setattr(tv, "detecter_langue", lambda texte: "fr")
    monkeypatch.setattr(
        tv,
        "tts",
        lambda texte, langue: (_ for _ in ()).throw(RuntimeError("pas de tts")),
    )

    client = _client()
    reponse_texte = client.post(
        "/chat",
        json={"message": "prix soja", "nouvelle_conversation": True},
    )
    assert reponse_texte.status_code == 200
    assert "commune" in reponse_texte.json()["reponse"].lower()

    reponse_vocale = client.post(
        "/chat/voice",
        files={"fichier": ("note.ogg", b"OggSfakeaudio", "audio/ogg")},
    )
    assert reponse_vocale.status_code == 200, reponse_vocale.text
    assert reponse_vocale.json()["transcription"] == "Cotonou"
    assert "Quel produit" not in reponse_vocale.json()["reponse"]
    assert "Dans quelle commune" not in reponse_vocale.json()["reponse"]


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
