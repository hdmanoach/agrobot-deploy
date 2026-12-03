"""Connecteur AgroFlux Bénin (https://agrofluxdata.com).

Deux accès complémentaires :
1. Scraping du référentiel public `/donnees` (sans clé) :
   10 produits + 229 marchés (IDs, noms, régions) → CSV dans data/.
2. API officielle `/api/v1` avec clé gratuite (`/api/access`) :
   `prices/latest` → relevés réels importés en base (source AGROFLUX).

Les services de calcul (prix, geoloc, comparatif) ne changent pas.
"""

import csv
import html as html_module
import json
import logging
import re
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import DATA_DIR, settings
from app.db.models import Commune, Marche, Produit, RelevePrix
from app.observability.http import ExternalCall, get_http_client, observed_http_request
from app.services.prix import normaliser

logger = logging.getLogger("app.agroflux")

SOURCE_AGROFLUX = "AGROFLUX"
# Fichiers de référence produits par le scraper (séparés du seed local)
FICHIER_PRODUITS = "agroflux_produits.csv"
FICHIER_MARCHES = "agroflux_marches.csv"
# Pagination : 10 000 lignes max par export, on reste large mais borné
_MAX_PAGES_PRIX = 10
_PAR_PAGE = 200


class AgrofluxError(RuntimeError):
    """Erreur AgroFlux (réseau, format inattendu, clé refusée)."""


# ---------------------------------------------------------------------------
# 1. Scraping du référentiel public (sans clé)
# ---------------------------------------------------------------------------


def _extraire_data_page(page_html: str) -> dict:
    """Récupère le JSON Inertia `data-page` embarqué dans le HTML."""
    match = re.search(r"data-page='([^']+)'", page_html) or re.search(
        r'data-page="([^"]+)"', page_html
    )
    if not match:
        raise AgrofluxError(
            "data-page introuvable dans /donnees (page modifiée ou bloqueur ?)."
        )
    return json.loads(html_module.unescape(match.group(1)))


def scraper_referentiel(client: httpx.Client | None = None) -> dict:
    """GET /donnees → {"produits": [...], "marches": [...], "regions": [...]}.

    Chaque produit : {"id_produit", "nom"}
    Chaque marché  : {"id_marche", "nom", "nom_region"}
    """
    url = f"{settings.agroflux_base_url.rstrip('/')}/donnees"
    cli = client or get_http_client()
    reponse = observed_http_request(
        cli,
        "GET",
        url,
        call=ExternalCall(
            stage="AGROFLUX_REFERENTIEL",
            service="agroflux",
            host=url,
            data_type="json",
        ),
        headers={"User-Agent": "AgroFlux-PoC/1.0"},
        timeout=30.0,
        follow_redirects=True,
    )
    reponse.raise_for_status()

    data = _extraire_data_page(reponse.text)
    props = data.get("props", {})
    produits = props.get("produits") or []
    marches = props.get("marches") or []
    if not produits or not marches:
        raise AgrofluxError("Référentiel vide dans /donnees.")
    regions = sorted({m.get("nom_region", "") for m in marches if m.get("nom_region")})
    return {"produits": produits, "marches": marches, "regions": regions}


def sauver_referentiel(referentiel: dict, data_dir: Path | None = None) -> dict:
    """Écrit les CSV agroflux_produits.csv / agroflux_marches.csv dans data/."""
    dossier = data_dir or DATA_DIR
    dossier.mkdir(parents=True, exist_ok=True)

    chemin_produits = dossier / FICHIER_PRODUITS
    with chemin_produits.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id_produit", "nom"])
        writer.writeheader()
        writer.writerows(referentiel["produits"])

    chemin_marches = dossier / FICHIER_MARCHES
    with chemin_marches.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id_marche", "nom", "nom_region"])
        writer.writeheader()
        writer.writerows(referentiel["marches"])

    logger.info(
        "référentiel AgroFlux sauvé : %d produits, %d marchés → %s",
        len(referentiel["produits"]),
        len(referentiel["marches"]),
        dossier,
    )
    return {
        "produits": len(referentiel["produits"]),
        "marches": len(referentiel["marches"]),
        "regions": len(referentiel.get("regions", [])),
        "fichiers": [str(chemin_produits), str(chemin_marches)],
    }


