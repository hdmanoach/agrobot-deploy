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
        self.audios: list[tuple[str, bytes, str]] = []

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        self.messages.append((destinataire, texte))

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        self.audios.append((destinataire, audio, mime_type))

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


def test_comparatif_limite_les_releves_a_la_commune_demandee(session, donnees):
    produit = session.query(Produit).filter_by(nom="soja").one()
    cotonou = Commune(nom="Cotonou", latitude=6.37, longitude=2.43)
    session.add(cotonou)
    session.flush()
    marche = Marche(
        nom="Marché de Cotonou",
        commune_id=cotonou.id,
        latitude=6.37,
        longitude=2.43,
    )
    session.add(marche)
    session.flush()
    session.add(
        RelevePrix(
            produit_id=produit.id,
            marche_id=marche.id,
            prix_fcfa=500,
            unite="kg",
            date_releve=date(2026, 11, 18),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.commit()

    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja Bohicon")

    assert "400 FCFA" in canal.dernier
    assert "Marché de Cotonou" not in canal.dernier
    assert "500 FCFA" not in canal.dernier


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


def test_llm_ne_complete_pas_une_commune_absente(session, donnees, monkeypatch):
    """Une commune non citée doit être demandée, même si le LLM en propose une."""
    from app.config import settings

    appels_llm = []

    def extraction_llm(*args, **kwargs):
        appels_llm.append((args, kwargs))
        return {
            "produit": "soja",
            "commune": "Bohicon",
            "langue": "fr",
            "commune_floue": False,
        }

    monkeypatch.setattr(settings, "extraction_mode", "auto")
    monkeypatch.setattr("app.services.llm.extraire_avec_llm", extraction_llm)

    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja")

    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier
    assert appels_llm == []


def test_memoire_multi_tours_produit_puis_commune(session, donnees):
    """« prix soja » → question commune → « Bohicon » → pas de re-question produit."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    # Tour suivant : seule la commune → on complete le produit mémorisé
    _traiter(canal, session, texte="Bohicon")
    assert "Quel produit" not in canal.dernier
    assert "400 FCFA" in canal.dernier

    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier


def test_produits_multiples_demandent_chaque_commune_et_repondent_en_vocal(
    session, donnees, monkeypatch
):
    """Les communes sont collectées par produit; une seule réponse vocale les résume."""
    import app.services.traduction_voix as tv

    cotonou = Commune(nom="Cotonou", latitude=6.37, longitude=2.43)
    parakou = Commune(nom="Parakou", latitude=9.34, longitude=2.63)
    mais = Produit(nom="maïs", synonymes_fr="mais")
    riz = Produit(nom="riz", synonymes_fr="riz")
    session.add_all([cotonou, parakou, mais, riz])
    session.flush()
    marche_cotonou = Marche(
        nom="Marché de Cotonou",
        commune_id=cotonou.id,
        latitude=6.37,
        longitude=2.43,
    )
    mais = session.query(Produit).filter_by(nom="maïs").one()
    session.add(marche_cotonou)
    session.flush()
    session.add(
        RelevePrix(
            produit_id=mais.id,
            marche_id=marche_cotonou.id,
            prix_fcfa=650,
            unite="kg",
            date_releve=date(2026, 11, 19),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.commit()

    textes_vocaux: list[str] = []
    monkeypatch.setattr(
        tv,
        "tts",
        lambda texte, langue: (textes_vocaux.append(texte) or b"AUDIO_REPONSE"),
    )
    canal = FauxCanal()

    _traiter(canal, session, texte="prix du soja, du maïs et du riz")
    assert "soja" in canal.dernier
    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier

    _traiter(canal, session, texte="Bohicon")
    assert "maïs" in canal.dernier
    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier

    _traiter(canal, session, texte="Cotonou")
    assert "riz" in canal.dernier
    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier

    _traiter(canal, session, texte="Parakou")
    assert "Marché de Bohicon : 400 FCFA/kg" in canal.dernier
    assert "Marché de Cotonou : 650 FCFA/kg" in canal.dernier
    assert "Aucun prix disponible pour « riz »" in canal.dernier
    assert len(canal.audios) == 4  # trois précisions, puis la réponse complète
    assert "400 francs CFA" in textes_vocaux[-1]
    assert "650 francs CFA" in textes_vocaux[-1]
    assert "riz" in textes_vocaux[-1]

    _traiter(canal, session, texte="prix du soja")
    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier

    _traiter(canal, session, texte="prix du soja à Bohicon et du maïs à Cotonou")
    assert "Marché de Bohicon : 400 FCFA/kg" in canal.dernier
    assert "Marché de Cotonou : 650 FCFA/kg" in canal.dernier


def test_meme_commune_explicitement_donnee_sert_a_tous_les_produits(
    session, donnees, monkeypatch
):
    import app.services.traduction_voix as tv

    cotonou = Commune(nom="Cotonou", latitude=6.37, longitude=2.43)
    mais = Produit(nom="maïs", synonymes_fr="mais")
    session.add_all([cotonou, mais])
    session.flush()
    marche = Marche(
        nom="Marché de Cotonou",
        commune_id=cotonou.id,
        latitude=6.37,
        longitude=2.43,
    )
    session.add(marche)
    session.flush()
    mais = session.query(Produit).filter_by(nom="maïs").one()
    session.add(
        RelevePrix(
            produit_id=mais.id,
            marche_id=marche.id,
            prix_fcfa=650,
            unite="kg",
            date_releve=date(2026, 11, 19),
            source="DONNEES_TEST",
            statut="test",
        )
    )
    session.commit()
    monkeypatch.setattr(tv, "tts", lambda texte, langue: b"AUDIO_REPONSE")

    canal = FauxCanal()
    _traiter(canal, session, texte="prix du soja et du maïs à Cotonou")

    assert "Marché de Cotonou : 650 FCFA/kg" in canal.dernier
    assert "Aucun prix disponible pour « soja »" in canal.dernier
    assert len(canal.audios) == 1


def test_nouvelle_demande_soja_redemande_la_commune(session, donnees):
    """Une commune traitée ne doit pas être réutilisée dans une nouvelle demande."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja Bohicon")
    assert "400 FCFA" in canal.dernier

    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    assert "FCFA" not in canal.dernier


def test_demande_commune_puis_produit_et_nouvelle_demande(session, donnees):
    """Une commune est gardée pour la précision produit, puis oubliée."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix du marché à Bohicon")
    assert "Quel produit" in canal.dernier

    _traiter(canal, session, texte="soja")
    assert "400 FCFA" in canal.dernier

    _traiter(canal, session, texte="prix du marché à Bohicon")
    assert "Quel produit" in canal.dernier
    assert "FCFA" not in canal.dernier


def test_memoire_multi_tours_commune_floue(session, donnees):
    """« Bohico » (1 faute de transcription) complète le produit mémorisé."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    _traiter(canal, session, texte="Bohico")
    assert "Quel produit" not in canal.dernier
    assert "commune" not in canal.dernier.lower()
    assert "400 FCFA" in canal.dernier


def test_attente_commune_requestionne_la_commune(session, donnees):
    """En attente de commune, une réponse incompréhensible → on redemande
    la commune (pas le produit)."""
    canal = FauxCanal()
    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    _traiter(canal, session, texte="coucou")
    assert "commune" in canal.dernier.lower()
    assert "Quel produit" not in canal.dernier
    assert "FCFA" not in canal.dernier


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


def test_gps_ne_remplace_pas_la_commune_pour_une_demande_de_prix(session, donnees):
    """La GPS aide à la proximité, mais ne choisit pas la région de prix."""
    canal = FauxCanal()
    # 1. Partage de position
    _traiter(canal, session, texte=None, latitude=6.63, longitude=2.08)
    assert "produit" in canal.dernier.lower()  # precision_produit
    # 2. Le produit seul doit toujours demander la commune.
    _traiter(canal, session, texte="prix soja")
    assert "commune" in canal.dernier.lower()
    assert "400 FCFA" not in canal.dernier
    # 3. La réponse de précision complète la demande en attente.
    _traiter(canal, session, texte="Bohicon")
    assert "400 FCFA" in canal.dernier


def test_marches_proches_sans_produit_liste_les_cinq_plus_proches(session, donnees):
    commune = session.query(Commune).filter_by(nom="Bohicon").one()
    session.add_all(
        [
            Marche(
                nom=f"Marché éloigné {index}",
                commune_id=commune.id,
                latitude=6.63 + index * 0.01,
                longitude=2.08,
            )
            for index in range(1, 6)
        ]
    )
    session.commit()

    canal = FauxCanal()
    _traiter(
        canal,
        session,
        texte="Marché le plus proche",
        latitude=6.63,
        longitude=2.08,
    )

    lignes_marches = [
        ligne for ligne in canal.dernier.splitlines() if ligne.startswith("• ")
    ]
    assert len(lignes_marches) == 5
    assert lignes_marches[0].startswith("• Marché de Bohicon")
    assert lignes_marches[-1].startswith("• Marché éloigné 4")
    assert "Marché éloigné 5" not in canal.dernier
    assert "0.0 km" in lignes_marches[0]
    assert "FCFA" not in canal.dernier


def test_marches_proches_sans_position_ne_demande_pas_de_produit(session, donnees):
    canal = FauxCanal()
    _traiter(canal, session, texte="Marché le plus proche")

    assert "Partagez votre localisation" in canal.dernier
    assert "Quel produit" not in canal.dernier


def test_erreur_canal_ne_propage_pas(session, donnees):
    """Un plantage interne ne doit pas faire échouer le webhook."""
    canal = FauxCanal()

    def casse(destinataire, texte):
        raise RuntimeError("boom")

    canal.envoyer_texte = casse  # type: ignore[method-assign]
    # ne doit pas lever d'exception
    _traiter(canal, session, texte="prix soja Bohicon")
