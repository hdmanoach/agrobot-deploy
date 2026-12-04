"""Voix et langues locales : STT, traduction, TTS via le service IA + Hugging Face.

Pipeline (service IA local d'abord, Inference API gratuite ensuite) :
- stt         : note vocale .ogg → texte + langue (service IA → Whisper → Gemini)
- traduire    : texte français ↔ fon (service IA local)
- tts         : texte → note vocale .ogg (service IA → MMS-TTS)
- detecter_langue : texte → "fr" | "fon" (langue non prise en charge → fr)

Toutes les fonctions dégradent proprement sans service ni token : l'appelant
reçoit une exception claire et bascule sur le texte français.
"""

import io
import logging
from app.config import settings
from app.i18n import fr
from app.observability.http import service_call
from app.observability.trace import (
    enregistrer_repli,
    etape,
    exception_details,
    ignorer_etape,
    set_language,
)
from app.services import ia_client

logger = logging.getLogger("app.traduction_voix")

# Modèles Hugging Face (gratuits en Inference API)
MODELE_STT_FR = "openai/whisper-base"
MODELE_STT = {
    "fon": "facebook/mms-asr-fon",
}
MODELE_TTS = {
    "fr": None,  # pas de MMS-TTS français → hors ligne via la syntaxe suivante
    "fon": "facebook/mms-tts-fon",
}
MODELE_LANGUE = "papluca/xlm-roberta-base-language-detection"
# Étiquettes du modèle de langue → codes de l'application
_ETIQUETTE_VERS_CODE = {
    "french": "fr",
    "fon": "fon",
}
# Les caractères d'une langue non prise en charge retombent sur le français.
_CARACTERES_YORUBA = "ṣẹọṢẸỌ"
_CARACTERES_FON = "ɛɔɖ"


def _client():
    """Client Hugging Face, ou None sans token (appels impossible)."""
    if not settings.hf_token:
        return None
    from huggingface_hub import InferenceClient

    return InferenceClient(token=settings.hf_token)


def _hf_host(client=None) -> str:
    for attribute in ("_base_url", "base_url", "endpoint_url"):
        value = getattr(client, attribute, None) if client is not None else None
        if isinstance(value, str) and "://" in value:
            from app.observability.trace import host_from_url

            return host_from_url(value)
    return "router.huggingface.co"


def _mime_audio(audio: bytes) -> str:
    if audio.startswith(b"OggS"):
        return "audio/ogg"
    if audio.startswith(b"RIFF"):
        return "audio/wav"
    if audio[4:8] == b"ftyp":
        return "audio/mp4"
    if audio.startswith(b"\x1aE\xdf\xa3"):
        return "audio/webm"
    return "application/octet-stream"


