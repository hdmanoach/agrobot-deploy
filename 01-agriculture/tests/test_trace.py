"""Tests ciblés de la traçabilité de la démo."""

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.seed import seed
from app.db.session import SessionLocal
from app.main import app
from app.observability.store import counters_for_trace, events_for_trace
from app.observability.trace import bind_trace, new_trace

client = TestClient(app)


def _seed() -> None:
    with SessionLocal() as session:
        seed(session)


def test_texte_francais_sans_token_hf_est_trace_comme_ignore(monkeypatch):
    monkeypatch.setattr(settings, "hf_token", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
    _seed()

    response = client.post("/chat", json={"message": "soja Bohicon"})

    assert response.status_code == 200
    trace_id = response.headers["X-Trace-Id"]
    events = events_for_trace(trace_id)
    assert any(
        event["stage"] == "DETECTION_LANGUE"
        and event["status"] == "ignoré"
        and event["cause"] == "HF_TOKEN_absent"
        for event in events
    )
    assert not any(
        event["direction"] == "sortant" and event["service"] == "huggingface"
        for event in events
    )
    assert counters_for_trace(trace_id)["outbound_total"] == 0


def test_texte_francais_avec_token_est_reconnu_sans_appel_hf(monkeypatch):
    monkeypatch.setattr(settings, "hf_token", "hf_test_secret")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
    _seed()

    response = client.post(
        "/chat", json={"message": "Bonjour, quel est le prix du soja à Bohicon ?"}
    )

    assert response.status_code == 200
    events = events_for_trace(response.headers["X-Trace-Id"])
    assert any(
        event["stage"] == "DETECTION_LANGUE"
        and event["status"] == "ignoré"
        and event["cause"] == "francais_reconnu_localement"
        for event in events
    )
    assert not any(
        event["direction"] == "sortant" and event["service"] == "huggingface"
        for event in events
    )
    assert counters_for_trace(response.headers["X-Trace-Id"])["outbound_total"] == 0


def test_absence_cles_et_503_application_sont_diagnostiques_sans_confusion():
    from app.observability.trace import exception_details, record_response

    assert exception_details(RuntimeError("HF_TOKEN absent"))[2] == "HF_TOKEN_absent"
    assert exception_details(RuntimeError("GEMINI_API_KEY absent"))[2] == (
        "GEMINI_API_KEY_absente"
    )
    assert (
        exception_details(
            RuntimeError("Transcription indisponible (service momentanément saturé).")
        )[2]
        == "asr_services_indisponibles"
    )
    trace = new_trace(message_type="audio")
    with bind_trace(trace):
        record_response(503, 80)

    assert trace.events[-1]["cause"] == "application_http_503"


def test_note_vocale_fon_trace_asr_et_tts(monkeypatch):
    from app.observability.http import service_call
    from app.services import traduction_voix
    from app.services.orchestrateur import _oublier_positions

    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
    _oublier_positions()  # conversation neuve → langue_init = fon
    _seed()

    def fake_stt(audio: bytes, langue=None):
        service_call(
            lambda: {"text": "prix soja Bohicon"},
            stage="ASR_MMS",
            service="huggingface",
            host="router.huggingface.co",
            data_type="audio",
            size_bytes=len(audio),
            mime_type="audio/webm",
            language="fon",
            model="facebook/mms-asr-fon",
        )
        return "prix soja Bohicon", "fon"

    def fake_tts(texte: str, langue: str) -> bytes:
        service_call(
            lambda: b"fake-audio",
            stage="TTS",
            service="huggingface",
            host="router.huggingface.co",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
            mime_type="audio/wav",
            language=langue,
            model="facebook/mms-tts-fon",
        )
        return b"fake-audio"

    monkeypatch.setattr(traduction_voix, "stt", fake_stt)
    monkeypatch.setattr(traduction_voix, "tts", fake_tts)

    def fake_traduire(texte: str, src: str, tgt: str) -> str:
        if src == tgt:
            return texte
        return f"[{tgt.upper()}] {texte}"

    # Guard A2 : sans traduction réelle, l'audio serait supprimé (texte intact)
    monkeypatch.setattr(traduction_voix, "traduire", fake_traduire)
    response = client.post(
        "/chat/voice",
        files={"fichier": ("note.webm", b"fake-audio-input", "audio/webm")},
    )

    assert response.status_code == 200
    assert response.json()["langue_detectee"] == "fon"
    events = events_for_trace(response.headers["X-Trace-Id"])
    asr = next(event for event in events if event["stage"] == "ASR_MMS")
    tts = next(event for event in events if event["stage"] == "TTS")
    assert asr["mime_type"] == "audio/webm"
    assert asr["size_bytes"] == len(b"fake-audio-input")
    assert tts["language"] == "fon"
    assert tts["status"] == "ok"


def test_timeout_hf_reessaie_deux_fois_puis_repli_gemini(monkeypatch, caplog):
    from app.services import traduction_voix

    monkeypatch.setattr(settings, "hf_token", "hf_test_secret")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    calls = []

    class FakeHF:
        def automatic_speech_recognition(self, audio, model):
            calls.append(model)
            raise TimeoutError("hf_test_secret timeout")

    monkeypatch.setattr(traduction_voix, "_client", lambda: FakeHF())
    monkeypatch.setattr(
        traduction_voix,
        "_stt_gemini",
        lambda audio, langue=None: ("prix soja Bohicon", langue or "fr"),
    )
    trace = new_trace(message_type="audio")

    with bind_trace(trace):
        assert traduction_voix.stt(b"test-audio")[0] == "prix soja Bohicon"

    attempts = [event for event in trace.events if event["stage"] == "ASR_WHISPER"]
    assert len(calls) == 3
    assert [event["status"] for event in attempts] == ["retry", "retry", "timeout"]
    assert [event["attempt"] for event in attempts] == [1, 2, 3]
    assert any(
        event["stage"] == "REPLI" and event["cause"] == "ASR:HF_timeout"
        for event in trace.events
    )
    assert all("hf_test_secret" not in str(event) for event in trace.events)
    assert "hf_test_secret" not in caplog.text


def test_402_est_resume_sans_corps_ni_secret(capsys):
    from app.observability.http import service_call

    class PaymentRequired(Exception):
        status_code = 402

    trace = new_trace()
    with bind_trace(trace), pytest.raises(PaymentRequired):
        service_call(
            lambda: (_ for _ in ()).throw(PaymentRequired("hf_test_secret")),
            stage="TRADUCTION_FR_FON",
            service="huggingface",
            host="router.huggingface.co",
            data_type="texte",
        )

    event = trace.events[-1]
    assert event["status"] == "erreur"
    assert event["cause"] == "credits_402"
    assert event["http_status"] == 402
    assert "hf_test_secret" not in capsys.readouterr().out


def test_gemini_429_puis_repli_mots_cles(monkeypatch):
    from app.services import llm
    from app.services.extraction import extraire_demande

    monkeypatch.setattr(settings, "extraction_mode", "llm")
    monkeypatch.setattr(settings, "gemini_api_key", "gemini_test_secret")
    _seed()

    class TooManyRequests(Exception):
        status_code = 429

    class FakeModels:
        def generate_content(self, model, contents):
            raise TooManyRequests("gemini_test_secret quota")

    class FakeGemini:
        models = FakeModels()

    monkeypatch.setattr(llm, "_client", lambda: FakeGemini())
    trace = new_trace()
    with SessionLocal() as session, bind_trace(trace):
        demande = extraire_demande("prix soja", session)

    attempts = [event for event in trace.events if event["stage"] == "GEMINI"]
    assert demande["produit"] == "soja"
    assert attempts
    assert any(event["status"] == "retry" for event in attempts)
    assert all(event["cause"] == "quota_429" for event in attempts)
    assert any(
        event["stage"] == "REPLI" and event["cause"] == "GEMINI:extraction_mots_cles"
        for event in trace.events
    )
    assert all("gemini_test_secret" not in str(event) for event in trace.events)


def test_debug_demo_affiche_chronologie_locale():
    response = client.get("/demo")
    assert response.status_code == 200
    assert 'id="trace-debug"' in response.text
    assert "Réveil du modèle" in response.text
    assert "/trace/api/demo/" in response.text


def test_console_trace_protegee_par_trace_token(monkeypatch):
    monkeypatch.setattr(settings, "trace_token", "trace-test-secret")

    assert client.get("/trace").status_code == 401
    response = client.get("/trace", auth=("trace", "trace-test-secret"))

    assert response.status_code == 200
    assert b"trace-test-secret" not in response.content
