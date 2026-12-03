"""Extraction LLM : Google Gemini pour les phrases complexes.

MÊME SORTIE que l'extraction par mots-clés :
    {"produit", "commune", "langue"}

Anti-hallucination : le LLM doit choisir uniquement parmi les produits et
communes réellement présents en base — toute valeur inconnue est ignorée.
"""

import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Commune, Produit
from app.observability.http import service_call
from app.observability.trace import exception_details, ignorer_etape

logger = logging.getLogger("app.llm")

# Chaîne de modèles Gemini (les anciens 2.0/2.5 sont retirés ; 3.8-flash
# subit parfois des pics de charge → repli sur lite / 3.6 / 3.7).
MODELE_GEMINI = "gemini-3.5-flash-lite"
MODELES_GEMINI = (
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
)

# Langues gérées par l'assistant
LANGUES_CONNUES = ("fr", "fon", "yoruba")

_PROMPT = """Tu extrais la demande d'un producteur agricole du Bénin.
Réponds UNIQUEMENT avec un objet JSON, sans texte autour.

Texte de l'utilisateur : «{texte}»

Produits connus en base : {produits}
Communes connues en base : {communes}

Règles :
- "produit" : un élément EXACT de la liste des produits, sinon null.
- "commune" : un élément EXACT de la liste des communes, sinon null.
- "langue" : "fr", "fon" ou "yoruba" selon la langue du texte.
- N'invente JAMAIS de valeur absente des listes.

Format : {{"produit": ..., "commune": ..., "langue": ...}}"""


def _client():
    """Client Gemini (google-genai), ou None si pas de clé.

    Pas de kwarg `timeout` : non supporté par certaines versions du SDK.
    """
    if not settings.gemini_api_key:
        return None
    from google import genai

    try:
        return genai.Client(api_key=settings.gemini_api_key)
    except Exception:  # noqa: BLE001
        logger.exception("client Gemini indisponible")
        return None


def generer_gemini(
    client,
    contents,
    *,
    data_type: str = "texte",
    size_bytes: int | None = None,
    language: str | None = None,
) -> str:
    """Appelle Gemini en chaîne de modèles (repli si 503 / haute demande).

    Args:
        client: Client google-genai.
        contents: Prompt ou liste de parts.

    Returns:
        Texte de la réponse (strip).

    Raises:
        RuntimeError: si tous les modèles échouent.
    """
    dernier = ""
    for modele in MODELES_GEMINI:
        try:
            if size_bytes is None:
                size_bytes = (
                    len(contents.encode("utf-8")) if isinstance(contents, str) else None
                )
            reponse = service_call(
                lambda: client.models.generate_content(model=modele, contents=contents),
                stage="GEMINI",
                service="gemini",
                host="generativelanguage.googleapis.com",
                data_type=data_type,
                size_bytes=size_bytes,
                language=language,
                model=modele,
                retries=1,
                retry_http_statuses=frozenset({429, 503}),
                retry_delay=1.5,
            )
            texte = (reponse.text or "").strip()
            if texte:
                return texte
            dernier = f"{modele}: réponse vide"
        except Exception as exc:  # noqa: BLE001
            _, _, cause = exception_details(exc)
            dernier = f"{modele}: {cause}"
    raise RuntimeError(dernier or "Gemini indisponible")


def _valider(valeur, session: Session, modele) -> str | None:
    """N'accepte que les valeurs réellement en base (anti-hallucination)."""
    if not valeur or not isinstance(valeur, str):
        return None
    for objet in session.scalars(select(modele)).all():
        candidats = objet.tous_les_noms() if modele is Produit else [objet.nom]
        if valeur.strip().lower() in {c.lower() for c in candidats}:
            return objet.nom  # nom canonique de la base
    return None


def extraire_avec_llm(texte: str, session: Session) -> dict | None:
    """Interroge Gemini et retourne la demande validée, ou None si échec.

    Retourne {"produit", "commune", "langue"} — champs absents = None.
    """
    client = _client()
    if client is None:
        ignorer_etape(
            "GEMINI",
            "GEMINI_API_KEY_absente_ou_client_indisponible",
            service="gemini",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return None

    produits = [p.nom for p in session.scalars(select(Produit)).all()]
    communes = [c.nom for c in session.scalars(select(Commune)).all()]
    if not produits or not communes:
        ignorer_etape(
            "GEMINI",
            "base_sans_produit_ou_commune",
            service="gemini",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return None

    prompt = _PROMPT.format(
        texte=texte,
        produits=", ".join(produits),
        communes=", ".join(communes),
    )
    try:
        brut = generer_gemini(client, prompt)
        # Parfois entouré de ```json … ```
        if brut.startswith("```"):
            brut = brut.strip("`")
            brut = brut.removeprefix("json").strip()
        donnees = json.loads(brut)
    except Exception:  # noqa: BLE001 — jamais de plantage pour un LLM
        logger.exception("extraction LLM échouée")
        return None

    langue = donnees.get("langue")
    if langue not in LANGUES_CONNUES:
        langue = "fr"

    return {
        "produit": _valider(donnees.get("produit"), session, Produit),
        "commune": _valider(donnees.get("commune"), session, Commune),
        "langue": langue,
    }
