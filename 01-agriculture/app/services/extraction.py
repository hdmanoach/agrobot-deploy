"""Extraction du produit et de la commune dans un message texte.

Deux modes (EXTRACTION_MODE en .env) :
- "mots-cles" : déterministe, gratuit, insensible aux accents/casse ;
- "llm"       : Google Gemini pour les phrases complexes ;
- "auto"      : mots-clés d'abord, LLM en secours si un champ manque.

MÊME SIGNATURE dans tous les cas : retourne
    {"produit", "commune", "langue"}
"""

import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Commune, Produit
from app.services.prix import normaliser

logger = logging.getLogger("app.extraction")


def _mot_present(texte_normalise: str, mot_normalise: str) -> bool:
    """Vrai si `mot` apparaît comme un mot entier dans le texte.

    Ex. « mais » ne matche pas dans « jamais » (frontières de mot).
    """
    if not mot_normalise:
        return False
    motif = rf"(?<!\w){re.escape(mot_normalise)}(?!\w)"
    return re.search(motif, texte_normalise) is not None


def _trouver_dans_texte(texte_normalise: str, session: Session, modele) -> str | None:
    """Premier nom/synonyme de `modele` présent dans le texte → nom canonique."""
    for objet in session.scalars(select(modele)).all():
        if modele is Produit:
            candidats = objet.tous_les_noms()
        else:  # Commune
            candidats = [objet.nom]
        for nom in candidats:
            if _mot_present(texte_normalise, normaliser(nom)):
                return objet.nom
    return None


def _detecter_langue(texte: str) -> str:
    """Détection heuristique minimale ; le LLM affine via extraire_avec_llm.

    Sans clé Gemini, on reste en français (structure i18n prête).
    """
    _ = texte
    return "fr"


def extraire_avec_mots_cles(texte: str, session: Session) -> dict:
    """Extraction déterministe (gratuite, hors ligne)."""
    texte_normalise = normaliser(texte or "")
    return {
        "produit": _trouver_dans_texte(texte_normalise, session, Produit),
        "commune": _trouver_dans_texte(texte_normalise, session, Commune),
        "langue": _detecter_langue(texte or ""),
    }


def extraire_demande(texte: str, session: Session) -> dict:
    """Extrait la demande d'un message WhatsApp (voir modes ci-dessus).

    Retourne toujours {"produit", "commune", "langue"} ;
    une valeur absente vaut None (à ne pas confondre avec un prix manquant).
    """
    mode = (settings.extraction_mode or "auto").lower()

    if mode == "mots-cles":
        return extraire_avec_mots_cles(texte, session)

    if mode == "llm":
        from app.services.llm import extraire_avec_llm

        demande = extraire_avec_llm(texte, session)
        if demande is not None:
            return demande
        logger.warning("LLM indisponible → repli sur les mots-clés")
        return extraire_avec_mots_cles(texte, session)

    # mode "auto" : mots-clés d'abord, LLM comble les manques
    demande = extraire_avec_mots_cles(texte, session)
    if demande["produit"] is not None and demande["commune"] is not None:
        return demande

    try:
        from app.services.llm import extraire_avec_llm

        llm = extraire_avec_llm(texte, session)
    except Exception:  # noqa: BLE001 — jamais de plantage pour un LLM
        logger.exception("extraction LLM indisponible → mots-clés seuls")
        llm = None
    if llm is None:
        return demande
    # Le LLM ne complète que les champs manquants (jamais d'écrasement)
    if demande["produit"] is None:
        demande["produit"] = llm["produit"]
    if demande["commune"] is None:
        demande["commune"] = llm["commune"]
    if llm["langue"] and llm["langue"] != "fr":
        demande["langue"] = llm["langue"]
    return demande
