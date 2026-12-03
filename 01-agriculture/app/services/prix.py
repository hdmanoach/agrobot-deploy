"""Recherche des relevés de prix en base.

Principe : on ne retourne QUE ce qui est en base. Si rien ne correspond,
on renvoie une liste vide — jamais un prix par défaut, jamais une invention.
"""

from unicodedata import combining, normalize

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.db.models import Commune, Marche, Produit, RelevePrix
from app.observability.trace import etape
from app.services.geoloc import haversine_km


def normaliser(texte: str) -> str:
    """Minuscules + suppression des accents (« maïs » ≡ « mais »)."""
    brut = normalize("NFKD", texte.strip().lower())
    return "".join(c for c in brut if not combining(c))


def trouver_produit(session: Session, texte: str) -> Produit | None:
    """Cherche un produit par son nom ou un synonyme (fr/fon/yoruba)."""
    cible = normaliser(texte)
    if not cible:
        return None
    for produit in session.scalars(select(Produit)).all():
        noms = {normaliser(n) for n in produit.tous_les_noms()}
        if cible in noms:
            return produit
    return None


def coordonnees_commune(session: Session, nom: str) -> tuple[float, float] | None:
    """Latitude/longitude d'une commune, ou None si elle n'existe pas."""
    cible = normaliser(nom)
    for commune in session.scalars(select(Commune)).all():
        if normaliser(commune.nom) == cible:
            return commune.latitude, commune.longitude
    return None


@etape("PRIX_BASE", service="base", data_arg="produit_texte", data_type="texte")
def releves_pour_produit(
    session: Session,
    produit_texte: str,
    commune: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    rayon_km: float = 50.0,
    limite: int = 20,
) -> list[RelevePrix]:
    """Relevés les plus récents pour un produit.

    Filtres optionnels :
    - commune : uniquement les marchés de cette commune ;
    - lat/lon : uniquement les marchés dans un rayon de `rayon_km`.

    Retourne toujours une liste (vide si rien) — triée du plus récent
    au plus ancien.
    """
    produit = trouver_produit(session, produit_texte)
    if produit is None:
        return []

    stmt = (
        select(RelevePrix)
        .options(joinedload(RelevePrix.marche).joinedload(Marche.commune))
        .where(RelevePrix.produit_id == produit.id)
        .order_by(RelevePrix.date_releve.desc())
    )
    releves = list(session.scalars(stmt).unique().all())

    if commune is not None:
        cible = normaliser(commune)
        releves = [r for r in releves if normaliser(r.marche.commune.nom) == cible]

    if lat is not None and lon is not None:
        releves = [
            r
            for r in releves
            if haversine_km(lat, lon, r.marche.latitude, r.marche.longitude) <= rayon_km
        ]

    return releves[:limite]
