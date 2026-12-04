"""Orchestrateur WhatsApp : enveloppe multilingue autour du cœur métier.

Flux phase 3 :
    audio/texte local → STT (si audio) → traduction vers FR (si besoin)
    → extraction → prix → comparatif (cœur déterministe, prix = base)
    → envoi : texte TOUJOURS en français + note vocale dans la langue
      d'initiation de la discussion.

Règle de langue stricte :
    - Français  → texte FR + audio FR
    - Fon       → texte FR + audio fon  (traduit fr→fon avant TTS)
    Si la traduction fon échoue → texte FR seulement (pas d'audio cassé).

Sans LLM pour les prix : le LLM (si présent) ne sert qu'à l'extraction.
"""

import logging
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.channels.base import CanalTexte
from app.config import settings
from app.db.models import Marche
from app.i18n import fr
from app.i18n.messages import msg
from app.observability.trace import (
    enregistrer_repli,
    ignorer_etape,
    record_event,
    set_language,
)
from app.services import comparatif as comparatif_service
from app.services import geoloc
from app.services.extraction import extraire_avec_mots_cles, extraire_demande
from app.services.prix import coordonnees_commune, normaliser, releves_pour_produit
from app.utils import hash_numero

logger = logging.getLogger("app.orchestrateur")

# ── Détection locale de langue (sans réseau, sans token HF) ──────────────────
# Caractères très caractéristiques, quasi absents du français standard.
_CHARS_FON = "ɛɔɖƆƐ"


def _detecter_langue_locale(texte: str) -> str:
    """Heuristique rapide : fon ou français (zéro réseau).

    Le fon latinisé informel (sans diacritiques) reste détecté comme « fr »
    ici ; la détection HF prend le relais si le token est disponible.
    """
    if any(c in texte for c in _CHARS_FON):
        return "fon"
    # Heuristique supplémentaire : mots français courants → fr assuré
    sans_accents = "".join(
        c
        for c in unicodedata.normalize("NFKD", texte.lower())
        if not unicodedata.combining(c)
    )
    mots = set(re.findall(r"\b[\w']+\b", sans_accents))
    _MARQUEURS_FR = frozenset(
        {
            "prix",
            "du",
            "de",
            "le",
            "la",
            "les",
            "des",
            "au",
            "marche",
            "combien",
            "bonjour",
            "soja",
            "riz",
            "mais",
            "piment",
            "haricot",
            "igname",
            "manioc",
            "tomate",
            "cotonou",
            "bohicon",
            "parakou",
            "natitingou",
        }
    )
    if mots & _MARQUEURS_FR:
        return "fr"
    return "fr"  # repli sûr


# ── État en mémoire ──────────────────────────────────────────────────────────
# Dernière position GPS connue par destinataire (mémoire éphémère du PoC).
# En production : une table SQLite dédiée.
_positions: dict[str, tuple[float, float]] = {}

# Produit/commune conservés uniquement le temps de répondre à une question
# de précision. Ils sont effacés dès que la demande est traitée.
_contextes: dict[str, dict[str, str | None]] = {}


def _est_demande_marches_proches(texte: str) -> bool:
    """Reconnaît une demande de marchés proches sans demande de prix."""
    texte_normalise = normaliser(texte)
    return bool(
        re.search(r"\bmarches?\b", texte_normalise)
        and re.search(r"\b(proch\w*|proxim\w*|pres)\b", texte_normalise)
    )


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
    langue: str | None = None,
    langue_reponse: str | None = None,
) -> str:
    """Traite un message WhatsApp et envoie la réponse via `canal`.

    - audio avec octets → STT puis réponse (audio si possible) ;
    - audio sans octets → message « bientôt » (repli) ;
    - GPS → mémorisé pour la prochaine demande ;
    - texte → extraction, puis comparatif honnête (base seule) ;
    - `langue` : langue déjà connue de l'appelant (STT fait en amont).

    Sorties : texte TOUJOURS en français + note vocale dans la langue
    d'initiation de la discussion (best effort).
    """
    try:
        _traiter(
            destinataire,
            texte=texte,
            latitude=latitude,
            longitude=longitude,
            est_audio=est_audio,
            audio_bytes=audio_bytes,
            langue=langue,
            langue_reponse=langue_reponse,
            canal=canal,
            session=session,
        )
    except Exception:  # noqa: BLE001 — on ne fuite jamais d'erreur au canal
        logger.exception("erreur de traitement msg=%s", hash_numero(destinataire))
        try:
            _envoyer(
                destinataire,
                msg("erreur"),
                langue_init=_langue_init(destinataire),
                canal=canal,
            )
        except Exception:  # noqa: BLE001 — le canal peut aussi être en panne
            logger.exception(
                "échec d'envoi du message d'erreur msg=%s", hash_numero(destinataire)
            )
    return _langue_init(destinataire)


