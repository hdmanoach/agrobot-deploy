"""Authentification X-API-Key + quota minute."""

from config import reglages
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from securite import exiger_cle, proteger, reinitialiser, verifier_cle


def _app_avec(dependance) -> TestClient:
    app = FastAPI()

    @app.get("/protégé", dependencies=[Depends(dependance)])
    def _route() -> dict:
        return {"statut": "ok"}

    return TestClient(app, raise_server_exceptions=False)


class TestVerifierCle:
    def test_cle_bonne(self, cle_valide):
        assert verifier_cle(cle_valide) is True

    def test_cle_mauvaise(self, cle_valide):
        assert verifier_cle("autre-cle") is False

    def test_cle_absente(self, cle_valide):
        assert verifier_cle(None) is False
        assert verifier_cle("") is False

    def test_service_verrouille_sans_cle_configuree(self):
        """SERVICE_IA_CLE vide → tout refusé (fail closed)."""
        assert reglages.service_ia_cle == ""
        assert verifier_cle("") is False
        assert verifier_cle("nimporte-quoi") is False

    def test_cle_partielle_rejetee(self, cle_valide):
        assert verifier_cle(cle_valide[:-1]) is False
        assert verifier_cle(cle_valide + "!") is False


class TestExigerCle:
    def test_401_sans_entete(self):
        client = _app_avec(exiger_cle)
        assert client.get("/protégé").status_code == 401

    def test_401_avec_mauvaise_cle(self):
        client = _app_avec(exiger_cle)
        assert client.get("/protégé", headers={"X-API-Key": "faux"}).status_code == 401

    def test_200_avec_bonne_cle(self, cle_valide):
        client = _app_avec(exiger_cle)
        reponse = client.get("/protégé", headers={"X-API-Key": cle_valide})
        assert reponse.status_code == 200


class TestQuotaMinute:
    def test_429_au_dela_du_quota(self, cle_valide, monkeypatch):
        monkeypatch.setattr(reglages, "requetes_par_minute", 2)
        client = _app_avec(proteger)
        entete = {"X-API-Key": cle_valide}
        assert client.get("/protégé", headers=entete).status_code == 200
        assert client.get("/protégé", headers=entete).status_code == 200
        assert client.get("/protégé", headers=entete).status_code == 429

    def test_quota_par_identite_distincte(self, cle_valide, monkeypatch):
        monkeypatch.setattr(reglages, "requetes_par_minute", 1)
        client = _app_avec(proteger)
        autre = client.get("/protégé", headers={"X-API-Key": "cle-different"})
        # clé différente = autre fenêtre (mais invalide ici → 401 avant quota)
        assert autre.status_code == 401

    def test_reinitialisation(self, cle_valide, monkeypatch):
        monkeypatch.setattr(reglages, "requetes_par_minute", 1)
        client = _app_avec(proteger)
        entete = {"X-API-Key": cle_valide}
        assert client.get("/protégé", headers=entete).status_code == 200
        assert client.get("/protégé", headers=entete).status_code == 429
        reinitialiser()
        assert client.get("/protégé", headers=entete).status_code == 200


def test_detail_401_nuit_informant():
    """Le 401 ne révèle pas si la clé existe ou non."""
    client = _app_avec(exiger_cle)
    corps = client.get("/protégé", headers={"X-API-Key": "x"}).json()
    assert corps == {"detail": "Clé API invalide."}