# ---------------------------------------------------------------------------
# 2. API officielle (clé gratuite sur /api/access)
# ---------------------------------------------------------------------------


def _en_tetes_api() -> dict:
    if not settings.agroflux_api_key:
        raise AgrofluxError(
            "AGROFLUX_API_KEY absente — demandez une clé sur "
            f"{settings.agroflux_base_url}/api/access"
        )
    return {
        "Authorization": f"Bearer {settings.agroflux_api_key}",
        "Accept": "application/json",
    }


def _get_json(url: str, params: dict | None = None, client: httpx.Client | None = None):
    """GET JSON avec clé Bearer — seul point d'entrée réseau de l'API."""
    cli = client or get_http_client()
    reponse = observed_http_request(
        cli,
        "GET",
        url,
        call=ExternalCall(
            stage="AGROFLUX_PRIX",
            service="agroflux",
            host=url,
            data_type="json",
        ),
        params=params,
        headers=_en_tetes_api(),
        timeout=30.0,
    )
    if reponse.status_code == 401:
        raise AgrofluxError("Clé AgroFlux refusée (401). Vérifiez AGROFLUX_API_KEY.")
    reponse.raise_for_status()
    return reponse.json()


def _pages_items(
    payload, chemins: tuple[str, ...] = ("data", "items", "results", "prices")
):
    """Tolère les enveloppes JSON : {"data": [...]}, {"data": {"data": [...]}}…"""
    courant = payload
    for _ in range(3):
        if isinstance(courant, list):
            return courant
        if isinstance(courant, dict):
            suivant = None
            for cle in chemins:
                if cle in courant and isinstance(courant[cle], (list, dict)):
                    suivant = courant[cle]
                    break
            if suivant is None:
                return (
                    list(courant.values())
                    if all(isinstance(v, dict) for v in courant.values())
                    else []
                )
            courant = suivant
        else:
            return []
    return courant if isinstance(courant, list) else []


def _champ(item: dict, *noms: str):
    """Premier nom de champ présent (les API changent de conventions)."""
    for nom in noms:
        if nom in item and item[nom] is not None:
            return item[nom]
    return None


def _nom_de(valeur) -> str | None:
    """Accepte soit un nom, soit un objet {"nom": "..."}."""
    if isinstance(valeur, str):
        return valeur.strip() or None
    if isinstance(valeur, dict):
        for cle in ("nom", "name", "label"):
            if valeur.get(cle):
                return str(valeur[cle]).strip()
    return None


def normaliser_releve_agroflux(item: dict) -> dict | None:
    """Un item API → relevé canonique, ou None si incomplet.

    Sortie : {"produit", "marche", "prix_fcfa", "unite", "date_releve"}
    N'INVENTE rien : sans prix ou sans produit/marché → None.
    """
    if not isinstance(item, dict):
        return None

    produit = _nom_de(_champ(item, "produit", "product", "produit_nom", "nom_produit"))
    marche = _nom_de(_champ(item, "marche", "market", "marche_nom", "nom_marche"))
    prix = _champ(item, "prix_fcfa", "prix", "price", "valeur", "montant")
    if not produit or not marche or prix is None:
        return None
    try:
        prix_fcfa = float(prix)
    except (TypeError, ValueError):
        return None

    unite = _champ(item, "unite", "unit", "unite_mesure") or "kg"
    brut_date = _champ(
        item, "date_releve", "date", "observed_at", "date_observation", "created_at"
    )
    try:
        date_releve = date.fromisoformat(str(brut_date)[:10])
    except (TypeError, ValueError):
        date_releve = date.today()

    return {
        "produit": produit,
        "marche": marche,
        "prix_fcfa": prix_fcfa,
        "unite": str(unite),
        "date_releve": date_releve,
    }


