"""Tests de bout en bout sur les routes FastAPI (base en mémoire)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.db.session import get_session
from app.main import app


@pytest.fixture
def session():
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
def client(session):
    """Client de test branché sur la session en mémoire."""

    def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def donnees(session):
    bohicon = Commune(nom="Bohicon", latitude=6.63, longitude=2.08)
    session.add(bohicon)
    session.flush()
    marche = Marche(
        nom="Marché de Bohicon",
        commune_id=bohicon.id,
        latitude=6.63,
        longitude=2.08,
    )
    soja = Produit(nom="soja", synonymes_fr="soja")
    session.add_all([marche, soja])
    session.flush()
    session.add(
        RelevePrix(
            produit_id=soja.id,
            marche_id=marche.id,
            prix_fcfa=400,
            unite="kg",
            date_releve=date(2026, 11, 18),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.commit()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"statut": "ok"}


def test_prix_aucune_donnee(client):
    """Base vide → 200 avec message honnête et zéro relevé."""
    r = client.get("/prix", params={"produit": "soja", "commune": "Bohicon"})
    assert r.status_code == 200
    corps = r.json()
    assert corps["nombre_releves"] == 0
    assert corps["releves"] == []
    assert "Aucun prix disponible" in corps["texte"]
    assert "FCFA" not in corps["texte"]


def test_prix_avec_donnees(client, donnees):
    """Avec un relevé : prix, date, source et texte complets."""
    r = client.get("/prix", params={"produit": "soja", "commune": "Bohicon"})
    assert r.status_code == 200
    corps = r.json()
    assert corps["nombre_releves"] == 1
    assert corps["releves"][0]["prix_fcfa"] == 400
    assert corps["releves"][0]["source"] == "DONNEES_TEST"
    assert corps["marche_le_plus_proche"]["nom"] == "Marché de Bohicon"
    assert "400 FCFA" in corps["texte"]


def test_prix_point_gps(client, donnees):
    """Recherche par lat/lon autour de Bohicon."""
    r = client.get(
        "/prix",
        params={"produit": "soja", "lat": 6.63, "lon": 2.08},
    )
    assert r.status_code == 200
    assert r.json()["nombre_releves"] == 1


def test_prix_parametres_manquants(client):
    """Ni commune ni GPS → 400 explicite."""
    r = client.get("/prix", params={"produit": "soja"})
    assert r.status_code == 400
    assert "commune" in r.json()["detail"]
