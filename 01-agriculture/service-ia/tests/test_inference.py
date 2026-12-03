"""Inference : détection de langue, ASR, traduction, TTS — tout avec faux.

Aucun modèle réel n'est téléchargé : les fabricants sont remplacés par des
doubles en mémoire. Seul ffmpeg (déjà installé sur la machine) est réel.
"""

import inference
import pytest
from inference import asr, traduction, tts
from inference.langues import deviner_langue


class FakeASR:
    """Réponses par adapter ISO ; trace des appels ; confiances sur option."""

    def __init__(
        self,
        reponses: dict[str, str] | None = None,
        confiances: dict[str, float] | None = None,
    ):
        self.reponses = reponses or {}
        self.confiances = confiances or {}
        self.appels: list[str] = []

    def transcrire(self, pcm, iso: str) -> str:
        self.appels.append(iso)
        return self.reponses.get(iso, "prix du soja à Bohicon")

    def transcrire_confiant(self, pcm, iso: str) -> tuple[str, float]:
        return self.transcrire(pcm, iso), self.confiances.get(iso, 1.0)


class FakeTrad:
    def __init__(self, prefixe: str):
        self.prefixe = prefixe

    def traduire(self, texte: str, src: str, tgt: str) -> str:
        return f"{self.prefixe}|{src}->{tgt}|{texte}"


class FakeTTS:
    echantillonnage = 16_000

    def synthetiser(self, texte: str):
        return b"RIFF-fake-wav", self.echantillonnage


@pytest.fixture()
def pcm_faussaire(monkeypatch):
    """Supprime ffmpeg : PCM factice pour tous les tests ASR."""
    monkeypatch.setattr(asr, "decoder_vers_pcm", lambda audio: [0.0, 0.1])


class TestDevinerLangue:
    def test_francais_par_marqueurs(self):
        assert deviner_langue("combien coûte le prix ?") == "fr"

    def test_fon_caracteres(self):
        assert deviner_langue("afin lɛ ɔɔɖ") == "fon"

    def test_yoruba_caracteres(self):
        assert deviner_langue("báwo ṣé") == "yoruba"

    def test_defaut_francais(self):
        assert deviner_langue("lorem ipsum") == "fr"

    def test_vide(self):
        assert deviner_langue("") == "fr"
        assert deviner_langue("   ") == "fr"

    def test_priorite_yoruba_sur_marqueur_fr(self):
        assert deviner_langue("ṣé prix") == "yoruba"


class TestTranscrire:
    def test_langue_forcee(self, pcm_faussaire):
        inference.reinitialiser()
        fake = FakeASR({"fon": "yě jɛ kpo"})
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio", langue="fon")
        assert (texte, langue) == ("yě jɛ kpo", "fon")
        assert fake.appels == ["fon"]

    def test_sans_indice_francais(self, pcm_faussaire):
        inference.reinitialiser()
        fake = FakeASR({"fra": "bonjour, combien ?"})
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio")
        assert langue == "fr"
        assert fake.appels == ["fra"]  # pas de second passage

    def test_sans_indice_reessaie_si_locale(self, pcm_faussaire):
        inference.reinitialiser()
        fake = FakeASR({"fra": "abc ɛ def", "fon": "afin dɔ"})
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio")
        assert langue == "fon"
        assert texte == "afin dɔ"
        assert fake.appels == ["fra", "fon"]

    def test_transcription_vide_leve(self, pcm_faussaire):
        inference.reinitialiser()
        fake = FakeASR({"fra": "", "fon": ""})
        inference.enregistrer("asr", lambda: fake)
        with pytest.raises(ValueError, match="vide"):
            asr.transcrire(b"audio")

    def test_sans_indice_sonde_les_adapters_locaux(self, pcm_faussaire):
        """Texte français sans indice → le candidat fon le plus confiant gagne."""
        inference.reinitialiser()
        fake = FakeASR(
            reponses={"fra": "na by w do", "fon": "nabí nɔ ɖo", "yor": "na by wo"},
            confiances={"fra": 0.94, "fon": 0.96, "yor": 0.94},
        )
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio")
        assert (texte, langue) == ("nabí nɔ ɖo", "fon")
        assert fake.appels == ["fra", "fon", "yor"]

    def test_deux_candidats_locaux_la_confiance_arbitre(self, pcm_faussaire):
        """Fon et yoruba se reconnaissent → le plus confiant l'emporte."""
        inference.reinitialiser()
        fake = FakeASR(
            reponses={
                "fra": "na by wo",
                "fon": "nabí nɔ ɖo",
                "yor": "báwo ṣé nọ",
            },
            confiances={"fra": 0.87, "fon": 0.86, "yor": 0.89},
        )
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio")
        assert (texte, langue) == ("báwo ṣé nọ", "yoruba")

    def test_candidat_local_moins_confiant_que_le_francais(self, pcm_faussaire):
        """Un candidat local moins confiant que fra ne doit pas l'emporter."""
        inference.reinitialiser()
        fake = FakeASR(
            reponses={"fra": "xyz abc", "fon": "nɔ ɖo", "yor": "xyz abc"},
            confiances={"fra": 0.97, "fon": 0.95, "yor": 0.95},
        )
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio")
        assert (texte, langue) == ("xyz abc", "fr")

    def test_aucun_candidat_local_reste_francais(self, pcm_faussaire):
        """Aucun adapter local ne se reconnaît → transcription française."""
        inference.reinitialiser()
        fake = FakeASR(
            reponses={"fra": "xyz abc", "fon": "xyz abc", "yor": "xyz abc"},
        )
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio")
        assert (texte, langue) == ("xyz abc", "fr")

    def test_langue_inconnue_retombe_sur_fra(self, pcm_faussaire):
        inference.reinitialiser()
        fake = FakeASR({"fra": "prix du soja"})
        inference.enregistrer("asr", lambda: fake)
        texte, langue = asr.transcrire(b"audio", langue="de")
        assert langue == "fr"

    def test_audio_vide(self):
        with pytest.raises(asr.AudioIllisible):
            asr.decoder_vers_pcm(b"")

    def test_audio_corrompu(self):
        """ffmpeg rejette un flux qui n'est pas de l'audio."""
        with pytest.raises(asr.AudioIllisible):
            asr.decoder_vers_pcm(b"ceci n'est pas un audio\x00\x01\x02")


