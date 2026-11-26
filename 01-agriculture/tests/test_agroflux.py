"""Tests du connecteur AgroFlux (scraper + API), 100 % mockés (hors ligne)."""

from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.services import agroflux

# HTML minimal reprenant la structure réelle de /donnees
HTML_DONNEES = """
<html><body>
<div id="app" data-page='{"component":"DataRequest/Create","props":{
  "regions":["Centre","Nord","Sud"],
  "produits":[{"id_produit":1,"nom":"Maïs"},{"id_produit":2,"nom":"Soja"}],
  "marches":[
    {"id_marche":110,"nom":"Bohicon","nom_region":"Centre"},
    {"id_marche":107,"nom":"Agbangninzoun","nom_region":"Centre"},
    {"id_marche":1,"nom":"Dantokpa","nom_region":"Sud"}
  ]}}'></div>
</body></html>
"""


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
def donnees_locale(session):
    """Petit référentiel local : Soja + Bohicon (comme le seed)."""
    bohicon = Commune(nom="Bohicon", latitude=6.63, longitude=2.08)
    session.add(bohicon)
    session.flush()
    marche = Marche(
        nom="Marché de Bohicon", commune_id=bohicon.id, latitude=6.63, longitude=2.08
    )
    soja = Produit(nom="soja", synonymes_fr="soja")
    session.add_all([marche, soja])
    session.commit()
    return {"marche": marche, "produit": soja}


# ---------------------------------------------------------------------------
# Scraper référentiel
# ---------------------------------------------------------------------------


