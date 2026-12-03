"""Tests de l'adaptateur français."""

from app.i18n import fr
from app.i18n.messages import msg


def test_reconnait_le_francais_sans_distinguer_les_accents():
    assert fr.reconnaitre_localement("Quel est le prix du maïs ?")


def test_detection_fr_utilise_l_adaptateur_sans_appel_externe(monkeypatch):
    from app.services import traduction_voix

    def aucun_appel_externe():
        raise AssertionError("La détection locale ne doit pas appeler HF.")

    monkeypatch.setattr(traduction_voix, "_client", aucun_appel_externe)
    assert traduction_voix.detecter_langue("Quel est le prix du maïs ?") == "fr"


def test_messages_francais_restant_accessibles_par_i18n():
    assert msg("precision_commune", "fr") == (
        "Dans quelle commune ? Ex. : Bohicon, Cotonou, Parakou."
    )
    assert msg("precision_commune", "fon") == msg("precision_commune", "fr")
