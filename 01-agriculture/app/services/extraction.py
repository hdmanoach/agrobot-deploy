"""Extraction du produit et de la commune dans un message texte.

Deux modes (EXTRACTION_MODE en .env) :
- "mots-cles" : déterministe, gratuit, insensible aux accents/casse ;
- "llm"       : Google Gemini pour les phrases complexes ;
- "auto"      : mots-clés d'abord, LLM en secours si un champ manque.

MÊME SIGNATURE dans tous les cas : retourne
    {"produit", "produits", "commune", "communes", "langue", "commune_floue"}
"""

import logging
import re
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Commune, Produit
from app.observability.trace import enregistrer_repli, etape, ignorer_etape
from app.services.prix import normaliser

logger = logging.getLogger("app.extraction")

# Seuils du repli « voix mal transcrite » sur les communes (match flou).
_SEUIL_FLOU = 0.8
_LONGUEUR_MIN_FLOU = 4
_ECART_LONGUEUR_MAX = 1

# Alias phonétiques des communes (voix fon). La traduction
# perd souvent les noms de lieux (« bó li co » → « Bohicon » disparaît) :
# on les retrouve sur le texte ORIGINAL, avant traduction.
_ALIAS_COMMUNES: dict[str, tuple[str, ...]] = {
    "Bohicon": (
        "bohicon",
        "bo li co",
        "boli co",
        "bo i ko",
        "boiko",
        "bo liko",
        "boliko",
        "bohiko",
    ),
    "Cotonou": ("cotonou", "kotonu", "kotonou", "koto nu"),
    "Parakou": ("parakou", "paraku", "para ku", "parako"),
    "Abomey": ("abomey", "abome"),
    "Porto-Novo": ("porto novo", "portonovo"),
    "Natitingou": ("natitingou", "natitingu", "nati tingu"),
}


def _mot_present(texte_normalise: str, mot_normalise: str) -> bool:
    """Vrai si `mot` apparaît comme un mot entier dans le texte.

    Ex. « mais » ne matche pas dans « jamais » (frontières de mot).
    """
    if not mot_normalise:
        return False
    motif = rf"(?<!\w){re.escape(mot_normalise)}(?!\w)"
    return re.search(motif, texte_normalise) is not None


def _trouver_tous_dans_texte(
    texte_normalise: str, session: Session, modele
) -> list[str]:
    """Noms de produits/communes reconnus, dans l'ordre où ils sont cités."""
    trouves: list[tuple[int, str]] = []
    for objet in session.scalars(select(modele)).all():
        if modele is Produit:
            candidats = objet.tous_les_noms()
        else:  # Commune
            candidats = [objet.nom]
        positions: list[int] = []
        for nom in candidats:
            match = re.search(
                rf"(?<!\w){re.escape(normaliser(nom))}(?!\w)",
                texte_normalise,
            )
            if match:
                positions.append(match.start())
        if positions:
            trouves.append((min(positions), objet.nom))
    trouves.sort(key=lambda resultat: resultat[0])
    return [nom for _, nom in trouves]


def _trouver_commune_floue(texte_normalise: str, session: Session) -> str | None:
    """Repli voix : commune la plus proche d'un mot du texte (1 faute max).

    Ex. « Paraku » → « Parakou ». Rejeté si le mot est trop court ou trop
    éloigné (« coton » ne doit pas devenir « Cotonou »).
    """
    mots = re.findall(r"\b[\w']+\b", texte_normalise)
    meilleur_nom: str | None = None
    meilleur_score = 0.0
    for commune in session.scalars(select(Commune)).all():
        cible = normaliser(commune.nom)
        if len(cible) < _LONGUEUR_MIN_FLOU:
            continue
        for mot in mots:
            if len(mot) < _LONGUEUR_MIN_FLOU:
                continue
            if abs(len(mot) - len(cible)) > _ECART_LONGUEUR_MAX:
                continue
            score = SequenceMatcher(None, mot, cible).ratio()
            if score > meilleur_score:
                meilleur_score = score
                meilleur_nom = commune.nom
    if meilleur_nom is not None and meilleur_score >= _SEUIL_FLOU:
        return meilleur_nom
    return None


