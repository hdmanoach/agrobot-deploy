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
            Commune(nom="Cotonou", latitude=6.35, longitude=2.39),
        ]
    )
    session.commit()


def test_extraction_complete(session, donnees):
    """« prix soja Bohicon » → produit et commune trouvés."""
    demande = extraire_demande("prix soja Bohicon", session)
    assert demande["produit"] == "soja"
    assert demande["commune"] == "Bohicon"
    assert demande["langue"] == "fr"


def test_ancien_synonyme_yoruba_n_est_plus_extrait(session, donnees):
    """Les synonymes yoruba historiques ne sont plus une langue supportée."""
    demande = extraire_demande("iresi", session)
    assert demande["produit"] is None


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


def test_extraction_commune_floue_une_faute(session, donnees):
    """Voix mal transcrite : « Paraku » → « Parakou » (marquée floue)."""
    demande = extraire_demande("prix soja Paraku", session)
    assert demande["produit"] == "soja"
    assert demande["commune"] == "Parakou"
    assert demande["commune_floue"] is True


def test_extraction_commune_exacte_pas_floue(session, donnees):
    """Match exact prioritaire → jamais marqué flou."""
    demande = extraire_demande("prix soja Bohicon", session)
    assert demande["commune"] == "Bohicon"
    assert demande["commune_floue"] is False


def test_extraction_flou_rejette_mot_trop_court(session, donnees):
    """« Boh » (3 lettres) ne doit pas devenir « Bohicon »."""
    demande = extraire_demande("prix soja Boh", session)
    assert demande["commune"] is None
    assert demande["commune_floue"] is False


def test_extraction_flou_rejette_ecart_trop_long(session, donnees):
    """« coton » (5) ne doit pas devenir « Cotonou » (7) : écart de 2."""
    demande = extraire_demande("prix soja coton", session)
    assert demande["commune"] is None
    assert demande["commune_floue"] is False


def test_extraction_alias_phonetique(session, donnees):
    """Voix fon : « bo li co » (transcription de Bohicon) retrouvé par alias."""
    demande = extraire_demande("nabí wɛ soja nɔ xɔ do bo li co", session)
    assert demande["commune"] == "Bohicon"
    assert demande["produit"] == "soja"
    assert demande["commune_floue"] is False


def test_extraction_alias_autre_commune(session, donnees):
    """Alias multi-mots : « para ku » → « Parakou »."""
    demande = extraire_demande("prix soja para ku", session)
    assert demande["commune"] == "Parakou"


def test_extraction_alias_mot_entier(session, donnees):
    """« bo likorama » ne doit pas matcher l'alias « bo liko » (frontière)."""
    demande = extraire_demande("prix soja bo likorama", session)
    assert demande["commune"] is None