def recuperer_derniers_prix(client: httpx.Client | None = None) -> list[dict]:
    """GET /api/v1/prices/latest (paginé) → items bruts normalisés."""
    base = settings.agroflux_base_url.rstrip("/")
    releves: list[dict] = []
    for page in range(1, _MAX_PAGES_PRIX + 1):
        payload = _get_json(
            f"{base}/api/v1/prices/latest",
            params={"page": page, "per_page": _PAR_PAGE},
            client=client,
        )
        items = _pages_items(payload)
        if not items:
            break
        for item in items:
            releve = normaliser_releve_agroflux(item)
            if releve is not None:
                releves.append(releve)
        if len(items) < _PAR_PAGE:
            break
    return releves


# ---------------------------------------------------------------------------
# 3. Import en base (sans modifier les services de calcul)
# ---------------------------------------------------------------------------


def _indexer_par_nom(objets) -> dict[str, object]:
    """Index insensible accents/casse : nom normalisé → objet."""
    index: dict[str, object] = {}
    for objet in objets:
        index[normaliser(objet.nom)] = objet
    return index


def importer_releves(session: Session, releves: list[dict]) -> dict:
    """Insère les relevés dont le produit ET le marché existent déjà en base.

    Une valeur inconnue est ignorée (jamais de création fantôme).
    Idempotence simple : même (produit, marché, date, prix) → pas de doublon.
    """
    produits = _indexer_par_nom(session.scalars(select(Produit)).all())
    marches = _indexer_par_nom(session.scalars(select(Marche)).all())

    existants = {
        (r.produit_id, r.marche_id, r.date_releve, r.prix_fcfa)
        for r in session.scalars(select(RelevePrix)).all()
    }

    ajoutes = 0
    ignores = 0
    for releve in releves:
        produit = produits.get(normaliser(str(releve.get("produit") or "")))
        marche = marches.get(normaliser(str(releve.get("marche") or "")))
        if produit is None or marche is None:
            ignores += 1
            continue
        prix = releve.get("prix_fcfa")
        date_releve = releve.get("date_releve")
        if prix is None or date_releve is None:
            # Relevé incomplet : jamais de valeur par défaut
            ignores += 1
            continue
        cle = (produit.id, marche.id, date_releve, prix)
        if cle in existants:
            continue
        session.add(
            RelevePrix(
                produit_id=produit.id,
                marche_id=marche.id,
                prix_fcfa=float(prix),
                unite=str(releve.get("unite") or "kg"),
                date_releve=date_releve,
                source=SOURCE_AGROFLUX,
                statut="reel",
            )
        )
        existants.add(cle)
        ajoutes += 1

    session.commit()
    logger.info(
        "AgroFlux import : %d ajoutés, %d ignorés (hors référentiel local)",
        ajoutes,
        ignores,
    )
    return {"ajoutes": ajoutes, "ignores": ignores}


# Centroïdes approximatifs des 3 régions du Bénin (pour rattacher les
# marchés AgroFlux qui n'ont pas de GPS dans /donnees — à remplacer par
# /api/v1/map/markets dès qu'on a une clé API).
_REGIONS: dict[str, tuple[float, float]] = {
    "centre": (7.00, 1.95),
    "nord": (10.10, 2.10),
    "sud": (6.40, 2.45),
}


