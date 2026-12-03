"""Client du service IA : succès, retries, disjoncteur, repli dans traduction_voix."""

import base64

import httpx
import pytest

from app.config import settings
from app.services import ia_client, traduction_voix

AUDIO_OGG = b"OggS" + b"\x00" * 64


@pytest.fixture(autouse=True)
def _disjoncteur_ferme(monkeypatch):
    """Chaque test part d'un disjoncteur fermé (et le referme après)."""
    monkeypatch.setattr(ia_client, "_disjoncteur_jusqua", 0.0)
    yield
    monkeypatch.setattr(ia_client, "_disjoncteur_jusqua", 0.0)


def _activer(monkeypatch):
    monkeypatch.setattr(settings, "ai_service_url", "https://ia.test")
    monkeypatch.setattr(settings, "ai_service_key", "cle-de-test")


def _installer(monkeypatch, handler):
    """Remplace le client HTTP par un transport factice ; renvoie la liste des requêtes."""
    appels: list[httpx.Request] = []

    def _trace(request: httpx.Request) -> httpx.Response:
        appels.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(_trace))
    monkeypatch.setattr(ia_client, "_client", lambda: client)
    return appels


def _json(status: int, corps: dict):
    return lambda request: httpx.Response(status, json=corps, request=request)


# ---------------------------------------------------------------- désactivé


def test_sans_url_aucun_appel(monkeypatch):
    appels = _installer(monkeypatch, _json(200, {}))
    assert ia_client.stt_service(AUDIO_OGG) is None
    assert ia_client.traduire_service("prix", "fr", "fon") is None
    assert ia_client.tts_service("prix", "fon") is None
    assert ia_client.prechauffer() is False
    assert appels == []


# ---------------------------------------------------------------- succès


def test_stt_succes(monkeypatch):
    _activer(monkeypatch)
    appels = _installer(
        monkeypatch, _json(200, {"texte": "prix du soja", "langue": "fon"})
    )
    assert ia_client.stt_service(AUDIO_OGG) == ("prix du soja", "fon")
    requete = appels[0]
    assert requete.url.path == "/voix/entree"
    assert requete.headers["X-API-Key"] == "cle-de-test"
    assert b"fichier" in requete.content


def test_traduire_succes_et_referme_disjoncteur(monkeypatch):
    _activer(monkeypatch)
    _installer(monkeypatch, _json(200, {"texte": "Bonjour"}))
    assert ia_client.traduire_service("Bawo", "yoruba", "fr") == "Bonjour"
    assert ia_client._disjoncteur_jusqua == 0.0


def test_tts_succes(monkeypatch):
    _activer(monkeypatch)
    attendu = base64.b64encode(b"OggS-son").decode()
    _installer(monkeypatch, _json(200, {"audio_base64": attendu, "langue": "fon"}))
    assert ia_client.tts_service("450 francs", "fon") == b"OggS-son"


def test_tts_base64_invalide(monkeypatch):
    _activer(monkeypatch)
    _installer(monkeypatch, _json(200, {"audio_base64": "!!pas-du-base64!!"}))
    assert ia_client.tts_service("prix", "fon") is None


# ---------------------------------------------------------------- échecs


def test_503_retries_puis_disjoncteur(monkeypatch):
    _activer(monkeypatch)
    monkeypatch.setattr(settings, "ai_retries", 1)
    appels = _installer(monkeypatch, _json(503, {"detail": "chargement"}))

    assert ia_client.stt_service(AUDIO_OGG) is None
    assert len(appels) == 2  # 1 tentative + 1 retry

    # disjoncteur ouvert : plus aucun appel sortant
    assert ia_client.traduire_service("prix", "fr", "fon") is None
    assert len(appels) == 2


def test_timeout_retries_puis_disjoncteur(monkeypatch):
    _activer(monkeypatch)
    monkeypatch.setattr(settings, "ai_retries", 1)
    appels = _installer(
        monkeypatch,
        lambda request: (_ for _ in ()).throw(
            httpx.ReadTimeout("trop lent", request=request)
        ),
    )
    assert ia_client.tts_service("prix", "fon") is None
    assert len(appels) == 2
    assert ia_client.traduire_service("prix", "fr", "fon") is None
    assert len(appels) == 2


