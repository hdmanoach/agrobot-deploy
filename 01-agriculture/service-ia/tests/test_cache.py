"""Cache disque TTL : empreinte, aller-retour, expiration, corruption."""

import time

from cache import empreinte, obtenir, poser, purger, supprimer
from config import reglages


class TestEmpreinte:
    def test_deterministe(self):
        assert empreinte(b"abc") == empreinte(b"abc")

    def test_depend_du_contenu(self):
        assert empreinte(b"abc") != empreinte(b"abd")

    def test_separe_les_blocs(self):
        """Pas de collision entre (b'ab', b'c') et (b'a', b'bc')."""
        assert empreinte(b"ab", b"c") != empreinte(b"a", b"bc")


class TestAllerRetour:
    def test_roundtrip(self, tmp_path):
        cle = empreinte(b"contenu-audio")
        poser(cle, b"octets", "audio/ogg")
        assert obtenir(cle) == (b"octets", "audio/ogg")

    def test_absent(self):
        assert obtenir(empreinte(b"inconnu")) is None

    def test_mime_conserve(self, tmp_path):
        cle = empreinte(b"x")
        poser(cle, b"d", "audio/wav")
        _, mime = obtenir(cle)
        assert mime == "audio/wav"

    def test_ecrasement(self, tmp_path):
        cle = empreinte(b"x")
        poser(cle, b"v1", "texte/plain")
        poser(cle, b"v2", "texte/plain")
        assert obtenir(cle) == (b"v2", "texte/plain")


class TestExpiration:
    def test_tout_expire(self, tmp_path, monkeypatch):
        monkeypatch.setattr(reglages, "cache_ttl_s", 3600)
        cle = empreinte(b"a")
        poser(cle, b"b", "audio/ogg")
        assert obtenir(cle) is not None
        # On vieillit l'entrée en modifiant l'expiration directement
        import base64
        import json

        chemin = reglages.cache_dir / f"{cle}.json"
        entree = json.loads(chemin.read_bytes())
        entree["exp"] = time.time() - 1
        chemin.write_text(json.dumps(entree), encoding="utf-8")
        assert obtenir(cle) is None
        assert not chemin.exists()  # purgée à la lecture

    def test_purger_compte(self, tmp_path, monkeypatch):
        cle = empreinte(b"vieux")
        poser(cle, b"b", "audio/ogg")
        import json

        chemin = reglages.cache_dir / f"{cle}.json"
        entree = json.loads(chemin.read_bytes())
        entree["exp"] = time.time() - 1
        chemin.write_text(json.dumps(entree), encoding="utf-8")
        assert purger() >= 1
        assert obtenir(cle) is None


class TestCorruption:
    def test_json_invalide(self):
        cle = empreinte(b"teste")
        dossier = reglages.cache_dir
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / f"{cle}.json").write_text("{pas-du-json", encoding="utf-8")
        assert obtenir(cle) is None
        assert not (dossier / f"{cle}.json").exists()

    def test_supprimer(self):
        cle = empreinte(b"a")
        poser(cle, b"b", "audio/ogg")
        supprimer(cle)
        assert obtenir(cle) is None

    def test_supprimer_inexistant(self):
        supprimer(empreinte(b"jamais"))  # ne doit pas lever
