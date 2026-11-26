"""Tests unitaires de la géolocalisation."""

from types import SimpleNamespace

from app.services.geoloc import haversine_km, marche_le_plus_proche


def _marche(nom: str, lat: float, lon: float) -> SimpleNamespace:
    """Objet léger qui imite les attributs d'un Marche."""
    return SimpleNamespace(nom=nom, latitude=lat, longitude=lon)


def test_haversine_cotonou_bohicon():
    """Cotonou ↔ Bohicon : ordre de grandeur ~50 km."""
    distance = haversine_km(6.35, 2.43, 6.63, 2.08)
    assert 40 < distance < 60


def test_haversine_meme_point():
    """Deux fois les mêmes coordonnées : distance nulle."""
    assert haversine_km(6.35, 2.43, 6.35, 2.43) == 0.0


def test_marche_le_plus_proche_cas_normal():
    proche = _marche("Bohicon", 6.63, 2.08)
    loin = _marche("Natitingou", 10.32, 1.13)
    resultat = marche_le_plus_proche(6.64, 2.09, [loin, proche])
    assert resultat is not None
    assert resultat.nom == "Bohicon"


def test_marche_le_plus_proche_egalite():
    """À distance égale, c'est le premier de la liste qui gagne."""
    premier = _marche("premier", 0.0, 1.0)
    second = _marche("second", 0.0, -1.0)
    resultat = marche_le_plus_proche(0.0, 0.0, [premier, second])
    assert resultat.nom == "premier"


def test_marche_le_plus_proche_liste_vide():
    """Liste vide → None, jamais une erreur ni un choix par défaut."""
    assert marche_le_plus_proche(6.35, 2.43, []) is None
