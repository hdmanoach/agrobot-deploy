"""Phrasage naturel de la note vocale : phrases parlées, prix intacts."""

from app.services.voix_phrases import phraser_pour_voix


def test_prix_unique_phrase_complete():
    t = phraser_pour_voix(
        "Prix du soja à Cotonou : 350 FCFA/kg (relevé du 15/11/2026)."
    )
    assert "350" in t
    assert t.startswith("Le prix du soja à Cotonou est de 350")
    assert "francs CFA le kilo" in t
    assert "15 novembre 2026" in t
    assert "FCFA" not in t
    assert "(" not in t


def test_comparatif_phrase_et_produit_articule():
    t = phraser_pour_voix(
        "Comparatif des prix — mais. "
        "• Marché de Bohicon : 200 FCFA/kg — relevé du 16/11/2026."
    )
    assert "Comparatif des prix pour le mais" in t
    assert "Au marché de Bohicon, 200 francs CFA le kilo" in t
    assert "16 novembre 2026" in t


def test_questions_courtes_inchangees_sauf_abreviation():
    t = phraser_pour_voix("Dans quelle commune ? Ex. : Bohicon, Cotonou.")
    assert t == "Dans quelle commune ? Par exemple : Bohicon, Cotonou."


def test_marche_le_plus_proche_parle():
    t = phraser_pour_voix("Marché le plus proche : Marché de Bohicon (0.0 km).")
    assert "Le marché le plus proche est le Marché de Bohicon" in t
    assert "à 0.0 kilomètres" in t


def test_aucun_prix_passe_tel_quel():
    t = phraser_pour_voix("Aucun prix pour ce produit.")
    assert t == "Aucun prix pour ce produit."
