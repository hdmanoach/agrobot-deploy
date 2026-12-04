"""Endpoints /voix/* et /texte/* — fakes, zéro téléchargement de modèle."""

import contextlib
import json
import subprocess

import inference
import pytest
from fastapi.testclient import TestClient
from inference import asr, tts
from main import app
from pool import ServiceOccupe

# --- Audios de test générés localement (ffmpeg, pas de binaire dans git) ---


@pytest.fixture(scope="module")
def wav_1s(tmp_path_factory) -> bytes:
    """1 s de sine 440 Hz en WAV 16 kHz mono."""
    chemin = tmp_path_factory.mktemp("audio") / "test.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(chemin),
        ],
        check=True,
    )
    return chemin.read_bytes()


@pytest.fixture(scope="module")
def wav_35s(tmp_path_factory) -> bytes:
    """35 s > limite de 30 s (test de durée)."""
    chemin = tmp_path_factory.mktemp("audio") / "long.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=35",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(chemin),
        ],
        check=True,
    )
    return chemin.read_bytes()


class FakeASR:
    def __init__(self, reponses: dict[str, str] | None = None):
        self.reponses = reponses or {}
        self.appels: list[str] = []

    def transcrire(self, pcm, iso: str) -> str:
        self.appels.append(iso)
        return self.reponses.get(iso, "prix du soja à Bohicon")


class FakeTradGarde:
    """Traduit un mot hors marqueurs (les marqueurs doivent survivre)."""

    def traduire(self, texte: str, src: str, tgt: str) -> str:
        return texte.replace("soja", "wàhálò") if "fon" in tgt else texte


class FakeTradPerd:
    """Perd les marqueurs (mauvaise traduction)."""

    def traduire(self, texte: str, src: str, tgt: str) -> str:
        return "texte sans marqueur"


class FakeTTS:
    echantillonnage = 16_000

    def synthetiser(self, texte: str):
        return b"RIFF" + b"\x00" * 64, self.echantillonnage


@pytest.fixture()
def client(cle_valide) -> TestClient:
    return TestClient(
        app, headers={"X-API-Key": cle_valide}, raise_server_exceptions=False
    )


@pytest.fixture()
def asr_fake(monkeypatch):
    """ASR factice + PCM factice (aucun décodage réel)."""
    inference.reinitialiser()
    fake = FakeASR()
    inference.enregistrer("asr", lambda: fake)
    monkeypatch.setattr(asr, "decoder_vers_pcm", lambda audio: [0.0])
    return fake


# --- POST /voix/entree ---


