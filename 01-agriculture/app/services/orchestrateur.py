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
from dataclasses import dataclass, field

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
from app.services.extraction import extraire_avec_mots_cles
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


@dataclass
class ContexteConversation:
    """État éphémère d'une demande en attente de précisions."""

    langue_init: str | None = None
    attente: str | None = None
    produit: str | None = None
    commune: str | None = None
    produits_multi: list[str] = field(default_factory=list)
    communes_multi: list[str] = field(default_factory=list)


# Les précisions en attente sont effacées dès que la demande est traitée.
_contextes: dict[str, ContexteConversation] = {}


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
    - plusieurs produits → commune demandée séparément pour chacun, puis
      comparatifs regroupés dans une réponse texte et vocale ;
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
    contexte = _contextes.get(destinataire)
    return contexte.langue_init if contexte and contexte.langue_init else "fr"


def _effacer_demande(ctx: ContexteConversation) -> None:
    """Efface les précisions métier sans perdre la langue de la conversation."""
    ctx.attente = None
    ctx.produit = None
    ctx.commune = None
    ctx.produits_multi.clear()
    ctx.communes_multi.clear()


def _comparatif_pour_commune(
    session: Session,
    produit: str,
    commune: str,
    lat: float | None,
    lon: float | None,
) -> tuple[str, int]:
    """Construit un comparatif limité à la commune demandée."""
    releves = releves_pour_produit(
        session,
        produit,
        commune=commune,
        rayon_km=settings.rayon_recherche_km,
    )

    marche_proche_nom = None
    distance_km = None
    if releves:
        point_lat, point_lon = lat, lon
        if point_lat is None or point_lon is None:
            coords = coordonnees_commune(session, commune)
            if coords is not None:
                point_lat, point_lon = coords
        if point_lat is not None and point_lon is not None:
            marches = {releve.marche_id: releve.marche for releve in releves}
            proche = geoloc.marche_le_plus_proche(
                point_lat, point_lon, list(marches.values())
            )
            if proche is not None:
                marche_proche_nom = proche.nom
                distance_km = geoloc.haversine_km(
                    point_lat, point_lon, proche.latitude, proche.longitude
                )

    reponse = comparatif_service.texte_comparatif(
        produit,
        releves,
        marche_proche_nom=marche_proche_nom,
        distance_km=distance_km,
        delai_jours=settings.delai_prix_ancien_jours,
    )
    return reponse, len(releves)


def _repondre_produits_multiples(
    destinataire: str,
    produits: list[str],
    communes: list[str],
    *,
    lat: float | None,
    lon: float | None,
    langue_init: str,
    canal: CanalTexte,
    session: Session,
) -> None:
    """Assemble chaque comparatif puis envoie un texte et un vocal combinés."""
    reponses = [
        _comparatif_pour_commune(session, produit, commune, lat, lon)[0]
        for produit, commune in zip(produits, communes, strict=True)
    ]
    _envoyer(
        destinataire,
        "\n\n".join(reponses),
        langue_init=langue_init,
        canal=canal,
    )


