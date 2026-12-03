"""Client HTTP vers le service IA local (voix + traduction hors ligne).

Option B : les modèles tournent dans `service-ia/` (Docker, port 7860),
exposés par un tunnel cloudflared ; l'API (Render) les appelle en HTTP.

Comportement :
- `AI_SERVICE_URL` vide → toutes les fonctions renvoient None (silencieux,
  les appelants gardent leur chaîne HF/Gemini existante) ;
- échec (timeout, 502/503/504, 5xx) → retries puis disjoncteur ouvert
  `AI_DISJONCTEUR_S` secondes → retour None = repli local garanti ;
- 4xx (clé invalide, payload rejeté) → retour None sans retry ni disjoncteur.

Jamais d'exception : c'est aux appelants (traduction_voix) de basculer.
"""

import base64
import binascii
import logging
import threading
import time
from typing import Any

import httpx

from app.config import settings
from app.observability.http import service_call
from app.observability.trace import enregistrer_repli, exception_details, host_from_url

logger = logging.getLogger("app.ia_client")

# Disjoncteur (circuit breaker) ouvert après un échec définitif
_disjoncteur_jusqua = 0.0
_verrou = threading.Lock()

# Client HTTP nu partagé : la trace unique est posée par service_call.
# (TraceHTTPXClient ajouterait un 2ᵉ événement via ses event_hooks.)
_client_ia: httpx.Client | None = None
_verrou_client = threading.Lock()


def _client() -> httpx.Client:
    """Client HTTP partagé, sans hooks (traces assurées par service_call)."""
    global _client_ia
    if _client_ia is None or _client_ia.is_closed:
        with _verrou_client:
            if _client_ia is None or _client_ia.is_closed:
                _client_ia = httpx.Client()
    return _client_ia


def fermer_client() -> None:
    """Ferme le client partagé (arrêt de l'API)."""
    global _client_ia
    with _verrou_client:
        if _client_ia is not None:
            _client_ia.close()
            _client_ia = None


def _disjoncteur_ouvert() -> bool:
    with _verrou:
        return time.monotonic() < _disjoncteur_jusqua


def _ouvrir_disjoncteur(cause: str) -> None:
    global _disjoncteur_jusqua
    with _verrou:
        _disjoncteur_jusqua = time.monotonic() + settings.ai_disjoncteur_s
    logger.warning(
        "service IA indisponible → repli local (cause=%s, disjoncteur %ss)",
        cause,
        settings.ai_disjoncteur_s,
    )


def _fermer_disjoncteur() -> None:
    global _disjoncteur_jusqua
    with _verrou:
        _disjoncteur_jusqua = 0.0


def _hote() -> str:
    return host_from_url(settings.ai_service_url) if settings.ai_service_url else ""


def _mime_audio(audio: bytes) -> str:
    """Mime du fichier audio (WhatsApp : ogg ; démo web : webm/wav)."""
    if audio.startswith(b"OggS"):
        return "audio/ogg"
    if audio.startswith(b"RIFF"):
        return "audio/wav"
    if audio[4:8] == b"ftyp":
        return "audio/mp4"
    if audio.startswith(b"\x1aE\xdf\xa3"):
        return "audio/webm"
    return "application/octet-stream"


