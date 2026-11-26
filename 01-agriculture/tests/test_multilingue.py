"""Tests de l'enveloppe multilingue de l'orchestrateur (STT/TTS/trad mockés)."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.channels.base import CanalTexte
from app.config import settings
from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.services.orchestrateur import _oublier_positions, traiter_message


class FauxCanal(CanalTexte):
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []
        self.audios: list[tuple[str, bytes, str]] = []

    def envoyer_texte(self, destinataire: str, texte: str) -> None:
        self.messages.append((destinataire, texte))

    def envoyer_audio(self, destinataire: str, audio: bytes, mime_type: str) -> None:
        self.audios.append((destinataire, audio, mime_type))

    @property
    def dernier_texte(self) -> str:
        assert self.messages, "aucun texte envoyé"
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
        nom="Marché de Bohicon", commune_id=bohicon.id, latitude=6.63, longitude=2.08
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
def propre(monkeypatch):
    _oublier_positions()
    monkeypatch.setattr(settings, "extraction_mode", "mots-cles")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "hf_token", "")
    yield
    _oublier_positions()


def test_reponse_texte_en_fon_traduite_et_audio(monkeypatch, session, donnees):
    """Origine audio en fon → STT, traduction entrée/sortie, réponse vocale."""
    import app.services.traduction_voix as tv

    monkeypatch.setattr(
        tv, "stt", lambda audio, langue=None: ("prix soja Bohicon", "fon")
    )
    monkeypatch.setattr(tv, "detecter_langue", lambda t: "fon")
    appels_trad = []

    def _traduire(texte, src, tgt):
        appels_trad.append((src, tgt))
        if tgt == "fon":
            return f"[FON]{texte}"
        return texte

    monkeypatch.setattr(tv, "traduire", _traduire)
    textes_tts: list[str] = []

    def _tts(texte, langue):
        textes_tts.append(texte)
        return b"AUDIO_REPONSE"

    monkeypatch.setattr(tv, "tts", _tts)

    canal = FauxCanal()
    traiter_message(
        "22990000001",
        texte=None,
        latitude=None,
        longitude=None,
        est_audio=True,
        audio_bytes=b"ENTREE_OGG",
        canal=canal,
        session=session,
    )

    # traduction entrée (fon→fr) puis sortie (fr→fon)
    assert ("fon", "fr") in appels_trad
    assert ("fr", "fon") in appels_trad
    # réponse vocale envoyée
    assert len(canal.audios) == 1
    assert canal.audios[0][1] == b"AUDIO_REPONSE"
    # le prix vient bien de la base, traduit en fon avant le TTS
    assert len(textes_tts) == 1
    assert "400 FCFA" in textes_tts[0]
    assert textes_tts[0].startswith("[FON]")


def test_stt_indispondable_repli_bientot(monkeypatch, session, donnees):
    """Sans HF token, l'audio → message « bientôt », jamais un plantage."""
    canal = FauxCanal()
    traiter_message(
        "22990000001",
        texte=None,
        latitude=None,
        longitude=None,
        est_audio=True,
        audio_bytes=b"OGG",
        canal=canal,
        session=session,
    )
    assert "vocales" in canal.dernier_texte
    assert canal.audios == []


def test_tts_echoue_repli_texte(monkeypatch, session, donnees):
    """TTS en échec → le texte du comparatif est envoyé quand même."""
    import app.services.traduction_voix as tv

    monkeypatch.setattr(tv, "detecter_langue", lambda t: "fr")

    def _tts_mauvais(texte, langue):
        raise RuntimeError("TTS hors service")

    monkeypatch.setattr(tv, "tts", _tts_mauvais)

    canal = FauxCanal()
    traiter_message(
        "22990000001",
        texte="prix soja Bohicon",
        latitude=None,
        longitude=None,
        est_audio=False,
        canal=canal,
        session=session,
    )
    assert "400 FCFA" in canal.dernier_texte
    assert canal.audios == []


def test_traduction_echoue_garde_le_fr(monkeypatch, session, donnees):
    """Si NLLB tombe, on répond en français — pas d'erreur au canal."""
    import app.services.traduction_voix as tv

    def _traduire_echoue(texte, src, tgt):
        raise RuntimeError("HF hors ligne")

    monkeypatch.setattr(tv, "traduire", _traduire_echoue)
    monkeypatch.setattr(tv, "detecter_langue", lambda t: "yoruba")

    canal = FauxCanal()
    traiter_message(
        "22990000001",
        texte="owo soja ni Bohicon",
        latitude=None,
        longitude=None,
        est_audio=False,
        canal=canal,
        session=session,
    )
    assert "400 FCFA" in canal.dernier_texte
