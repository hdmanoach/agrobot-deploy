"""Géolocalisation déterministe (sans IA).

Deux fonctions seulement :
- haversine_km : la distance entre deux points GPS ;
- marche_le_plus_proche : le marché le plus proche d'un point.
"""

from math import asin, cos, radians, sin, sqrt

# Rayon moyen de la Terre en kilomètres
RAYON_TERRE_KM = 6371.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance en kilomètres entre deux points GPS (formule haversine)."""
    phi1, phi2 = radians(lat1), radians(lat2)
    d_phi = radians(lat2 - lat1)
    d_lambda = radians(lon2 - lon1)
    a = sin(d_phi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(d_lambda / 2) ** 2
    return 2 * RAYON_TERRE_KM * asin(sqrt(a))


def marche_le_plus_proche(lat: float, lon: float, marches: list):
    """Retourne le marché le plus proche du point (lat, lon).

    - Liste vide → None (aucune distance, aucun choix).
    - Égalité de distance → le premier marché rencontré gagne.
    Chaque marché doit exposer .latitude et .longitude.
    """
    if not marches:
        return None

    meilleur = None
    meilleure_distance = None
    for marche in marches:
        distance = haversine_km(lat, lon, marche.latitude, marche.longitude)
        if meilleure_distance is None or distance < meilleure_distance:
            meilleur = marche
            meilleure_distance = distance
    return meilleur