def _appeler(
    methode: str,
    chemin: str,
    *,
    stage: str,
    data_type: str,
    langue: str | None = None,
    taille: int | None = None,
    timeout_s: float | None = None,
    **kwargs: Any,
) -> dict[str, Any] | None:
    """POST/GET vers le service IA → JSON ou None (repli local).

    `kwargs` est transmis tel quel à httpx (json=, files=, params=).
    """
    if not settings.ai_service_url or _disjoncteur_ouvert():
        return None
    url = f"{settings.ai_service_url.rstrip('/')}{chemin}"
    entetes = {
        "X-API-Key": settings.ai_service_key,
        "ngrok-skip-browser-warning": "1",
    }
    hote = _hote()
    client = _client()

    def _requete() -> httpx.Response:
        reponse = client.request(
            methode,
            url,
            headers=entetes,
            timeout=timeout_s if timeout_s is not None else settings.ai_timeout_s,
            **kwargs,
        )
        if reponse.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {reponse.status_code}",
                request=reponse.request,
                response=reponse,
            )
        return reponse

    try:
        reponse = service_call(
            _requete,
            stage=stage,
            service="service-ia",
            host=hote,
            data_type=data_type,
            size_bytes=taille,
            language=langue,
            retries=settings.ai_retries,
            retry_causes=frozenset({"timeout"}),
            retry_http_statuses=frozenset({502, 503, 504}),
            retry_delay=0.4,
        )
        corps = reponse.json()
    except Exception as exc:  # noqa: BLE001 — jamais d'exception vers l'appelant
        _, _, cause = exception_details(exc)
        enregistrer_repli(stage, cause, service="service-ia", language=langue)
        # 4xx = clé/payload incohérent → pas de disjoncteur (rester silencieux)
        est_4xx = str(exc).startswith("HTTP 4") or cause.startswith("http_4")
        if est_4xx or cause in ("auth_401_403", "quota_429", "credits_402"):
            logger.warning("service IA %s → %s (cause=%s)", chemin, cause, exc)
            return None
        _ouvrir_disjoncteur(cause)
        return None

    if not isinstance(corps, dict):
        logger.warning("service IA %s → réponse inattendue (%s)", chemin, type(corps))
        return None
    _fermer_disjoncteur()
    return corps


def stt_service(audio: bytes, langue: str | None = None) -> tuple[str, str] | None:
    """Audio → (texte, langue) via /voix/entree, ou None (repli local)."""
    params: dict[str, str] = {"vers_fr": "false"}
    if langue:
        params["langue"] = langue
    corps = _appeler(
        "post",
        "/voix/entree",
        stage="IA_VOIX_ENTREE",
        data_type="audio",
        langue=langue,
        taille=len(audio),
        params=params,
        files={"fichier": ("audio", audio, _mime_audio(audio))},
    )
    if corps is None:
        return None
    texte = str(corps.get("texte") or "").strip()
    lang = str(corps.get("langue") or langue or "fr")
    if not texte:
        return None
    return texte, lang


def traduire_service(texte: str, src: str, tgt: str) -> str | None:
    """Traduction via /texte/traduire (couvre aussi fr ↔ fon), ou None."""
    corps = _appeler(
        "post",
        "/texte/traduire",
        stage="IA_TRADUIRE",
        data_type="texte",
        langue=src,
        taille=len(texte.encode("utf-8")),
        json={"texte": texte, "src": src, "tgt": tgt},
    )
    if corps is None:
        return None
    traduit = str(corps.get("texte") or "")
    return traduit if traduit.strip() else None


def tts_service(texte: str, langue: str) -> bytes | None:
    """Synthèse via /voix/sortie → octets OGG, ou None (repli local)."""
    corps = _appeler(
        "post",
        "/voix/sortie",
        stage="IA_VOIX_SORTIE",
        data_type="texte",
        langue=langue,
        taille=len(texte.encode("utf-8")),
        json={"texte": texte, "langue": langue, "src": langue},
    )
    if corps is None:
        return None
    brut = corps.get("audio_base64")
    if not isinstance(brut, str) or not brut:
        return None
    try:
        audio = base64.b64decode(brut, validate=True)
    except (binascii.Error, ValueError):
        logger.warning("service IA /voix/sortie → audio_base64 invalide")
        return None
    return audio or None


def prechauffer() -> bool:
    """Demande /admin/prechauffer (chargement des modèles, jusqu'à ~10 min)."""
    corps = _appeler(
        "post",
        "/admin/prechauffer",
        stage="IA_PRECHAUFFAGE",
        data_type="autre",
        timeout_s=900.0,
    )
    return corps is not None