def test_422_sans_retry_ni_disjoncteur(monkeypatch):
    _activer(monkeypatch)
    appels = _installer(monkeypatch, _json(422, {"detail": "traduction invalide"}))

    assert ia_client.traduire_service("prix", "fr", "fon") is None
    assert len(appels) == 1  # pas de retry sur les 4xx

    # pas de disjoncteur : on retente quand même
    assert ia_client.traduire_service("prix", "fr", "fon") is None
    assert len(appels) == 2


# ------------------------------------------------- intégration traduction_voix


def test_stt_utilise_le_service_avant_hf(monkeypatch):
    _activer(monkeypatch)
    _installer(monkeypatch, _json(200, {"texte": "na wɔ soja si", "langue": "fon"}))
    # sans HF/Gemini (conftest) : sans service, stt lèverait RuntimeError
    assert traduction_voix.stt(AUDIO_OGG) == ("na wɔ soja si", "fon")


def test_tts_francais_via_service(monkeypatch):
    _activer(monkeypatch)
    _installer(
        monkeypatch, _json(200, {"audio_base64": base64.b64encode(b"OGG").decode()})
    )
    # le français n'a pas de MMS-TTS local → RuntimeError sans le service
    assert traduction_voix.tts("450 francs", "fr") == b"OGG"


def test_traduction_fon_via_service(monkeypatch):
    _activer(monkeypatch)
    _installer(monkeypatch, _json(200, {"texte": "Quel est le prix du soja ?"}))
    # paire non supportée par NLLB → le service prend le relais
    assert (
        traduction_voix.traduire("kpo wa olin?", src="fon", tgt="fr")
        == "Quel est le prix du soja ?"
    )


def test_service_indisponible_repli_local(monkeypatch):
    # service configuré mais hors ligne → repli HF (absent ici) → RuntimeError
    _activer(monkeypatch)
    _installer(
        monkeypatch,
        lambda request: (_ for _ in ()).throw(
            httpx.ConnectError("refusé", request=request)
        ),
    )
    with pytest.raises(RuntimeError, match="Transcription indisponible"):
        traduction_voix.stt(AUDIO_OGG)


# ------------------------------------------------------------------ tracées


def test_etapes_ia_tracees_sans_fuite_de_cle(monkeypatch):
    """IA_VOIX_ENTREE / IA_TRADUIRE / IA_VOIX_SORTIE apparaissent en trace."""
    from app.observability.trace import bind_trace, new_trace

    _activer(monkeypatch)
    _installer(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json=(
                {"texte": "prix soja", "langue": "fon"}
                if request.url.path == "/voix/entree"
                else (
                    {"audio_base64": base64.b64encode(b"OGG").decode()}
                    if request.url.path == "/voix/sortie"
                    else {"texte": "Bonjour"}
                )
            ),
            request=request,
        ),
    )
    trace = new_trace(message_type="audio")
    with bind_trace(trace):
        traduction_voix.stt(AUDIO_OGG)
        traduction_voix.traduire("Bawo", "yoruba", "fr")
        traduction_voix.tts("Bonjour", "fon")

    etapes = {
        event["stage"]: event
        for event in trace.events
        if event["stage"] in ("IA_VOIX_ENTREE", "IA_TRADUIRE", "IA_VOIX_SORTIE")
    }
    assert set(etapes) == {"IA_VOIX_ENTREE", "IA_TRADUIRE", "IA_VOIX_SORTIE"}
    # un SEUL événement par étape : sans cela, les event_hooks du client
    # partagé doublerait chaque appel avec service_call.
    for stage in etapes:
        assert sum(1 for e in trace.events if e["stage"] == stage) == 1
    for event in etapes.values():
        assert event["service"] == "service-ia"
        assert event["status"] == "ok"
    assert etapes["IA_VOIX_ENTREE"]["host"] == "ia.test"
    # la clé API ne doit jamais figurer dans une trace
    assert "cle-de-test" not in str(trace.events)


def test_client_ia_sans_hooks_evenementiels():
    """Client HTTP nu : service_call est le seul à tracer les appels IA.

    Un TraceHTTPXClient (event_hooks) + service_call donnerait 2 événements
    par requête dans les traces.
    """
    client = ia_client._client()
    try:
        # httpx expose toujours les clés ; on vérifie qu'aucun hook n'y est
        assert not any(client.event_hooks.values())
    finally:
        ia_client.fermer_client()