def _gerer_demande_multi(
    destinataire: str,
    produits: list[str],
    commune: str | None,
    communes: list[str],
    *,
    nouvelle_demande_prix: bool,
    ctx: ContexteConversation,
    lat: float | None,
    lon: float | None,
    langue_init: str,
    canal: CanalTexte,
    session: Session,
) -> bool:
    """Gère la collecte séquentielle des communes pour plusieurs produits."""
    if ctx.attente == "communes_multi" and not produits:
        lieux_reconnus = communes or ([commune] if commune is not None else [])
        if lieux_reconnus and not nouvelle_demande_prix:
            places_restantes = len(ctx.produits_multi) - len(ctx.communes_multi)
            ctx.communes_multi.extend(lieux_reconnus[:places_restantes])
            if len(ctx.communes_multi) < len(ctx.produits_multi):
                produit_suivant = ctx.produits_multi[len(ctx.communes_multi)]
                _envoyer(
                    destinataire,
                    fr.precision_commune_produit(produit_suivant),
                    langue_init=langue_init,
                    canal=canal,
                )
                return True

            produits_en_attente = ctx.produits_multi.copy()
            communes_recues = ctx.communes_multi.copy()
            _effacer_demande(ctx)
            _repondre_produits_multiples(
                destinataire,
                produits_en_attente,
                communes_recues,
                lat=lat,
                lon=lon,
                langue_init=langue_init,
                canal=canal,
                session=session,
            )
            return True

        if not nouvelle_demande_prix:
            produit_courant = ctx.produits_multi[len(ctx.communes_multi)]
            _envoyer(
                destinataire,
                fr.precision_commune_produit(produit_courant),
                langue_init=langue_init,
                canal=canal,
            )
            return True

        _effacer_demande(ctx)

    if len(produits) > 1:
        _effacer_demande(ctx)
        communes_a_utiliser: list[str] | None = None
        if len(communes) == len(produits):
            communes_a_utiliser = communes
        elif len(communes) == 1:
            communes_a_utiliser = [communes[0]] * len(produits)
        elif not communes and commune is not None:
            communes_a_utiliser = [commune] * len(produits)

        if communes_a_utiliser is not None:
            _repondre_produits_multiples(
                destinataire,
                produits,
                communes_a_utiliser,
                lat=lat,
                lon=lon,
                langue_init=langue_init,
                canal=canal,
                session=session,
            )
        else:
            ctx.produits_multi = produits.copy()
            ctx.communes_multi = []
            ctx.attente = "communes_multi"
            _envoyer(
                destinataire,
                fr.precision_commune_produit(produits[0]),
                langue_init=langue_init,
                canal=canal,
            )
        return True

    if produits and ctx.attente == "communes_multi":
        _effacer_demande(ctx)

    return False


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
        _contextes.setdefault(destinataire, ContexteConversation()).langue_init = (
            langue_reponse
        )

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
    ctx = _contextes.setdefault(destinataire, ContexteConversation())
    langue_init = langue_reponse or ("fon" if langue == "fon" else "fr")
    ctx.langue_init = langue_init

    # 4. Traduction vers le français pour le cœur métier
    corps_fr = _traduire_si_besoin(corps, src=langue, tgt="fr")

    # 5. Cœur déterministe : extraction → prix → comparatif (FR)
    demande = extraire_avec_mots_cles(corps_fr, session)
    # La traduction du fon peut perdre un nom de lieu ; chercher aussi dans
    # le texte source, mais ne jamais laisser le LLM inventer un champ absent.
    if langue != "fr" and corps != corps_fr:
        demande_src = extraire_avec_mots_cles(corps, session)
        produits_traduits = demande.get("produits") or []
        produits_source = demande_src.get("produits") or []
        if produits_source:
            produits = produits_source + [
                produit
                for produit in produits_traduits
                if produit not in produits_source
            ]
            demande["produits"] = produits
            demande["produit"] = produits[0]
        elif demande["produit"] is None and demande_src["produit"] is not None:
            demande["produit"] = demande_src["produit"]

        communes_traduites = demande.get("communes") or []
        communes_source = demande_src.get("communes") or []
        if communes_source:
            communes = communes_source + [
                commune
                for commune in communes_traduites
                if commune not in communes_source
            ]
            demande["communes"] = communes
            demande["commune"] = communes[0]
        if demande["commune"] is None and demande_src["commune"] is not None:
            demande["commune"] = demande_src["commune"]
            demande["commune_floue"] = demande_src.get("commune_floue", False)

    produits = demande.get("produits") or (
        [demande["produit"]] if demande["produit"] is not None else []
    )
    produit = produits[0] if produits else None
    commune = demande["commune"]
    communes = demande.get("communes") or []
    if demande["langue"] == "fon":
        langue = "fon"
    elif demande["langue"] not in (None, "fr"):
        langue = "fr"

    corps_n = normaliser(corps_fr)
    demande_prix_sans_produit = produit is None and bool(
        re.search(r"\b(prix|combien|coute|cout)\b", corps_n)
    )

    # Une commune unique s'applique à toute la liste; plusieurs communes
    # explicites sont associées aux produits dans l'ordre où ils sont cités.
    # Sans correspondance claire, on demande chaque commune séparément.
    lat, lon = latitude, longitude
    if lat is None or lon is None:
        position = _positions.get(destinataire)
        if position is not None:
            lat, lon = position
    if _gerer_demande_multi(
        destinataire,
        produits,
        commune,
        communes,
        nouvelle_demande_prix=demande_prix_sans_produit,
        ctx=ctx,
        lat=lat,
        lon=lon,
        langue_init=langue_init,
        canal=canal,
        session=session,
    ):
        return

    attente = ctx.attente

    if produit is None:
        if _est_demande_marches_proches(corps_fr):
            _effacer_demande(ctx)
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
            and ctx.produit
            and not demande_prix_sans_produit
        ):
            produit = ctx.produit
        else:
            if attente == "commune" and ctx.produit and commune is None:
                reponse = msg("precision_commune")
            elif commune is not None:
                # La demande de prix n'identifie pas le produit : demander
                # celui-ci, en gardant uniquement la commune de cette demande.
                ctx.produit = None
                ctx.commune = commune
                ctx.attente = "produit"
                reponse = msg("precision_produit")
            else:
                if attente != "produit":
                    _effacer_demande(ctx)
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
        commune = ctx.commune

    # ── La recherche de prix exige une commune indiquée dans cette demande
    # ou dans la réponse à la question de précision. La GPS sert à calculer
    # la proximité, pas à choisir silencieusement une région de prix.
    if commune is None:
        ctx.produit = produit
        ctx.commune = None
        ctx.attente = "commune"
        ignorer_etape("PRIX_BASE", "commune_absente", service="base")
        _envoyer(
            destinataire,
            msg("precision_commune"),
            langue_init=langue_init,
            canal=canal,
        )
        return

    reponse_fr, nombre_releves = _comparatif_pour_commune(
        session, produit, commune, lat, lon
    )
    _effacer_demande(ctx)

    logger.info(
        "traitement msg=%s produit=%s commune=%s langue=%s langue_init=%s "
        "releves=%d audio=%s",
        hash_numero(destinataire),
        produit,
        commune,
        langue,
        langue_init,
        nombre_releves,
        veut_audio,
    )

    # 7. Enveloppe de sortie : texte FR + vocal dans la langue d'initiation
    _envoyer(
        destinataire,
        reponse_fr,
        langue_init=langue_init,
        canal=canal,
    )
