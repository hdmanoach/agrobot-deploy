"""Endpoints /health et /admin/prechauffer (squelette fiche 1)."""

from fastapi.testclient import TestClient
from main import app

client = TestClient(app, raise_server_exceptions=False)


def _entete(cle: str) -> dict[str, str]:
    return {"X-API-Key": cle}


class TestHealth:
    def test_200_sans_cle(self):
        """Le healthcheck reste ouvert (sondes, cloudflared)."""
        reponse = client.get("/health")
        assert reponse.status_code == 200
        corps = reponse.json()
        assert corps["statut"] == "ok"
        assert corps["service"] == "service-ia"
        assert corps["modeles_chargees"] == []
        assert isinstance(corps["concurrence_max"], int)

    def test_ne_revele_pas_la_cle(self, cle_valide):
        corps = client.get("/health").json()
        assert cle_valide not in str(corps)


class TestPrechauffer:
    def test_401_sans_cle(self, monkeypatch):
        from config import reglages

        monkeypatch.setattr(reglages, "service_ia_cle", "attendue")
        assert client.post("/admin/prechauffer").status_code == 401

    def test_401_mauvaise_cle(self):
        from config import reglages

        assert reglages.service_ia_cle == ""  # service verrouillé par défaut
        assert client.post("/admin/prechauffer").status_code == 401

    def test_200_avec_cle(self, cle_valide):
        reponse = client.post("/admin/prechauffer", headers=_entete(cle_valide))
        assert reponse.status_code == 200
        corps = reponse.json()
        assert corps["statut"] == "ok"
        assert corps["modeles_chargees"] == []

    def test_fabricant_inconnu_ne_fait_pas_crasher(self, cle_valide):
        """prechauffer() sans fabricant enregistré renvoie une liste vide."""
        reponse = client.post("/admin/prechauffer", headers=_entete(cle_valide))
        assert reponse.json()["charges"] == []