def importer_referentiel_csv(session: Session, data_dir: Path | None = None) -> dict:
    """Insère les CSV agroflux_*.csv dans les tables produits / marches.

    - Produits : ajout si le nom n'existe pas encore (synonymes vides).
    - Marchés : le scraping /donnees ne fournit ni commune ni GPS →
      on crée (si besoin) une commune « Région » avec un centroïde
      approximatif, et on y rattache les marchés. Les coordonnées
      précises viendront de l'API (map/markets) avec une clé.
    """
    dossier = data_dir or DATA_DIR
    stats = {
        "produits_ajoutes": 0,
        "produits_existants": 0,
        "marches_ajoutes": 0,
        "marches_existants": 0,
        "regions creees": 0,
    }

    # --- Produits ---
    chemin_p = dossier / FICHIER_PRODUITS
    if chemin_p.exists():
        existants = {normaliser(p.nom) for p in session.scalars(select(Produit)).all()}
        with chemin_p.open(encoding="utf-8", newline="") as f:
            for ligne in csv.DictReader(f):
                nom = (ligne.get("nom") or "").strip()
                if not nom:
                    continue
                if normaliser(nom) in existants:
                    stats["produits_existants"] += 1
                    continue
                session.add(Produit(nom=nom))
                existants.add(normaliser(nom))
                stats["produits_ajoutes"] += 1
        session.flush()

    # --- Marchés : région → commune pivot ---
    chemin_m = dossier / FICHIER_MARCHES
    if chemin_m.exists():
        communes = {
            normaliser(c.nom): c for c in session.scalars(select(Commune)).all()
        }
        existants_m = {normaliser(m.nom) for m in session.scalars(select(Marche)).all()}
        session.flush()

        def _commune_region(nom_region: str) -> Commune | None:
            cle = normaliser(nom_region)
            if cle in communes:
                return communes[cle]
            coords = _REGIONS.get(cle)
            if coords is None:
                return None
            c = Commune(nom=nom_region, latitude=coords[0], longitude=coords[1])
            session.add(c)
            session.flush()
            communes[cle] = c
            stats["regions creees"] += 1
            return c

        with chemin_m.open(encoding="utf-8", newline="") as f:
            for ligne in csv.DictReader(f):
                nom = (ligne.get("nom") or "").strip()
                region = (ligne.get("nom_region") or "").strip()
                if not nom:
                    continue
                if normaliser(nom) in existants_m:
                    stats["marches_existants"] += 1
                    continue
                commune = _commune_region(region)
                if commune is None:
                    continue
                session.add(
                    Marche(
                        nom=nom,
                        commune_id=commune.id,
                        latitude=commune.latitude,
                        longitude=commune.longitude,
                    )
                )
                existants_m.add(normaliser(nom))
                stats["marches_ajoutes"] += 1

    session.commit()
    logger.info("référentiel CSV → base : %s", stats)
    return stats


def sync_agroflux(session: Session) -> dict:
    """Point d'entrée complet (appelé par app.db.seed.sync_agroflux).

    1. Scraping toujours possible du référentiel → CSV ;
    2. Import CSV → tables produits / marches (sans inventer de GPS) ;
    3. Si AGROFLUX_API_KEY : import des derniers prix en base.
    Retourne un compteur — ne lève jamais si l'API est indisponible
    quand la clé manque (repli documenté).
    """
    stats: dict = {
        "referentiel": None,
        "base": None,
        "prix": {"ajoutes": 0, "ignores": 0},
    }

    # 1. Référentiel (sans clé)
    try:
        referentiel = scraper_referentiel()
        stats["referentiel"] = sauver_referentiel(referentiel)
    except Exception as exc:  # noqa: BLE001 — le scraping ne doit pas bloquer les prix
        logger.warning("scraping référentiel échoué : %s", exc)
        stats["referentiel"] = {"erreur": str(exc)}

    # 2. CSV → base (produits + marchés rattachables)
    try:
        stats["base"] = importer_referentiel_csv(session)
    except Exception:  # noqa: BLE001
        logger.exception("import référentiel CSV → base")
        stats["base"] = {"erreur": "import CSV échoué"}

    # 3. Prix (avec clé)
    if not settings.agroflux_api_key:
        stats["prix"]["raison"] = (
            "AGROFLUX_API_KEY absente — prix non importés "
            "(demandez la clé sur /api/access)."
        )
        logger.warning(stats["prix"]["raison"])
        return stats

    try:
        releves = recuperer_derniers_prix()
        stats["prix"] = {**stats["prix"], **importer_releves(session, releves)}
    except AgrofluxError as exc:
        stats["prix"]["erreur"] = str(exc)
        logger.error("sync prix AgroFlux : %s", exc)
    except Exception:  # noqa: BLE001
        logger.exception("sync prix AgroFlux inattendu")
        stats["prix"]["erreur"] = "erreur réseau ou format inattendu"

    return stats


# ---------------------------------------------------------------------------
# CLI : python -m app.services.agroflux
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from app.db.session import SessionLocal

    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    with SessionLocal() as _session:
        resultat = sync_agroflux(_session)
    print(json.dumps(resultat, ensure_ascii=False, indent=2))
