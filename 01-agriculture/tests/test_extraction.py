"""Tests de l'extraction produit / commune / langue."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Commune, Produit
from app.services.extraction import extraire_demande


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
            Produit(nom="soja", synonymes_fr="soja", synonymes_yoruba="soja"),
            Produit(nom="mais", synonymes_fr="mais,maïs", synonymes_fon="agla"),
            Produit(nom="riz", synonymes_fr="riz", synonymes_yoruba="iresi"),
            Commune(nom="Bohicon", latitude=6.63, longitude=2.08),
            Commune(nom="Parakou", latitude=9.35, longitude=2.63),
        ]
    )
    session.commit()


def test_extraction_complete(session, donnees):
    """« prix soja Bohicon » → produit et commune trouvés."""
    demande = extraire_demande("prix soja Bohicon", session)
    assert demande["produit"] == "soja"
    assert demande["commune"] == "Bohicon"
    assert demande["langue"] == "fr"


def test_extraction_sans_accents(session, donnees):
    """« MAIS » et « Bohicon » sans tenir compte de la casse/accents."""
    demande = extraire_demande("Prix du MAIS a BOHICON", session)
    assert demande["produit"] == "mais"
    assert demande["commune"] == "Bohicon"


def test_extraction_synonyme_accents(session, donnees):
    """« maïs » (avec tréma) doit retrouver le produit « mais »."""
    demande = extraire_demande("combien le maïs ?", session)
    assert demande["produit"] == "mais"


def test_extraction_produit_absent(session, donnees):
    """Produit absent de la base → produit=None (pas d'invention)."""
    demande = extraire_demande("prix du cacao Bohicon", session)
    assert demande["produit"] is None
    assert demande["commune"] == "Bohicon"


def test_extraction_commune_absente(session, donnees):
    """Commune absente → commune=None, produit trouvé."""
    demande = extraire_demande("prix soja à Natitingou", session)
    assert demande["produit"] == "soja"
    assert demande["commune"] is None


def test_extraction_ne_matche_pas_au_milieu_dun_mot(session, donnees):
    """« mais » ne doit pas matcher dans « jamais »."""
    demande = extraire_demande("je n'ai jamais vu ça", session)
    assert demande["produit"] is None
