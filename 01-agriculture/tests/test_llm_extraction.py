"""Tests de l'extraction LLM (Gemini mocké — aucun appel réseau)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db.models import Base, Commune, Produit
from app.services import extraction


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
def donnees(session):
    session.add_all(
        [
            Produit(nom="soja", synonymes_fr="soja"),
            Produit(nom="mais", synonymes_fr="mais,maïs"),
            Commune(nom="Bohicon", latitude=6.63, longitude=2.08),
            Commune(nom="Parakou", latitude=9.35, longitude=2.63),
        ]
    )
    session.commit()


def test_mode_mots_cles_sans_llm(session, donnees, monkeypatch):
    """EXTRACTION_MODE=mots-cles → jamais d'appel LLM."""
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
    monkeypatch.setattr(settings, "gemini_api_key", "cle")

    def _interdit(*args, **kwargs):
        raise AssertionError("le LLM ne doit pas être appelé")

    monkeypatch.setattr("app.services.llm.extraire_avec_llm", _interdit)
    demande = extraction.extraire_demande("prix soja Bohicon", session)
    assert demande["produit"] == "soja"
    assert demande["commune"] == "Bohicon"


def test_auto_llm_comble_la_commune(session, donnees, monkeypatch):
    """Mots-clés trouvent le produit, le LLM complète la commune."""

    def _llm(texte, sess):
        return {"produit": None, "commune": "Parakou", "langue": "fon"}

    monkeypatch.setattr(settings, "extraction_mode", "auto")
    monkeypatch.setattr(settings, "gemini_api_key", "cle")
    monkeypatch.setattr("app.services.llm.extraire_avec_llm", _llm)

    # « marché » ne nomme aucune commune → gap pour le LLM
    demande = extraction.extraire_demande("je vends du soja", session)
    assert demande["produit"] == "soja"
    assert demande["commune"] == "Parakou"
    assert demande["langue"] == "fon"


def test_llm_ne_peut_pas_inventer(session, donnees, monkeypatch):
    """Une valeur hors base renvoyée par le LLM est rejetée (anti-hallucination)."""

    def _hallucine(texte, sess):
        return {"produit": "cacao_invente", "commune": "Waga_Inventee", "langue": "fr"}

    monkeypatch.setattr(settings, "extraction_mode", "llm")
    monkeypatch.setattr(settings, "gemini_api_key", "cle")
    monkeypatch.setattr("app.services.llm.extraire_avec_llm", _hallucine)

    # En mode llm, la validation des valeurs se fait dans extraire_avec_llm ;
    # on simule ici le résultat validé par le module llm lui-même.
    from app.services.llm import _valider

    assert _valider("cacao_invente", session, Produit) is None
    assert _valider("soja", session, Produit) == "soja"
    assert _valider("Waga_Inventee", session, Commune) is None


def test_auto_sans_cle_llm_repli_mots_cles(session, donnees, monkeypatch):
    """Pas de clé Gemini → le LLM retourne None, les mots-clés suffisent."""
    monkeypatch.setattr(settings, "extraction_mode", "auto")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    demande = extraction.extraire_demande("prix du mais a Bohicon", session)
    assert demande["produit"] == "mais"
    assert demande["commune"] == "Bohicon"