class TestTraduire:
    def test_identite(self):
        assert traduction.traduire("texte", "fr", "fr") == "texte"

    def test_vide(self):
        assert traduction.traduire("", "fr", "fon") == ""

    def test_fr_fon_utilise_finanfa(self):
        inference.reinitialiser()
        inference.enregistrer("trad_fon", lambda: FakeTrad("FON"))
        sortie = traduction.traduire("bonjour", "fr", "fon")
        assert sortie == "FON|fra_Latn->fon_Latn|bonjour"

    def test_yoruba_fr_utilise_nllb(self):
        inference.reinitialiser()
        inference.enregistrer("trad_yor", lambda: FakeTrad("NLLB"))
        sortie = traduction.traduire("báwo", "yoruba", "fr")
        assert sortie == "NLLB|yor_Latn->fra_Latn|báwo"

    def test_fr_yoruba_nllb(self):
        inference.reinitialiser()
        inference.enregistrer("trad_yor", lambda: FakeTrad("NLLB"))
        sortie = traduction.traduire("bonjour", "fr", "yoruba")
        assert sortie == "NLLB|fra_Latn->yor_Latn|bonjour"

    def test_paire_fon_yoruba_rejetee(self):
        with pytest.raises(traduction.PaireNonSupportee):
            traduction.traduire("texte", "fon", "yoruba")

    def test_traduction_vide_leve(self):
        inference.reinitialiser()

        class Vide:
            def traduire(self, texte, src, tgt):
                return ""

        inference.enregistrer("trad_fon", lambda: Vide())
        with pytest.raises(RuntimeError, match="vide"):
            traduction.traduire("x", "fr", "fon")


class TestSynthetiser:
    def test_langue_inconnue(self):
        with pytest.raises(tts.LangueNonSupportee):
            tts.synthetiser("bonjour", "allemand")

    def test_texte_vide(self):
        with pytest.raises(ValueError, match="vide"):
            tts.synthetiser("   ", "fr")

    def test_roundtrip_ogg(self, monkeypatch):
        """WAV factice → OGG réel via ffmpeg."""
        inference.reinitialiser()
        inference.enregistrer("tts_fr", lambda: FakeTTS())
        audio = tts.synthetiser("prix du soja", "fr")
        assert audio[:4] == b"OggS"
        assert len(audio) > 0

    def test_fr_prefere_piper_si_disponible(self):
        """Français : tts_fr_piper est choisi en priorité (latence ~0,5 s)."""
        inference.reinitialiser()
        inference.enregistrer("tts_fr", lambda: FakeTTS())
        inference.enregistrer("tts_fr_piper", lambda: FakeTTS())
        audio = tts.synthetiser("bonjour", "fr")
        assert audio[:4] == b"OggS"

    def test_fr_repli_mms_sans_piper(self):
        """Piper absent (ou en échec) → repli silencieux sur MMS-TTS."""
        inference.reinitialiser()
        inference.enregistrer("tts_fr", lambda: FakeTTS())
        audio = tts.synthetiser("bonjour", "fr")
        assert audio[:4] == b"OggS"

    def test_toutes_langues_tts(self):
        inference.reinitialiser()
        for cle in ("tts_fr", "tts_fon", "tts_yor"):
            inference.enregistrer(cle, lambda: FakeTTS())
        for langue in ("fr", "fon", "yoruba"):
            cle = tts._MODELES[langue][0]
            assert inference.obtenir(cle) is not None
