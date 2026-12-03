"""Isolation des tests du service IA : cache local, clés gérées par test."""

import pytest
from cache import purger
from config import reglages
from inference import reinitialiser
from securite import reinitialiser as reinitialiser_debit


@pytest.fixture(autouse=True)
def _environnement_test(monkeypatch, tmp_path):
    """Cache dans un dossier temporaire, quota souple, registre à zéro."""
    monkeypatch.setattr(reglages, "cache_dir", tmp_path / "cache")
    monkeypatch.setattr(reglages, "cache_ttl_s", 3600)
    monkeypatch.setattr(reglages, "requetes_par_minute", 1000)
    reinitialiser()
    reinitialiser_debit()
    purger()
    yield


@pytest.fixture()
def cle_valide(monkeypatch) -> str:
    """Configure une clé de test et la renvoie."""
    cle = "cle-de-test-0123456789"
    monkeypatch.setattr(reglages, "service_ia_cle", cle)
    return cle