@etape("DETECTION_LANGUE_ETAPE", service="interne", data_arg="texte", data_type="texte")
def detecter_langue(texte: str) -> str:
    """Langue du texte → "fr" | "fon" (langues non prises en charge : fr).

    Ordre : caractères fon → caractères non pris en charge / mots français →
    classifieur HF.
    """
    if not texte.strip():
        ignorer_etape("DETECTION_LANGUE", "texte_vide", service="huggingface")
        return "fr"
    if any(caractere in texte for caractere in _CARACTERES_YORUBA):
        ignorer_etape(
            "DETECTION_LANGUE",
            "langue_non_supportee_repli_fr",
            service="huggingface",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        set_language("fr")
        return "fr"
    if any(caractere in texte for caractere in _CARACTERES_FON):
        ignorer_etape(
            "DETECTION_LANGUE",
            "fon_reconnu_localement",
            service="huggingface",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        set_language("fon")
        return "fon"
    if fr.reconnaitre_localement(texte):
        ignorer_etape(
            "DETECTION_LANGUE",
            "francais_reconnu_localement",
            service="huggingface",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return "fr"
    client = _client()
    if client is None:
        ignorer_etape(
            "DETECTION_LANGUE",
            "HF_TOKEN_absent",
            service="huggingface",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return "fr"
    try:
        etiquette = service_call(
            lambda: client.text_classification(texte, model=MODELE_LANGUE),
            stage="DETECTION_LANGUE",
            service="huggingface",
            host=_hf_host(client),
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
            model=MODELE_LANGUE,
        )
        meilleure = etiquette[0]["label"].lower()
        langue = _ETIQUETTE_VERS_CODE.get(meilleure, "fr")
        set_language(langue)
        return langue
    except Exception as exc:  # noqa: BLE001
        logger.warning("détection de langue indisponible → fr")
        status, http_status, cause = exception_details(exc)
        enregistrer_repli(
            "DETECTION_LANGUE",
            cause,
            service="huggingface",
        )
        return "fr"


@etape("ASR", data_arg="audio", data_type="audio", language_arg="langue")
def stt(audio: bytes, langue: str | None = None) -> tuple[str, str]:
    """Note vocale → (texte, langue).

    Ordre : service IA local (hors ligne) → Whisper HF → Gemini → RuntimeError.
    """
    erreurs: list[str] = []

    # 0. Service IA local (Option B) — dédié aux langues locales
    service = ia_client.stt_service(audio, langue)
    if service is not None:
        langue_service = service[1] if service[1] in {"fr", "fon"} else "fr"
        set_language(langue_service)
        return service[0], langue_service

    # 1. Hugging Face (Inference API) — rapide à échouer si non supporté
    try:
        texte, langue_hf = _stt_hf(audio, langue)
        langue_hf = langue_hf if langue_hf in {"fr", "fon"} else "fr"
        set_language(langue_hf)
        return texte, langue_hf
    except Exception as exc:  # noqa: BLE001
        _, _, cause = exception_details(exc)
        erreurs.append(f"HF: {cause}")
        logger.warning("STT HF indisponible cause=%s → fallback Gemini", cause)
        cause_repli = cause if cause == "HF_TOKEN_absent" else f"HF_{cause}"
        enregistrer_repli("ASR", cause_repli, service="huggingface", language=langue)

    # 2. Gemini audio (chaîne lite → 3.6 → 3.7 → 3.8, retries sur 503)
    try:
        result = _stt_gemini(audio, langue=langue)
        set_language(result[1])
        return result
    except Exception as exc:  # noqa: BLE001
        _, _, cause = exception_details(exc)
        erreurs.append(f"Gemini: {cause}")
        logger.warning("STT Gemini indisponible cause=%s", cause)

    # Message court pour l'utilisateur (pas de JSON d'API dans l'UI)
    logger.warning("STT échec total : %s", " | ".join(erreurs))
    raise RuntimeError(
        "Transcription indisponible (service momentanément saturé). "
        "Réessayez dans un instant, ou envoyez un message texte."
    )


def _stt_hf(audio: bytes, langue: str | None = None) -> tuple[str, str]:
    """Whisper / MMS via Hugging Face."""
    client = _client()
    if client is None:
        ignorer_etape(
            "ASR_MMS" if langue in MODELE_STT else "ASR_WHISPER",
            "HF_TOKEN_absent",
            service="huggingface",
            data_type="audio",
            size_bytes=len(audio),
            language=langue,
        )
        raise RuntimeError("HF_TOKEN absent")

    if langue and langue in MODELE_STT:
        model = MODELE_STT[langue]
        stage = "ASR_MMS"
    else:
        model = MODELE_STT_FR
        stage = "ASR_WHISPER"
    try:
        resultat = service_call(
            lambda: client.automatic_speech_recognition(audio, model=model),
            stage=stage,
            service="huggingface",
            host=_hf_host(client),
            data_type="audio",
            size_bytes=len(audio),
            mime_type=_mime_audio(audio),
            language=langue,
            model=model,
            retries=2,
            retry_causes=frozenset({"timeout"}),
            retry_delay=0.25,
        )
    except Exception:
        raise
    if langue and langue in MODELE_STT:
        texte = resultat["text"] if isinstance(resultat, dict) else str(resultat)
        return texte.strip(), langue
    texte = resultat["text"] if isinstance(resultat, dict) else str(resultat)
    texte = texte.strip()
    return texte, detecter_langue(texte)


def _stt_gemini(audio: bytes, langue: str | None = None) -> tuple[str, str]:
    """Transcription via Gemini (audio → texte + langue déduite)."""
    if not settings.gemini_api_key:
        ignorer_etape(
            "ASR_GEMINI",
            "GEMINI_API_KEY_absente",
            service="gemini",
            data_type="audio",
            size_bytes=len(audio),
        )
        raise RuntimeError("GEMINI_API_KEY absent")
    from google import genai
    from google.genai import types

    from app.services.llm import generer_gemini

    # Deviner le mime : WhatsApp envoie de l'ogg, le navigateur du webm/mp4
    mime = "audio/wav"
    if audio[:4] == b"OggS":
        mime = "audio/ogg"
    elif audio[:4] == b"RIFF":
        mime = "audio/wav"
    elif audio[4:8] == b"ftyp":
        mime = "audio/mp4"
    elif audio[:4] == b"\x1aE\xdf\xa3":
        mime = "audio/webm"

    # Pas de kwarg `timeout` : non supporté par toutes les versions du SDK
    client = genai.Client(api_key=settings.gemini_api_key)
    part = types.Part.from_bytes(data=audio, mime_type=mime)
    texte = (
        generer_gemini(
            client,
            [
                part,
                (
                    f"Transcris fidèlement cet audio agricole en {langue}. "
                    if langue in {"fr", "fon"}
                    else "Transcris fidèlement cet audio agricole (français ou fon). "
                )
                + "Réponds UNIQUEMENT par la transcription, sans commentaire ni guillemets.",
            ],
            data_type="audio",
            size_bytes=len(audio),
        )
        .strip()
        .strip('"')
    )
    if not texte:
        raise RuntimeError("transcription vide")
    if langue in {"fr", "fon"}:
        return texte, langue
    # Détection de langue légère sur le texte transcrit
    try:
        langue = detecter_langue(texte)
    except Exception:  # noqa: BLE001
        langue = "fr"
    return texte, langue


@etape("TRADUCTION", data_arg="texte", data_type="texte", language_arg="src")
def traduire(texte: str, src: str, tgt: str) -> str:
    """Traduit via le service IA local ; sans service, conserve le texte source.

    Le service IA local est le seul traducteur fr ↔ fon.
    """
    stage = f"TRADUCTION_{src.upper()}_{tgt.upper()}"
    if src == tgt or not texte.strip():
        ignorer_etape(
            stage,
            "langue_identique_ou_texte_vide",
            service="huggingface",
            language=src,
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return texte

    if src not in {"fr", "fon"} or tgt not in {"fr", "fon"}:
        ignorer_etape(
            stage,
            "langue_non_supportee_repli_fr",
            service="service-ia",
            language=src,
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        enregistrer_repli(stage, "texte_source_conserve", service="service-ia")
        return texte

    # Service IA local : seul traducteur disponible pour français ↔ fon.
    service = ia_client.traduire_service(texte, src, tgt)
    if service is not None:
        return service

    if {src, tgt} != {"fr", "fon"}:
        logger.warning("traduction %s→%s non supportée → texte source", src, tgt)
        ignorer_etape(
            stage, "langue_non_supportee", service="huggingface", language=src,
            data_type="texte", size_bytes=len(texte.encode("utf-8")),
        )
        enregistrer_repli(stage, "texte_source_conserve", service="huggingface")
        return texte
    logger.warning("traduction fr↔fon indisponible sans service IA → texte source")
    ignorer_etape(
        stage, "service_ia_absent", service="huggingface", language=src,
        data_type="texte", size_bytes=len(texte.encode("utf-8")),
    )
    enregistrer_repli(stage, "texte_source_conserve", service="huggingface")
    return texte


@etape("TTS_PREPARATION", data_arg="texte", data_type="texte", language_arg="langue")
def tts(texte: str, langue: str) -> bytes:
    """Texte → octets audio (service IA → MMS-TTS pour le fon).

    Levée de RuntimeError si la langue n'a pas de modèle ou sans token :
    l'orchestrateur bascule alors sur le texte.
    """
    # Service IA local : couvre aussi le français (pas de MMS-TTS fr en local)
    audio = ia_client.tts_service(texte, langue)
    if audio is not None:
        return audio

    modele = MODELE_TTS.get(langue)
    if modele is None:
        ignorer_etape(
            "TTS",
            "modele_non_disponible",
            service="huggingface",
            language=langue,
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        raise RuntimeError(f"TTS indisponible pour la langue « {langue} ».")
    client = _client()
    if client is None:
        ignorer_etape(
            "TTS",
            "HF_TOKEN_absent",
            service="huggingface",
            language=langue,
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
            model=modele,
        )
        raise RuntimeError("HF_TOKEN absent : TTS indisponible.")

    def _audio_resultat() -> bytes:
        flux = client.text_to_speech(texte, model=modele)
        if hasattr(flux, "read"):
            return flux.read()
        if isinstance(flux, bytes):
            return flux
        tampon = io.BytesIO()
        for bloc in flux:
            tampon.write(bloc)
        return tampon.getvalue()

    # l'API renvoie un flux binaire (wav) → on le laisse tel quel
    return service_call(
        _audio_resultat,
        stage="TTS",
        service="huggingface",
        host=_hf_host(client),
        data_type="texte",
        size_bytes=len(texte.encode("utf-8")),
        mime_type="audio/wav",
        language=langue,
        model=modele,
    )