class TestVoixEntree:
    def test_401_sans_cle(self, cle_valide, wav_1s):
        sans = TestClient(app, raise_server_exceptions=False)
        reponse = sans.post(
            "/voix/entree", files={"fichier": ("a.wav", wav_1s, "audio/wav")}
        )
        assert reponse.status_code == 401

    def test_422_audio_vide(self, client):
        reponse = client.post(
            "/voix/entree", files={"fichier": ("a.wav", b"", "audio/wav")}
        )
        assert reponse.status_code == 422

    def test_413_trop_gros(self, client):
        gros = b"x" * (2 * 1024 * 1024 + 1)
        reponse = client.post(
            "/voix/entree", files={"fichier": ("a.wav", gros, "audio/wav")}
        )
        assert reponse.status_code == 413

    def test_413_trop_long(self, client, wav_35s):
        reponse = client.post(
            "/voix/entree", files={"fichier": ("a.wav", wav_35s, "audio/wav")}
        )
        assert reponse.status_code == 413
        assert "30 s" in reponse.json()["detail"]

    def test_422_illisible(self, client):
        reponse = client.post(
            "/voix/entree",
            files={"fichier": ("a.bin", b"pas-un-audio\x00", "audio/wav")},
        )
        assert reponse.status_code == 422

    def test_happy_path(self, client, asr_fake, wav_1s):
        asr_fake.reponses["fra"] = "combien le soja ?"
        reponse = client.post(
            "/voix/entree",
            files={"fichier": ("a.wav", wav_1s, "audio/wav")},
        )
        assert reponse.status_code == 200
        corps = reponse.json()
        assert corps["texte"] == "combien le soja ?"
        assert corps["langue"] == "fr"
        assert corps["traduit_vers_fr"] is False

    def test_langue_forcee(self, client, asr_fake, wav_1s):
        asr_fake.reponses["fon"] = "wàhálò"
        reponse = client.post(
            "/voix/entree",
            params={"langue": "fon"},
            files={"fichier": ("a.wav", wav_1s, "audio/wav")},
        )
        assert reponse.status_code == 200
        assert reponse.json()["langue"] == "fon"
        assert asr_fake.appels == ["fon"]

    def test_vers_fr_traduit(self, client, asr_fake, monkeypatch, wav_1s):
        inference.reinitialiser()
        asr_fake.reponses["fon"] = "prix du soja"
        inference.enregistrer("asr", lambda: asr_fake)
        inference.enregistrer("trad_fon", lambda: FakeTradGarde())
        monkeypatch.setattr(asr, "decoder_vers_pcm", lambda audio: [0.0])
        reponse = client.post(
            "/voix/entree",
            params={"langue": "fon", "vers_fr": "true"},
            files={"fichier": ("a.wav", wav_1s, "audio/wav")},
        )
        assert reponse.status_code == 200, reponse.text
        corps = reponse.json()
        assert corps["traduit_vers_fr"] is True
        assert corps["langue"] == "fr"
        assert corps["langue_source"] == "fon"

    def test_cache_renvoie_le_meme_resultat(
        self, client, asr_fake, monkeypatch, wav_1s
    ):
        asr_fake.reponses["fra"] = "prix du maïs"
        fichier = ("a.wav", wav_1s, "audio/wav")
        premiere = client.post("/voix/entree", files={"fichier": fichier})
        # On casse l'ASR : un cache hit ne doit pas l'appeler
        monkeypatch.setattr(
            asr,
            "decoder_vers_pcm",
            lambda audio: (_ for _ in ()).throw(
                RuntimeError("ne doit pas être appelé")
            ),
        )
        seconde = client.post("/voix/entree", files={"fichier": fichier})
        assert premiere.json() == seconde.json()
        assert len(asr_fake.appels) == 1

    def test_503_file_pleine(self, client, asr_fake, monkeypatch, wav_1s):
        @contextlib.contextmanager
        def _occupe():
            raise ServiceOccupe("Service IA surchargé (file pleine).")
            yield  # pragma: no cover

        monkeypatch.setattr("routes.voix.occuper_place", _occupe)
        reponse = client.post(
            "/voix/entree",
            files={"fichier": ("a.wav", wav_1s, "audio/wav")},
        )
        assert reponse.status_code == 503


# --- POST /texte/traduire ---