def _trouver_commune_alias(texte_normalise: str, session: Session) -> str | None:
    """Alias phonétiques (« bo li co » → « Bohicon ») sur le texte source."""
    for commune in session.scalars(select(Commune)).all():
        for alias in _ALIAS_COMMUNES.get(commune.nom, ()):
            if _mot_present(texte_normalise, normaliser(alias)):
                return commune.nom
    return None


def _detecter_langue(texte: str) -> str:
    """Détection heuristique minimale ; le LLM affine via extraire_avec_llm.

    Sans clé Gemini, on reste en français (structure i18n prête).
    """
    _ = texte
    return "fr"


@etape("MOTS_CLES", data_arg="texte", data_type="texte")
def extraire_avec_mots_cles(texte: str, session: Session) -> dict:
    """Extraction déterministe (gratuite, hors ligne)."""
    texte_normalise = normaliser(texte or "")
    produits = _trouver_tous_dans_texte(texte_normalise, session, Produit)
    communes = _trouver_tous_dans_texte(texte_normalise, session, Commune)
    commune = communes[0] if communes else None
    commune_floue = False
    if commune is None:
        # Repli tolérant aux fautes de transcription (voix) — avant les
        # alias : « Paraku » (1 faute) reste un match flou, pas un alias
        commune = _trouver_commune_floue(texte_normalise, session)
        commune_floue = commune is not None
    if commune is None:
        # Alias phonétiques (« bo li co » → « Bohicon ») sur le texte source
        commune = _trouver_commune_alias(texte_normalise, session)
    return {
        "produit": produits[0] if produits else None,
        "produits": produits,
        "commune": commune,
        "communes": communes,
        "langue": _detecter_langue(texte or ""),
        "commune_floue": commune_floue,
    }


@etape("EXTRACTION", data_arg="texte", data_type="texte")
def extraire_demande(texte: str, session: Session) -> dict:
    """Extrait la demande d'un message WhatsApp (voir modes ci-dessus).

    Retourne toujours {"produit", "produits", "commune", "communes", "langue"} ;
    une valeur absente vaut None (à ne pas confondre avec un prix manquant).
    """
    mode = (settings.extraction_mode or "auto").lower()

    if mode == "mots-cles":
        ignorer_etape("GEMINI", "mode_mots_cles", service="gemini", data_type="texte")
        return extraire_avec_mots_cles(texte, session)

    if mode == "llm":
        from app.services.llm import extraire_avec_llm

        demande = extraire_avec_llm(texte, session)
        if demande is not None:
            demande.setdefault("commune_floue", False)
            demande.setdefault(
                "produits",
                [demande["produit"]] if demande.get("produit") else [],
            )
            demande.setdefault(
                "communes",
                [demande["commune"]] if demande.get("commune") else [],
            )
            return demande
        logger.warning("LLM indisponible → repli sur les mots-clés")
        enregistrer_repli("GEMINI", "extraction_mots_cles", service="gemini")
        return extraire_avec_mots_cles(texte, session)

    # mode "auto" : mots-clés d'abord, LLM comble les manques
    demande = extraire_avec_mots_cles(texte, session)
    if len(demande["produits"]) > 1:
        ignorer_etape(
            "GEMINI",
            "produits_multiples_reconnus",
            service="gemini",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return demande
    if demande["produit"] is not None and demande["commune"] is not None:
        ignorer_etape(
            "GEMINI",
            "mots_cles_complets",
            service="gemini",
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return demande

    try:
        from app.services.llm import extraire_avec_llm

        llm = extraire_avec_llm(texte, session)
    except Exception:  # noqa: BLE001 — jamais de plantage pour un LLM
        logger.exception("extraction LLM indisponible → mots-clés seuls")
        llm = None
    if llm is None:
        enregistrer_repli("GEMINI", "extraction_mots_cles", service="gemini")
        return demande
    # Le LLM ne complète que les champs manquants (jamais d'écrasement)
    if demande["produit"] is None:
        demande["produit"] = llm["produit"]
        demande["produits"] = [llm["produit"]] if llm["produit"] else []
    if demande["commune"] is None:
        demande["commune"] = llm["commune"]
    if llm["langue"] and llm["langue"] != "fr":
        demande["langue"] = llm["langue"]
    return demande