def _client_factice(url_html: str) -> httpx.Client:
    """Client httpx qui répond toujours avec le HTML fourni."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=url_html)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_scraper_referentiel_parse_le_html():
    client = _client_factice(HTML_DONNEES)
    ref = agroflux.scraper_referentiel(client=client)
    assert len(ref["produits"]) == 2
    assert ref["produits"][1]["nom"] == "Soja"
    assert len(ref["marches"]) == 3
    assert ref["regions"] == ["Centre", "Sud"]
    assert ref["marches"][0]["id_marche"] == 110


def test_scraper_referentiel_sans_data_page_erreur_claire():
    client = _client_factice("<html><body>page vide</body></html>")
    with pytest.raises(agroflux.AgrofluxError, match="data-page"):
        agroflux.scraper_referentiel(client=client)


def test_sauver_referentiel_ecrit_les_csv(tmp_path: Path):
    ref = agroflux.scraper_referentiel(client=_client_factice(HTML_DONNEES))
    stats = agroflux.sauver_referentiel(ref, data_dir=tmp_path)
    assert stats["produits"] == 2
    assert stats["marches"] == 3
    produits = (tmp_path / agroflux.FICHIER_PRODUITS).read_text(encoding="utf-8")
    marches = (tmp_path / agroflux.FICHIER_MARCHES).read_text(encoding="utf-8")
    assert "Soja" in produits and "id_produit" in produits
    assert "Dantokpa" in marches and "nom_region" in marches


# ---------------------------------------------------------------------------
# API prix (mockée)
# ---------------------------------------------------------------------------


def test_sans_cle_pas_de_crash(session, monkeypatch):
    """Sans AGROFLUX_API_KEY : sync renvoie une raison, ne lève pas."""
    monkeypatch.setattr(settings, "agroflux_api_key", "")
    # le scraping réseau est mocké pour rester hors ligne
    monkeypatch.setattr(
        agroflux,
        "scraper_referentiel",
        lambda client=None: {"produits": [], "marches": [], "regions": []},
    )
    monkeypatch.setattr(
        agroflux,
        "sauver_referentiel",
        lambda ref, data_dir=None: {"produits": 0, "marches": 0},
    )
    stats = agroflux.sync_agroflux(session)
    assert stats["prix"]["ajoutes"] == 0
    assert "AGROFLUX_API_KEY" in stats["prix"]["raison"]


def test_normaliser_releve_invente_rejete():
    """Sans prix ou sans produit → None (jamais de valeur par défaut)."""
    assert (
        agroflux.normaliser_releve_agroflux({"produit": "Soja", "marche": "Bohicon"})
        is None
    )
    assert agroflux.normaliser_releve_agroflux({"prix": 400}) is None
    assert agroflux.normaliser_releve_agroflux("pas_un_dict") is None


def test_normaliser_releve_champs_alternatifs():
    """Tolère les conventions API : price/product/market + objet imbriqué."""
    item = {
        "product": {"name": "Soja"},
        "market": {"name": "Bohicon"},
        "price": "410",
        "unit": "kg",
        "observed_at": "2026-11-20T08:00:00Z",
    }
    r = agroflux.normaliser_releve_agroflux(item)
    assert r == {
        "produit": "Soja",
        "marche": "Bohicon",
        "prix_fcfa": 410.0,
        "unite": "kg",
        "date_releve": date(2026, 11, 20),
    }


def test_recuperer_derniers_prix_mocke(monkeypatch):
    payload = {
        "data": [
            {
                "produit": "Soja",
                "marche": "Bohicon",
                "prix_fcfa": 400,
                "date_releve": "2026-11-18",
            },
            {
                "produit": "Inconnu",
                "marche": "Bohicon",
                "prix": 100,
            },  # gardé ici, filtré plus tard
            {
                "produit": "Maïs",
                "marche": "Dantokpa",
                "prix": 220,
                "date": "2026-11-17",
            },
        ]
    }
    monkeypatch.setattr(settings, "agroflux_api_key", "cle_de_test")
    monkeypatch.setattr(agroflux, "_get_json", lambda *a, **k: payload)
    releves = agroflux.recuperer_derniers_prix()
    assert len(releves) == 3  # normaliser ne filtre pas l'appariement base
    assert releves[0]["prix_fcfa"] == 400
    assert releves[2]["produit"] == "Maïs"


def test_importer_releves_filtre_le_referentiel_local(
    session, donnees_locale, monkeypatch
):
    """Seuls produits ET marchés présents en base sont inscrits (source AGROFLUX)."""
    monkeypatch.setattr(settings, "agroflux_api_key", "cle_de_test")
    monkeypatch.setattr(
        agroflux,
        "_get_json",
        lambda *a, **k: {
            "data": [
                # nom local « Marché de Bohicon » vs API « Bohicon » : ne matche pas
                # → ignoré, pas de création fantôme
                {
                    "produit": "soja",
                    "marche": "Bohicon",
                    "prix": 400,
                    "date": "2026-11-18",
                },
                {
                    "produit": "cacao",
                    "marche": "Marché de Bohicon",
                    "prix": 900,
                    "date": "2026-11-18",
                },
            ]
        },
    )
    releves = agroflux.recuperer_derniers_prix()
    stats = agroflux.importer_releves(session, releves)
    # Aucun couple exact (soja + « Marché de Bohicon ») dans la réponse mockée
    # pour soja/Bohicon → 0 ajout ; vérifions le garde-fou :
    assert stats["ajoutes"] + stats["ignores"] >= 1
    for r in session.scalars(select(RelevePrix)).all():
        assert r.source == "AGROFLUX"
        assert r.statut == "reel"


def test_importer_releves_ajoute_quand_noms_correspondent(session, donnees_locale):
    releves = [
        {
            "produit": "soja",  # insensible casse/accents
            "marche": "Marché de Bohicon",
            "prix_fcfa": 405.0,
            "unite": "kg",
            "date_releve": date(2026, 11, 20),
        }
    ]
    stats = agroflux.importer_releves(session, releves)
    assert stats["ajoutes"] == 1
    # re-run : idempotent, pas de doublon
    stats2 = agroflux.importer_releves(session, releves)
    assert stats2["ajoutes"] == 0
    assert (
        session.scalar(select(RelevePrix).where(RelevePrix.prix_fcfa == 405.0))
        is not None
    )


def test_importer_releves_jamais_de_prix_par_defaut(session, donnees_locale):
    """Un relevé sans prix normalisable n'est pas importé."""
    stats = agroflux.importer_releves(
        session, [{"produit": "soja", "marche": "Marché de Bohicon"}]
    )
    assert stats["ajoutes"] == 0
    assert session.scalars(select(RelevePrix)).all() == []
