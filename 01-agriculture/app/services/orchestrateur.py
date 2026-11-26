"""Orchestrateur WhatsApp : enveloppe multilingue autour du cœur métier.

Flux phase 3 :
    audio/文本 local → STT (si audio) → traduction vers FR (si besoin)
    → extraction → prix → comparatif (cœur déterministe, prix = base)
    → traduction vers la locale → TTS (si l'origine était un audio) → envoi

Sans LLM pour les prix : le LLM (si présent) ne sert qu'à l'extraction.
"""

import logging

from sqlalchemy.orm import Session

from app.channels.base import CanalTexte
from app.config import settings
from app.i18n.messages import msg
from app.services import comparatif as comparatif_service
from app.services import geoloc
from app.services.extraction import extraire_demande
from app.services.prix import coordonnees_commune, normaliser, releves_pour_produit
from app.utils import hash_numero

logger = logging.getLogger("app.orchestrateur")

# Dernière position GPS connue par destinataire (mémoire éphémère du PoC).
# En production : une table SQLite dédiée.
_positions: dict[str, tuple[float, float]] = {}

# Dernier produit / commune cités par destinataire (conversation multi-tours :
# « prix du riz » → « Cotonou » sans re-demander le produit).
_contextes: dict[str, dict[str, str | None]] = {}


def _oublier_positions() -> None:
    """Vide la mémoire des positions et de la conversation (tests)."""
    _positions.clear()
    _contextes.clear()


def traiter_message(
    destinataire: str,
    *,
    texte: str | None,
    latitude: float | None,
    longitude: float | None,
    est_audio: bool,
    canal: CanalTexte,
    session: Session,
    audio_bytes: bytes | None = None,
) -> None:
    """Traite un message WhatsApp et envoie la réponse via `canal`.

    - audio avec octets → STT puis réponse (audio si possible) ;
    - audio sans octets → message « bientôt » (repli) ;
    - GPS → mémorisé pour la prochaine demande ;
    - texte → extraction, puis comparatif honnête (base seule).
    """
    try:
        _traiter(
            destinataire,
            texte=texte,
            latitude=latitude,
            longitude=longitude,
            est_audio=est_audio,
            audio_bytes=audio_bytes,
            canal=canal,
            session=session,
        )
    except Exception:  # noqa: BLE001 — on ne fuite jamais d'erreur au canal
        logger.exception("erreur de traitement msg=%s", hash_numero(destinataire))
        try:
            canal.envoyer_texte(destinataire, msg("erreur"))
        except Exception:  # noqa: BLE001 — le canal peut aussi être en panne
            logger.exception(
                "échec d'envoi du message d'erreur msg=%s", hash_numero(destinataire)
            )


def _envoyer(
    destinataire: str,
    texte: str,
    *,
    veut_audio: bool,
    langue: str,
    canal: CanalTexte,
) -> None:
    """Envoie la réponse : note vocale si demandée, sinon texte.

    Si le TTS échoue (langue non couverte, pas de token), on retombe
    toujours sur le texte — l'utilisateur reçoit quelque chose d'honnête.
    """
    if veut_audio:
        try:
            from app.services.traduction_voix import tts

            audio = tts(texte, langue)
            canal.envoyer_audio(destinataire, audio, "audio/ogg")
            return
        except NotImplementedError:
            logger.warning("canal sans audio → envoi texte")
        except Exception:  # noqa: BLE001
            logger.exception("TTS échoué → repli texte")
    canal.envoyer_texte(destinataire, texte)


def _stt_si_audio(
    est_audio: bool, audio_bytes: bytes | None, texte: str | None
) -> tuple[str | None, str, bool]:
    """Retourne (texte, langue, veut_audio).

    - message texte  → (texte, "fr", False) ;
    - audio sans octets → (None, "fr", True) ; l'appelant répond « bientôt » ;
    - audio avec octets → STT → (transcription, langue, True).
    """
    if not est_audio:
        return texte, "fr", False
    if audio_bytes is None:
        return None, "fr", True
    try:
        from app.services.traduction_voix import stt

        transcrit, langue = stt(audio_bytes)
        logger.info("STT ok langue=%s longueur=%d", langue, len(transcrit))
        return transcrit, langue, True
    except Exception:  # noqa: BLE001
        logger.exception("STT indisponible → message « bientôt »")
        return None, "fr", True


def _traduire_si_besoin(texte: str, src: str, tgt: str) -> str:
    """Traduit si nécessaire ; en cas d'échec, renvoie le texte source."""
    if src == tgt:
        return texte
    try:
        from app.services.traduction_voix import traduire

        return traduire(texte, src=src, tgt=tgt)
    except Exception:  # noqa: BLE001
        logger.exception("traduction %s→%s échouée → texte source", src, tgt)
        return texte