def _langue_init(destinataire: str) -> str:
    """Langue d'initiation de la discussion (défaut : français)."""
    return (_contextes.get(destinataire) or {}).get("langue_init") or "fr"


def _envoyer(
    destinataire: str,
    texte_fr: str,
    *,
    langue_init: str,
    canal: CanalTexte,
) -> None:
    """Envoie la réponse : texte français TOUJOURS + vocal (langue d'initiation).

    Règle stricte (fix A2) :
    - Le texte est toujours en français (envoyé en premier = repli garanti).
    - La note vocale utilise un résumé court traduit dans la langue d'initiation.
    - Si la traduction fr→fon retourne le texte français intact (service-ia
      absent), on n'envoie PAS d'audio → jamais d'audio fon lisant du français.
    """
    canal.envoyer_texte(destinataire, texte_fr)
    if not texte_fr.strip():
        return
    try:
        from app.services.traduction_voix import tts

        # Résumé court + phrases naturelles pour l'oral (Piper lit des
        # phrases complètes, pas des puces)
        texte_vocal_fr = fr.phraser_pour_voix(fr.resumer_pour_voix(texte_fr))

        if langue_init != "fr":
            # Traduction fr → langue d'initiation
            texte_vocal = _traduire_si_besoin(texte_vocal_fr, src="fr", tgt=langue_init)
            # Guard A2 : si le texte n'a pas bougé, la traduction a échoué
            # (service-ia indisponible). On abandonne l'audio proprement.
            if texte_vocal == texte_vocal_fr:
                logger.warning(
                    "traduction fr→%s indisponible → audio supprimé "
                    "(le texte français a déjà été envoyé)",
                    langue_init,
                )
                enregistrer_repli(
                    "TTS",
                    f"trad_fr_{langue_init}_indispo",
                    service="service-ia",
                    language=langue_init,
                )
                return
        else:
            texte_vocal = texte_vocal_fr

        record_event(
            "TTS_ENTREE",
            service="interne",
            direction="entrant",
            data_type="texte",
            size_bytes=len(texte_vocal.encode("utf-8")),
            language=langue_init,
        )
        audio = tts(texte_vocal, langue_init)
        canal.envoyer_audio(destinataire, audio, "audio/ogg")
    except NotImplementedError:
        logger.warning("canal sans audio → texte seul")
        enregistrer_repli("TTS", "canal_sans_audio", service="interne")
    except Exception:  # noqa: BLE001
        logger.warning("TTS échoué → texte seul")
        enregistrer_repli("TTS", "reponse_texte", service="huggingface")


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
        ignorer_etape(
            "ASR_HF",
            "octets_audio_absents",
            service="huggingface",
            data_type="audio",
        )
        ignorer_etape(
            "ASR_GEMINI",
            "octets_audio_absents",
            service="gemini",
            data_type="audio",
        )
        return None, "fr", True
    try:
        from app.services.traduction_voix import stt

        transcrit, langue = stt(audio_bytes)
        logger.info("STT ok langue=%s longueur=%d", langue, len(transcrit))
        return transcrit, langue, True
    except Exception:  # noqa: BLE001
        logger.warning("STT indisponible → message « bientôt »")
        return None, "fr", True