class TestTexteTraduire:
    def test_401_sans_cle(self):
        sans = TestClient(app, raise_server_exceptions=False)
        reponse = sans.post(
            "/texte/traduire", json={"texte": "x", "src": "fr", "tgt": "fon"}
        )
        assert reponse.status_code == 401

    def test_422_langue_inconnue(self, client):
        reponse = client.post(
            "/texte/traduire",
            json={"texte": "x", "src": "fr", "tgt": "allemand"},
        )
        assert reponse.status_code == 422

    def test_422_yoruba_non_supporte(self, client):
        reponse = client.post(
            "/texte/traduire",
            json={"texte": "x", "src": "yoruba", "tgt": "fr"},
        )
        assert reponse.status_code == 422

    def test_422_texte_vide(self, client):
        reponse = client.post(
            "/texte/traduire", json={"texte": "   ", "src": "fr", "tgt": "fon"}
        )
        assert reponse.status_code == 422

    def test_identite_sans_modele(self, client):
        """src == tgt → pas besoin de modèle ni de clé de cache."""
        reponse = client.post(
            "/texte/traduire", json={"texte": "bonjour", "src": "fr", "tgt": "fr"}
        )
        assert reponse.status_code == 200
        assert reponse.json() == {"texte": "bonjour"}

    def test_traduction_fon(self, client):
        inference.reinitialiser()
        inference.enregistrer("trad_fon", lambda: FakeTradGarde())
        reponse = client.post(
            "/texte/traduire",
            json={"texte": "prix du soja", "src": "fr", "tgt": "fon"},
        )
        assert reponse.status_code == 200
        assert "wàhálò" in reponse.json()["texte"]

    def test_marqueur_perdu_422(self, client):
        inference.reinitialiser()
        inference.enregistrer("trad_fon", lambda: FakeTradPerd())
        reponse = client.post(
            "/texte/traduire",
            json={"texte": "prix : {prix}", "src": "fr", "tgt": "fon"},
        )
        assert reponse.status_code == 422
        assert reponse.json()["detail"].startswith("traduction invalide")

    def test_marqueur_duplique_422(self, client):
        class Duplique:
            def traduire(self, texte, src, tgt):
                return texte + " " + texte

        inference.reinitialiser()
        inference.enregistrer("trad_fon", lambda: Duplique())
        reponse = client.post(
            "/texte/traduire",
            json={"texte": "prix : {prix}", "src": "fr", "tgt": "fon"},
        )
        assert reponse.status_code == 422

    def test_cache(self, client):
        class Lent:
            def __init__(self):
                self.appels = 0

            def traduire(self, texte, src, tgt):
                self.appels += 1
                return "traduit"

        fake = Lent()
        inference.reinitialiser()
        inference.enregistrer("trad_fon", lambda: fake)
        corps = {"texte": "bonjour", "src": "fr", "tgt": "fon"}
        premiere = client.post("/texte/traduire", json=corps)
        seconde = client.post("/texte/traduire", json=corps)
        assert premiere.json() == seconde.json()
        assert fake.appels == 1


# --- POST /voix/sortie ---


class TestVoixSortie:
    def test_422_langue_inconnue(self, client):
        reponse = client.post("/voix/sortie", json={"texte": "x", "langue": "allemand"})
        assert reponse.status_code == 422

    def test_422_texte_vide(self, client):
        reponse = client.post("/voix/sortie", json={"texte": "  ", "langue": "fr"})
        assert reponse.status_code == 422

    def test_happy_path_fr(self, client):
        inference.reinitialiser()
        inference.enregistrer("tts_fr", lambda: FakeTTS())
        reponse = client.post(
            "/voix/sortie",
            json={"texte": "Il reste 450 francs", "langue": "fr"},
        )
        assert reponse.status_code == 200
        corps = reponse.json()
        assert corps["mime"] == "audio/ogg"
        assert corps["audio_base64"]
        # chiffres convertis en mots pour le TTS
        assert "quatre cent cinquante" in corps["texte_dit"]

    def test_marqueurs_neutralises(self, client):
        inference.reinitialiser()
        inference.enregistrer("tts_fon", lambda: FakeTTS())
        inference.enregistrer("trad_fon", lambda: FakeTradGarde())
        reponse = client.post(
            "/voix/sortie",
            json={
                "texte": "Le prix du {produit} est {prix}",
                "langue": "fon",
                "src": "fr",
            },
        )
        assert reponse.status_code == 200
        dit = reponse.json()["texte_dit"]
        assert "{produit}" not in dit
        assert "{prix}" not in dit
        assert "produit" in dit and "prix" in dit

    def test_traduction_marqueur_perdu_422(self, client):
        inference.reinitialiser()
        inference.enregistrer("tts_fon", lambda: FakeTTS())
        inference.enregistrer("trad_fon", lambda: FakeTradPerd())
        reponse = client.post(
            "/voix/sortie",
            json={"texte": "prix : {prix}", "langue": "fon", "src": "fr"},
        )
        assert reponse.status_code == 422
        assert reponse.json()["detail"].startswith("traduction invalide")

    def test_cache(self, client):
        class Compteur:
            def __init__(self):
                self.appels = 0

            def synthetiser(self, texte):
                self.appels += 1
                return b"RIFF" + b"\x00" * 8, 16_000

        fake = Compteur()
        inference.reinitialiser()
        inference.enregistrer("tts_fr", lambda: fake)
        corps = {"texte": "bonjour", "langue": "fr"}
        premiere = client.post("/voix/sortie", json=corps)
        seconde = client.post("/voix/sortie", json=corps)
        assert premiere.json() == seconde.json()
        assert fake.appels == 1
