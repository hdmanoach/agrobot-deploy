"""Endpoints voix : transcription (entrée) et synthèse (sortie)."""

import base64
import json
import logging
import subprocess
import tempfile
from typing import Literal

from config import reglages
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from normalisation import (
    TraductionInvalide,
    normaliser_pour_tts,
    verifier_marqueurs,
)
from pool import ServiceOccupe, occuper_place
from pydantic import BaseModel, Field
from securite import proteger

logger = logging.getLogger("service.ia.voix")

router = APIRouter(prefix="/voix", tags=["voix"], dependencies=[Depends(proteger)])

_MIME_JSON = "application/json"
Langue = Literal["fr", "fon", "yoruba"]


class VoixSortieCorps(BaseModel):
    """Corps de POST /voix/sortie."""

    texte: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        examples=["Le prix du {produit} à {marche} est {prix} francs le {date}."],
    )
    langue: Langue = Field(..., description="Langue de la voix de sortie")
    src: Langue = Field("fr", description="Langue du texte d'entrée")


def _duree_audio(audio: bytes) -> float:
    """Durée en secondes via ffprobe ; -1 si illisible.

    ffprobe a besoin d'un fichier cherchable : on passe par un temporaire.
    """
    try:
        with tempfile.NamedTemporaryFile(suffix=".audio") as tmp:
            tmp.write(audio)
            tmp.flush()
            proc = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    tmp.name,
                ],
                capture_output=True,
                timeout=20,  # sous charge disque (modèles en cache froid) 10 s expirait
            )
        return float(proc.stdout.strip() or -1)
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError, OSError):
        return -1


@router.post(
    "/entree",
    summary="Note vocale → texte (+ langue)",
    description=(
        "STT local (MMS-1b-all + adapters fra/fon/yor). `langue` force "
        "l'adapter ; `vers_fr` traduit ensuite vers le français. "
        "Limites : 2 Mo et 30 s."
    ),
)
def voix_entree(
    fichier: UploadFile = File(..., description="Note vocale (ogg/wav/mp4)"),
    langue: str | None = None,
    vers_fr: bool = False,
) -> dict:
    from inference import asr

    octets = fichier.file.read()
    if not octets:
        raise HTTPException(422, "Audio vide.")
    if len(octets) > reglages.taille_max_octets:
        raise HTTPException(
            413,
            f"Audio trop volumineux (max {reglages.taille_max_octets} octets).",
        )

    duree = _duree_audio(octets)
    if duree < 0:
        raise HTTPException(422, "Audio illisible (format non reconnu).")
    if duree > reglages.duree_max_s:
        raise HTTPException(413, f"Audio trop long (max {reglages.duree_max_s} s).")

    import cache

    cle = cache.empreinte(
        b"entree",
        octets,
        (langue or "").encode("utf-8"),
        b"vers_fr" if vers_fr else b"",
    )
    touche = cache.obtenir(cle)
    if touche is not None:
        return json.loads(touche[0])

    try:
        with occuper_place():
            texte, langue_trouvee = asr.transcrire(octets, langue)
            traduit = False
            if vers_fr and langue_trouvee != "fr":
                from inference import traduction

                texte = traduction.traduire(texte, langue_trouvee, "fr")
                traduit = True
    except ServiceOccupe as exc:
        raise HTTPException(503, str(exc)) from exc
    except asr.AudioIllisible as exc:
        raise HTTPException(422, f"Audio illisible ({exc}).") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    corps = {
        "texte": texte,
        "langue": "fr" if traduit else langue_trouvee,
        "langue_source": langue_trouvee,
        "traduit_vers_fr": traduit,
    }
    cache.poser(
        cle,
        json.dumps(corps, ensure_ascii=False).encode("utf-8"),
        _MIME_JSON,
    )
    return corps


@router.post(
    "/sortie",
    summary="Texte → note vocale (OGG Opus)",
    description=(
        "Traduit `src`→`langue` si besoin (marqueurs {produit}/{marche}/"
        "{prix}/{date} vérifiés : une occurrence exactement), neutralise "
        "les marqueurs puis synthétise l'audio."
    ),
)
def voix_sortie(corps: VoixSortieCorps) -> dict:
    if not corps.texte.strip():
        raise HTTPException(422, "texte vide.")

    import cache

    cle = cache.empreinte(
        b"sortie",
        corps.texte.encode("utf-8"),
        corps.langue.encode("utf-8"),
        corps.src.encode("utf-8"),
    )
    touche = cache.obtenir(cle)
    if touche is not None:
        return json.loads(touche[0])

    from inference import traduction, tts

    try:
        with occuper_place():
            traduit = corps.texte
            if corps.src != corps.langue:
                traduit = traduction.traduire(corps.texte, corps.src, corps.langue)
            verifier_marqueurs(corps.texte, traduit)
            a_dire = normaliser_pour_tts(traduit, corps.langue)
            audio = tts.synthetiser(a_dire, corps.langue)
    except ServiceOccupe as exc:
        raise HTTPException(503, str(exc)) from exc
    except TraductionInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    except (tts.LangueNonSupportee, traduction.PaireNonSupportee) as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    reponse = {
        "audio_base64": base64.b64encode(audio).decode("ascii"),
        "mime": "audio/ogg",
        "langue": corps.langue,
        "texte_dit": a_dire,
    }
    cache.poser(
        cle,
        json.dumps(reponse, ensure_ascii=False).encode("utf-8"),
        _MIME_JSON,
    )
    return reponse