def _traduire_si_besoin(texte: str, src: str, tgt: str) -> str:
    """Traduit si nécessaire ; en cas d'échec, renvoie le texte source."""
    if src == tgt:
        ignorer_etape(
            f"TRADUCTION_{src.upper()}_{tgt.upper()}",
            "langue_identique",
            service="huggingface",
            language=src,
            data_type="texte",
            size_bytes=len(texte.encode("utf-8")),
        )
        return texte
    try:
        from app.services.traduction_voix import traduire

        return traduire(texte, src=src, tgt=tgt)
    except Exception as exc:  # noqa: BLE001
        from app.observability.trace import exception_details

        _, _, cause = exception_details(exc)
        logger.warning(
            "traduction %s→%s échouée cause=%s → texte source", src, tgt, cause
        )
        enregistrer_repli(
            f"TRADUCTION_{src.upper()}_{tgt.upper()}",
            cause,
            service="huggingface",
            language=src,
        )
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
    langue: str | None = None,
    langue_reponse: str | None = None,
) -> None:
    if langue_reponse not in {"fr", "fon"}:
        langue_reponse = None
    elif langue_reponse:
        _contextes.setdefault(destinataire, {})["langue_init"] = langue_reponse

    ignorer_etape(
        "AGROFLUX",
        "prix_lus_depuis_la_base_locale",
        service="agroflux",
    )

    # 1. GPS : on le retient même avant tout traitement
    if latitude is not None and longitude is not None:
        _positions[destinataire] = (latitude, longitude)

    # 2. Enveloppe d'entrée : STT si audio (ou langue fournie par l'appelant)
    texte_entree, langue_stt, veut_audio = _stt_si_audio(est_audio, audio_bytes, texte)
    langue = langue or langue_stt
    if langue not in {"fr", "fon"}:
        langue = "fr"

    if veut_audio and not (texte_entree or "").strip():
        # Pas de transcription possible → réponse texte « bientôt »
        _envoyer(
            destinataire,
            msg("audio_bientot"),
            langue_init=_langue_init(destinataire),
            canal=canal,
        )
        return

    corps = (texte_entree or "").strip()
    if not corps:
        if (
            latitude is not None and longitude is not None
        ) or destinataire in _positions:
            reponse = msg("precision_produit")
        else:
            reponse = msg("accueil")
        _envoyer(
            destinataire,
            reponse,
            langue_init=_langue_init(destinataire),
            canal=canal,
        )
        return

    # 3. Langue : heuristique locale d'abord (zéro réseau) puis HF si disponible
    #    Fix A1 : _stt_si_audio retourne toujours "fr" pour les messages texte,
    #    donc on doit détecter la langue ici AVANT d'utiliser la voix de réponse.
    if langue == "fr":
        # Passe 1 : détection locale rapide (caractères fon, marqueurs français)
        langue_locale = _detecter_langue_locale(corps)
        if langue_locale != "fr":
            langue = langue_locale
            record_event(
                "DETECTION_LANGUE",
                service="interne",
                direction="entrant",
                data_type="texte",
                size_bytes=len(corps.encode("utf-8")),
                language=langue,
                cause="heuristique_locale",
            )
        else:
            # Passe 2 : classifieur HF (optionnel, améliore le fon latinisé)
            try:
                from app.services.traduction_voix import detecter_langue

                langue_hf = detecter_langue(corps)
                if langue_hf != "fr":
                    langue = langue_hf
            except Exception:  # noqa: BLE001
                pass
    set_language(langue)

    # Sans choix manuel, la langue détectée sur le message courant pilote la
    # voix de réponse ; le choix explicite de la démo reste prioritaire.
    ctx = _contextes.setdefault(destinataire, {})
    ctx["langue_init"] = langue_reponse or langue
    langue_init = ctx["langue_init"]

    # 4. Traduction vers le français pour le cœur métier
    corps_fr = _traduire_si_besoin(corps, src=langue, tgt="fr")

    # 5. Cœur déterministe : extraction → prix → comparatif (FR)
    if _est_demande_marches_proches(corps_fr):
        demande = extraire_avec_mots_cles(corps_fr, session)
        if demande["produit"] is not None:
            demande = extraire_demande(corps_fr, session)
    else:
        # 1) déterministe sur la traduction (rapide)
        demande = extraire_avec_mots_cles(corps_fr, session)
        # 2) Voix : la traduction peut perdre les noms de lieux (« bó li co »
        # → « Bohicon » disparaît). Champs manquants → mots-clés + alias sur
        # le texte SOURCE, avant tout appel de LLM (~6 gagnés par note vocale).
        if (
            langue != "fr"
            and corps != corps_fr
            and (demande["produit"] is None or demande["commune"] is None)
        ):
            demande_src = extraire_avec_mots_cles(corps, session)
            if demande["produit"] is None and demande_src["produit"] is not None:
                demande["produit"] = demande_src["produit"]
            if demande["commune"] is None and demande_src["commune"] is not None:
                demande["commune"] = demande_src["commune"]
                demande["commune_floue"] = demande_src.get("commune_floue", False)
        # 3) encore incomplet → LLM (selon EXTRACTION_MODE, dernier recours)
        if demande["produit"] is None or demande["commune"] is None:
            demande_llm = extraire_demande(corps_fr, session)
            if demande["produit"] is None:
                demande["produit"] = demande_llm["produit"]
            if demande["commune"] is None:
                demande["commune"] = demande_llm["commune"]
                demande["commune_floue"] = demande_llm.get("commune_floue", False)
            if demande.get("langue") in (None, "fr"):
                demande["langue"] = demande_llm.get("langue") or demande.get("langue")
    produit = demande["produit"]
    commune = demande["commune"]
    if demande["langue"] == "fon":
        langue = "fon"
    elif demande["langue"] not in (None, "fr"):
        langue = "fr"

    corps_n = normaliser(corps_fr)
    attente = ctx.get("attente")
    demande_prix_sans_produit = produit is None and bool(
        re.search(r"\b(prix|combien|coute|cout)\b", corps_n)
    )

    if produit is None:
        if _est_demande_marches_proches(corps_fr):
            ctx["produit"] = None
            ctx["commune"] = None
            ctx["attente"] = None
            position = (
                (latitude, longitude)
                if latitude is not None and longitude is not None
                else _positions.get(destinataire)
            )
            if position is None:
                _envoyer(
                    destinataire,
                    msg("position_requise"),
                    langue_init=langue_init,
                    canal=canal,
                )
                return

            point_lat, point_lon = position
            marches = session.scalars(
                select(Marche).options(joinedload(Marche.commune))
            ).all()
            marches_tries = sorted(
                (
                    (
                        marche,
                        geoloc.haversine_km(
                            point_lat,
                            point_lon,
                            marche.latitude,
                            marche.longitude,
                        ),
                    )
                    for marche in marches
                ),
                key=lambda resultat: resultat[1],
            )[:5]
            if not marches_tries:
                reponse_fr = msg("aucun_marche_geolocalise")
            else:
                lignes = [msg("marches_proches")]
                lignes.extend(
                    fr.ligne_marche_proche(
                        marche.nom,
                        marche.commune.nom,
                        distance,
                    )
                    for marche, distance in marches_tries
                )
                lignes.append(msg("distance_approximative"))
                reponse_fr = "\n".join(lignes)

            _envoyer(
                destinataire,
                reponse_fr,
                langue_init=langue_init,
                canal=canal,
            )
            return

        # Réponse à « Dans quelle commune ? » : consommer le produit en attente
        # seulement pour une réponse de lieu, jamais pour une nouvelle demande.
        if (
            commune is not None
            and attente == "commune"
            and ctx.get("produit")
            and not demande_prix_sans_produit
        ):
            produit = ctx["produit"]
        else:
            if attente == "commune" and ctx.get("produit") and commune is None:
                reponse = msg("precision_commune")
            elif commune is not None:
                # La demande de prix n'identifie pas le produit : demander
                # celui-ci, en gardant uniquement la commune de cette demande.
                ctx["produit"] = None
                ctx["commune"] = commune
                ctx["attente"] = "produit"
                reponse = msg("precision_produit")
            else:
                if attente != "produit":
                    ctx["produit"] = None
                    ctx["commune"] = None
                    ctx["attente"] = None
                reponse = msg("precision_produit")
            ignorer_etape("PRIX_BASE", "produit_absent", service="base")
            _envoyer(
                destinataire,
                reponse,
                langue_init=langue_init,
                canal=canal,
            )
            return

    # Réponse à « Quel produit ? » : compléter avec la commune de la demande
    # en attente. Une nouvelle demande de prix doit toujours préciser sa région.
    if (
        produit is not None
        and commune is None
        and attente == "produit"
        and not re.search(r"\b(prix|combien|coute|cout)\b", corps_n)
    ):
        commune = ctx.get("commune")

    # ── Récupérer la position GPS mémorisée (pour le marché le plus proche) ──
    lat, lon = latitude, longitude
    if lat is None or lon is None:
        position = _positions.get(destinataire)
        if position is not None:
            lat, lon = position

    # ── Localisation : commune mémorisée, extraite du message, ou GPS ─────────
    # Sans GPS ni commune → on redemande la commune (« prix du soja »).
    # Avec un GPS partagé, on interroge la base par coordonnées (ci-dessous) ;
    # « prix du soja à Bohicon » → commune directement extraite.
    if commune is None:
        # Mémoriser uniquement la demande incomplète du tour courant.
        ctx["produit"] = produit
        ctx["commune"] = None
        if lat is None or lon is None:
            ctx["attente"] = "commune"
            ignorer_etape("PRIX_BASE", "commune_absente", service="base")
            _envoyer(
                destinataire,
                msg("precision_commune"),
                langue_init=langue_init,
                canal=canal,
            )
            return
        # GPS mémorisé → pas de commune à redemander, requête par coordonnées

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
    ctx["produit"] = None
    ctx["commune"] = None
    ctx["attente"] = None

    logger.info(
        "traitement msg=%s produit=%s commune=%s langue=%s langue_init=%s "
        "releves=%d audio=%s",
        hash_numero(destinataire),
        produit,
        commune,
        langue,
        langue_init,
        len(releves),
        veut_audio,
    )

    # 7. Enveloppe de sortie : texte FR + vocal dans la langue d'initiation
    _envoyer(
        destinataire,
        reponse_fr,
        langue_init=langue_init,
        canal=canal,
    )
