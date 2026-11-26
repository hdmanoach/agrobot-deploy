"""Tests de l'orchestrateur avec un faux canal (aucun envoi réel)."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.channels.base import CanalTexte
from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.services.orchestrateur import _oublier_positions, traiter_message


class FauxCanal(CanalTexte):
    """Canal de test : mémorise les messages au lieu d'envoyer."""

    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        self.messages.append((destinataire, texte))

    @property
    def dernier(self) -> str:
        assert self.messages, "aucun message envoyé"
        return self.messages[-1][1]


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


@pytest.fixture(autouse=True)
def positions_propres():
    """Chaque test démarre sans position GPS mémorisée."""
    _oublier_positions()
    yield
    _oublier_positions()


def _traiter(canal, session, **kwargs):
    défauts = {
        "destinataire": "whatsapp:+22990000001",
        "texte": None,
        "latitude": None,
        "longitude": None,
        "est_audio": False,
        "canal": canal,
        "session": session,
    }
    défauts.update(kwargs)
    traiter_message(**défauts)


def test_comparatif_texte(session, donnees):
    """Message « prix soja Bohicon » → réponse avec prix daté et sourcé."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja Bohicon")
    assert "400 FCFA" in canal.dernier
    assert "DONNEES_TEST" in canal.dernier
    assert "18/11/2026" in canal.dernier


def test_precision_si_produit_absent(session, donnees):
    """Produit inconnu → question de précision, aucun prix."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix du cacao Bohicon")
    assert "Quel produit" in canal.dernier
    assert "FCFA" not in canal.dernier


def test_precision_si_commune_absente(session, donnees):
    """Produit ok mais pas de lieu ni GPS → question de précision."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier


def test_memoire_multi_tours_produit_puis_commune(session, donnees):
    """« prix soja » → question commune → « Bohicon » → pas de re-question produit."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    # Tour suivant : seule la commune → on complete le produit mémorisé
    _traiter(canal, session, texte="Bohicon")
    assert "Quel produit" not in canal.dernier
    assert "400 FCFA" in canal.dernier


def test_precision_produit_inconnu_pas_de_fuite_memoire(session, donnees):
    """Produit inconnu + commune → on ne complete pas avec un ancien produit."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja Bohicon")
    assert "400 FCFA" in canal.dernier
    _traiter(canal, session, texte="prix du cacao Bohicon")
    assert "Quel produit" in canal.dernier
    assert "FCFA" not in canal.dernier


def test_aucune_donnee_message_honnete(session, donnees):
    """Produit + commune sans relevé → aucun prix affiché."""
    canal = FauxCanal()
    _traiter(canal, session, texte="riz Natitingou")
    # riz n'a pas de relevé dans ce jeu de données minimal
    assert "Aucun prix" in canal.dernier or "Quel produit" in canal.dernier


def test_audio_reponse_bientot(session, donnees):
    """Note vocale → message « bientôt », pas de prix."""
    canal = FauxCanal()
    _traiter(canal, session, texte=None, est_audio=True)
    assert "vocales" in canal.dernier
    assert "FCFA" not in canal.dernier


def test_gps_memoorise_pour_la_suite(session, donnees):
    """Un GPS partagé puis « prix soja » sans commune → réponse possible."""
    canal = FauxCanal()
    # 1. Partage de position
    _traiter(canal, session, texte=None, latitude=6.63, longitude=2.08)
    assert "produit" in canal.dernier.lower()  # precision_produit
    # 2. Demande suivante sans GPS : la position est retournée
    _traiter(canal, session, texte="prix soja")
    assert "400 FCFA" in canal.dernier


def test_erreur_canal_ne_propage_pas(session, donnees):
    """Un plantage interne ne doit pas faire échouer le webhook."""
    canal = FauxCanal()

    def casse(destinataire, texte):
        raise RuntimeError("boom")

    canal.envoyer_texte = casse  # type: ignore[method-assign]
    # ne doit pas lever d'exception
    _traiter(canal, session, texte="prix soja Bohicon")
