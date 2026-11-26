"""Tests unitaires du texte de comparatif."""

from datetime import date

from app.db.models import Marche, RelevePrix
from app.services.comparatif import est_ancien, texte_comparatif

AUJOURDHUI = date(2026, 11, 22)


def _releve(
    prix: float = 400,
    date_releve: date = date(2026, 11, 18),
    marche_nom: str = "Marché de Bohicon",
    marche_id: int = 1,
) -> RelevePrix:
    """RelevePrix hors base de données (objet simple pour les tests)."""
    marche = Marche(
        nom=marche_nom,
        commune_id=1,
        latitude=6.63,
        longitude=2.08,
    )
    return RelevePrix(
        produit_id=1,
        marche_id=marche_id,
        prix_fcfa=prix,
        unite="kg",
        date_releve=date_releve,
        source="DONNEES_TEST",
        statut="test",
        marche=marche,
    )


def test_aucune_donnee_message_honnete():
    """Aucun relevé → message d'absence, sans aucun chiffre de prix."""
    texte = texte_comparatif("soja", [], aujourdhui=AUJOURDHUI)
    assert "Aucun prix disponible" in texte
    assert "inventé" in texte
    assert "FCFA" not in texte


def test_comparatif_prix_date_source():
    """Le texte contient prix, date et source pour chaque marché."""
    texte = texte_comparatif(
        "soja",
        [_releve()],
        marche_proche_nom="Marché de Bohicon",
        distance_km=1.2,
        aujourdhui=AUJOURDHUI,
    )
    assert "400 FCFA/kg" in texte
    assert "18/11/2026" in texte
    assert "DONNEES_TEST" in texte
    assert "Marché le plus proche : Marché de Bohicon (1.2 km)" in texte


def test_releve_ancien_signale():
    """Un relevé de plus de 7 jours est explicitement marqué."""
    releve = _releve(date_releve=date(2026, 9, 10))  # > 7 jours avant
    texte = texte_comparatif("soja", [releve], aujourdhui=AUJOURDHUI)
    assert "ANCIEN relevé" in texte
    assert "Attention" in texte


def test_releve_recent_pas_ancien():
    """Un relevé de 4 jours n'est pas marqué ancien."""
    releve = _releve(date_releve=date(2026, 11, 18))
    assert not est_ancien(releve, AUJOURDHUI, delai_jours=7)
    texte = texte_comparatif("soja", [releve], aujourdhui=AUJOURDHUI)
    assert "ANCIEN" not in texte


def test_un_prix_par_marche():
    """Deux relevés sur le même marché → une seule ligne (le plus récent)."""
    recent = _releve(prix=400, date_releve=date(2026, 11, 18), marche_id=1)
    ancien = _releve(prix=350, date_releve=date(2026, 9, 1), marche_id=1)
    # Liste triée du plus récent au plus ancien (comme dans prix.py)
    texte = texte_comparatif("soja", [recent, ancien], aujourdhui=AUJOURDHUI)
    assert texte.count("Marché de Bohicon :") == 1
    assert "400 FCFA" in texte
    assert "350" not in texte