def _traiter(
    destinataire: str,
    *,
    texte: str | None,
    latitude: float | None,
    longitude: float | None,
    est_audio: bool,
    audio_bytes: bytes | None,
    canal: CanalTexte,
    session: Session,
) -> None:
    # 1. GPS : on le retient même avant tout traitement
    if latitude is not None and longitude is not None:
        _positions[destinataire] = (latitude, longitude)

    # 2. Enveloppe d'entrée : STT si audio
    texte_entree, langue, veut_audio = _stt_si_audio(est_audio, audio_bytes, texte)

    if veut_audio and not (texte_entree or "").strip():
        # Pas de transcription possible → réponse texte « bientôt »
        canal.envoyer_texte(destinataire, msg("audio_bientot"))
        return

    corps = (texte_entree or "").strip()
    if not corps:
        if (
            latitude is not None and longitude is not None
        ) or destinataire in _positions:
            canal.envoyer_texte(destinataire, msg("precision_produit"))
        else:
            canal.envoyer_texte(destinataire, msg("accueil"))
        return

    # 3. Langue : STT/MMS l'ont donnée sinon on sonde (token HF optionnel)
    if langue == "fr":
        try:
            from app.services.traduction_voix import detecter_langue

            langue = detecter_langue(corps)
        except Exception:  # noqa: BLE001
            pass

    # 4. Traduction vers le français pour le cœur métier
    corps_fr = _traduire_si_besoin(corps, src=langue, tgt="fr")

    # 5. Cœur déterministe : extraction → prix → comparatif (FR)
    demande = extraire_demande(corps_fr, session)
    produit = demande["produit"]
    commune = demande["commune"]
    if demande["langue"] and demande["langue"] != "fr":
        langue = demande["langue"]

    ctx = _contextes.setdefault(destinataire, {})
    corps_n = normaliser(corps_fr)

    if produit is None:
        # Réponse type « Cotonou » après « prix du riz » → on complete le produit
        if (
            commune is not None
            and ctx.get("produit")
            and corps_n == normaliser(commune)
        ):
            produit = ctx["produit"]
        else:
            if commune:
                ctx["commune"] = commune
            _envoyer(
                destinataire,
                msg("precision_produit", langue),
                veut_audio=veut_audio,
                langue=langue,
                canal=canal,
            )
            return

    lat, lon = latitude, longitude
    if lat is None or lon is None:
        position = _positions.get(destinataire)
        if position is not None:
            lat, lon = position

    if commune is None and lat is None:
        # Mémorise le produit pendant qu'on attend la commune
        ctx["produit"] = produit
        if ctx.get("commune"):
            commune = ctx["commune"]
        else:
            _envoyer(
                destinataire,
                msg("precision_commune", langue),
                veut_audio=veut_audio,
                langue=langue,
                canal=canal,
            )
            return

    # Figge le contexte pour les tours suivants
    if produit:
        ctx["produit"] = produit
    if commune:
        ctx["commune"] = commune

    rayon = settings.rayon_recherche_km
    if commune is not None:
        releves = releves_pour_produit(
            session, produit, commune=commune, rayon_km=rayon
        )
    else:
        releves = releves_pour_produit(
            session, produit, lat=lat, lon=lon, rayon_km=rayon
        )

    # 6. Marché le plus proche (Haversine, sans IA)
    marche_proche_nom = None
    distance_km = None
    if releves:
        point_lat, point_lon = lat, lon
        if point_lat is None and commune is not None:
            coords = coordonnees_commune(session, commune)
            if coords is not None:
                point_lat, point_lon = coords
        if point_lat is not None and point_lon is not None:
            un_par_marche = {r.marche_id: r.marche for r in releves}
            proche = geoloc.marche_le_plus_proche(
                point_lat, point_lon, list(un_par_marche.values())
            )
            if proche is not None:
                marche_proche_nom = proche.nom
                distance_km = geoloc.haversine_km(
                    point_lat, point_lon, proche.latitude, proche.longitude
                )

    reponse_fr = comparatif_service.texte_comparatif(
        produit,
        releves,
        marche_proche_nom=marche_proche_nom,
        distance_km=distance_km,
        delai_jours=settings.delai_prix_ancien_jours,
    )

    logger.info(
        "traitement msg=%s produit=%s commune=%s langue=%s releves=%d audio=%s",
        hash_numero(destinataire),
        produit,
        commune,
        langue,
        len(releves),
        veut_audio,
    )

    # 7. Enveloppe de sortie : traduction puis TTS si demandé
    reponse_finale = _traduire_si_besoin(reponse_fr, src="fr", tgt=langue)
    _envoyer(
        destinataire,
        reponse_finale,
        veut_audio=veut_audio,
        langue=langue,
        canal=canal,
    )
