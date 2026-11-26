"""Tests unitaires de la recherche de prix en base.

Base en mémoire : chaque test repart d'un état propre, sans toucher
au fichier data/poc.db.
"""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.services.prix import (
    coordonnees_commune,
    releves_pour_produit,
    trouver_produit,
)


@pytest.fixture
def session():
    """Session SQLite en mémoire, schéma créé, fermée en fin de test."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def donnees(session):
    """Un produit (soja) avec un relevé à Bohicon et un autre à Parakou."""
    bohicon = Commune(nom="Bohicon", latitude=6.63, longitude=2.08)
    parakou = Commune(nom="Parakou", latitude=9.35, longitude=2.63)
    session.add_all([bohicon, parakou])
    session.flush()

    marche_bohicon = Marche(
        nom="Marché de Bohicon",
        commune_id=bohicon.id,
        latitude=6.63,
        longitude=2.08,
    )
    marche_parakou = Marche(
        nom="Marché central de Parakou",
        commune_id=parakou.id,
        latitude=9.35,
        longitude=2.63,
    )
    soja = Produit(
        nom="soja",
        synonymes_fr="soja",
        synonymes_fon="",
        synonymes_yoruba="",
    )
    session.add_all([marche_bohicon, marche_parakou, soja])
    session.flush()

    session.add(
        RelevePrix(
            produit_id=soja.id,
            marche_id=marche_bohicon.id,
            prix_fcfa=400,
            unite="kg",
            date_releve=date(2026, 11, 18),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.add(
        RelevePrix(
            produit_id=soja.id,
            marche_id=marche_parakou.id,
            prix_fcfa=380,
            unite="kg",
            date_releve=date(2026, 9, 10),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.commit()
    return soja


def test_releves_produit_et_commune(session, donnees):
    """Filtre par commune : seul le relevé de Bohicon est retourné."""
    releves = releves_pour_produit(session, "soja", commune="Bohicon")
    assert len(releves) == 1
    assert releves[0].prix_fcfa == 400
    assert releves[0].source == "DONNEES_TEST"


def test_releves_produit_inconnu_liste_vide(session, donnees):
    """Produit absent de la base → liste vide, jamais un prix par défaut."""
    assert releves_pour_produit(session, "cacao") == []


def test_releves_commune_sans_donnees_liste_vide(session, donnees):
    """Produit connu mais commune sans relevé → liste vide."""
    assert releves_pour_produit(session, "soja", commune="Natitingou") == []


def test_releves_autour_point_gps(session, donnees):
    """Rayon de 50 km autour de Bohicon : Parakou (600 km) est exclu."""
    releves = releves_pour_produit(session, "soja", lat=6.63, lon=2.08, rayon_km=50)
    assert len(releves) == 1
    assert releves[0].marche.nom == "Marché de Bohicon"


def test_trouver_produit_par_synonyme(session, donnees):
    """Le nom principal doit être retrouvé, insensible à la casse."""
    assert trouver_produit(session, "SOJA") is not None
    assert trouver_produit(session, "café") is None


def test_coordonnees_commune(session, donnees):
    lat, lon = coordonnees_commune(session, "Bohicon")
    assert lat == pytest.approx(6.63)
    assert coordonnees_commune(session, "Inconnue") is None
