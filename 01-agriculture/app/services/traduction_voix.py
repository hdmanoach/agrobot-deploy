"""Voix et langues locales : STT, traduction, TTS via Hugging Face.

Pipeline (Inference API gratuite avec token HF) :
- stt         : note vocale .ogg → texte + langue (Whisper, MMS pour fon/yoruba)
- traduire    : texte fr ↔ fon ↔ yoruba (NLLB-200 ; fon en repli)
- tts         : texte → note vocale .ogg (MMS-TTS)
- detecter_langue : texte → "fr" | "fon" | "yoruba"

Toutes les fonctions dégradent proprement sans token : l'appelant reçoit
une exception claire et bascule sur le texte français.
"""

import io
import logging

from app.config import settings

logger = logging.getLogger("app.traduction_voix")

# Modèles Hugging Face (gratuits en Inference API)
MODELE_STT_FR = "openai/whisper-base"
MODELE_STT = {
    "fon": "facebook/mms-asr-fon",
    "yoruba": "facebook/mms-asr-yor",
}
MODELE_TTS = {
    "fr": None,  # pas de MMS-TTS français → hors ligne via la syntaxe suivante
    "fon": "facebook/mms-tts-fon",
    "yoruba": "facebook/mms-tts-yor",
}
MODELE_TRADUCTION = "facebook/nllb-200-distilled-600M"
# Codes NLLB
CODES_NLLB = {"fr": "fra_Latn", "yoruba": "yor_Latn"}
MODELE_LANGUE = "papluca/xlm-roberta-base-language-detection"
# Étiquettes du modèle de langue → codes de l'application
_ETIQUETTE_VERS_CODE = {
    "french": "fr",
    "yoruba": "yoruba",
    "fon": "fon",
}


def _client():
    """Client Hugging Face, ou None sans token (appels impossible)."""
    if not settings.hf_token:
        return None
    from huggingface_hub import InferenceClient

    return InferenceClient(token=settings.hf_token)


def detecter_langue(texte: str) -> str:
    """Langue du texte → "fr" | "fon" | "yoruba" (repli : "fr")."""
    client = _client()
    if client is None or not texte.strip():
        return "fr"
    try:
        etiquette = client.text_classification(texte, model=MODELE_LANGUE)
        meilleure = etiquette[0]["label"].lower()
        return _ETIQUETTE_VERS_CODE.get(meilleure, "fr")
    except Exception:  # noqa: BLE001
        logger.warning("détection de langue indisponible → fr")
        return "fr"


def stt(audio: bytes, langue: str | None = None) -> tuple[str, str]:
    """Note vocale → (texte, langue).

    Ordre : Whisper HF (si dispo) → Gemini audio (chaîne de modèles) → RuntimeError.
    """
    erreurs: list[str] = []

    # 1. Hugging Face (Inference API) — rapide à échouer si non supporté
    try:
        return _stt_hf(audio, langue)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc) or type(exc).__name__
        erreurs.append(f"HF: {msg[:60]}")
        logger.warning("STT HF indisponible (%s) → fallback Gemini", msg)

    # 2. Gemini audio (chaîne lite → 3.6 → 3.7 → 3.8, retries sur 503)
    try:
        return _stt_gemini(audio)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc) or type(exc).__name__
        erreurs.append(f"Gemini: {msg[:80]}")
        logger.warning("STT Gemini indisponible : %s", msg)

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
        raise RuntimeError("HF_TOKEN absent")

    if langue and langue in MODELE_STT:
        resultat = client.automatic_speech_recognition(audio, model=MODELE_STT[langue])
        texte = resultat["text"] if isinstance(resultat, dict) else str(resultat)
        return texte.strip(), langue

    resultat = client.automatic_speech_recognition(audio, model=MODELE_STT_FR)
    texte = resultat["text"] if isinstance(resultat, dict) else str(resultat)
    texte = texte.strip()
    return texte, detecter_langue(texte)


def _stt_gemini(audio: bytes) -> tuple[str, str]:
    """Transcription via Gemini (audio → texte + langue déduite)."""
    if not settings.gemini_api_key:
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
                "Transcris fidèlement cet audio agricole (français, fon ou yoruba). "
                "Réponds UNIQUEMENT par la transcription, sans commentaire ni guillemets.",
            ],
        )
        .strip()
        .strip('"')
    )
    if not texte:
        raise RuntimeError("transcription vide")
    # Détection de langue légère sur le texte transcrit
    try:
        langue = detecter_langue(texte)
    except Exception:  # noqa: BLE001
        langue = "fr"
    return texte, langue


def traduire(texte: str, src: str, tgt: str) -> str:
    """Traduit un texte entre fr / yoruba (NLLB). Fon : non supporté → texte source.

    Codes attendus : "fr", "yoruba", "fon".
    """
    if src == tgt or not texte.strip():
        return texte
    code_src, code_tgt = CODES_NLLB.get(src), CODES_NLLB.get(tgt)
    if code_src is None or code_tgt is None:
        # NLLB ne couvre pas le fon → on renvoie tel quel (repli i18n)
        logger.warning("traduction %s→%s non supportée → texte source", src, tgt)
        return texte

    client = _client()
    if client is None:
        raise RuntimeError("HF_TOKEN absent : traduction indisponible.")
    traduit = client.translation(
        texte, model=MODELE_TRADUCTION, src_lang=code_src, tgt_lang=code_tgt
    )
    return str(traduit).strip()


def tts(texte: str, langue: str) -> bytes:
    """Texte → octets audio (MMS-TTS pour fon/yoruba).

    Levée de RuntimeError si la langue n'a pas de modèle ou sans token :
    l'orchestrateur bascule alors sur le texte.
    """
    modele = MODELE_TTS.get(langue)
    if modele is None:
        raise RuntimeError(f"TTS indisponible pour la langue « {langue} ».")
    client = _client()
    if client is None:
        raise RuntimeError("HF_TOKEN absent : TTS indisponible.")
    flux = client.text_to_speech(texte, model=modele)
    # l'API renvoie un flux binaire (wav) → on le laisse tel quel
    if hasattr(flux, "read"):
        return flux.read()
    if isinstance(flux, bytes):
        return flux
    # Certains clients renvoient io.BytesIO-like
    tampon = io.BytesIO()
    for bloc in flux:
        tampon.write(bloc)
    return tampon.getvalue()
