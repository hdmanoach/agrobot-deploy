"""Route de consultation des prix.

GET /prix?produit=soja&commune=Bohicon
GET /prix?produit=soja&lat=6.63&lon=2.08

Le calcul du marché le plus proche est déterministe (Haversine), sans IA.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import RelevePrix
from app.db.session import get_session
from app.services import comparatif as comparatif_service
from app.services import geoloc
from app.services import prix as prix_service

router = APIRouter(tags=["prix"])


def _serialiser_releve(releve: RelevePrix) -> dict:
    """RelevePrix → dictionnaire pour la réponse JSON."""
    return {
        "marche": releve.marche.nom,
        "commune": releve.marche.commune.nom,
        "prix_fcfa": releve.prix_fcfa,
        "unite": releve.unite,
        "date_releve": releve.date_releve.isoformat(),
        "source": releve.source,
        "statut": releve.statut,
    }


@router.get("/prix")
def consulter_prix(
    produit: str = Query(
        ..., min_length=1, description="Nom du produit (fr/fon/yoruba)"
    ),
    commune: str | None = Query(None, description="Commune du producteur"),
    lat: float | None = Query(None, description="Latitude du point GPS"),
    lon: float | None = Query(None, description="Longitude du point GPS"),
    session: Session = Depends(get_session),
) -> dict:
    """Comparatif des prix : relevés datés, sourcés, triés + texte en français."""
    if commune is None and (lat is None or lon is None):
        raise HTTPException(
            status_code=400,
            detail="Indiquez commune= ou bien lat= et lon=.",
        )
    if (lat is None) != (lon is None):
        raise HTTPException(
            status_code=400,
            detail="lat et lon doivent être fournis ensemble.",
        )

    # 1. Relevés en base (liste vide si rien — jamais de prix inventé)
    releves = prix_service.releves_pour_produit(
        session,
        produit,
        commune=commune,
        lat=lat,
        lon=lon,
        rayon_km=settings.rayon_recherche_km,
    )

    # 2. Marché le plus proche (Haversine, sans IA)
    marche_proche = None
    distance_km = None
    point_lat, point_lon = lat, lon
    if point_lat is None and commune is not None:
        # Sans GPS, on se base sur les coordonnées de la commune
        coords = prix_service.coordonnees_commune(session, commune)
        if coords is not None:
            point_lat, point_lon = coords

    if point_lat is not None and releves:
        un_par_marche = {r.marche_id: r.marche for r in releves}
        marche_proche = geoloc.marche_le_plus_proche(
            point_lat, point_lon, list(un_par_marche.values())
        )
        if marche_proche is not None:
            distance_km = geoloc.haversine_km(
                point_lat, point_lon, marche_proche.latitude, marche_proche.longitude
            )

    # 3. Texte du comparatif (français)
    texte = comparatif_service.texte_comparatif(
        produit,
        releves,
        marche_proche_nom=marche_proche.nom if marche_proche else None,
        distance_km=distance_km,
        delai_jours=settings.delai_prix_ancien_jours,
    )

    return {
        "produit": produit,
        "recherche": {"commune": commune, "lat": lat, "lon": lon},
        "nombre_releves": len(releves),
        "releves": [_serialiser_releve(r) for r in releves],
        "marche_le_plus_proche": (
            {
                "nom": marche_proche.nom,
                "commune": marche_proche.commune.nom,
                "distance_km": (
                    round(distance_km, 1) if distance_km is not None else None
                ),
            }
            if marche_proche is not None
            else None
        ),
        "texte": texte,
    }
