"""Génération du texte de comparatif en français.

À partir des SEULS relevés fournis : un prix par marché (le plus récent),
avec date et source. Sans donnée → message honnête, aucun prix affiché.
"""

from datetime import date

from app.db.models import RelevePrix
from app.i18n import fr


def est_ancien(releve: RelevePrix, aujourdhui: date, delai_jours: int = 7) -> bool:
    """Un relevé est ancien au-delà de `delai_jours` jours."""
    return (aujourdhui - releve.date_releve).days > delai_jours


def texte_comparatif(
    produit: str,
    releves: list[RelevePrix],
    marche_proche_nom: str | None = None,
    distance_km: float | None = None,
    aujourdhui: date | None = None,
    delai_jours: int = 7,
) -> str:
    """Texte court : prix par marché, marché le plus proche, date et source.

    - aucun relevé → liste vide et message « aucune donnée » ;
    - relevé de plus de `delai_jours` jours → mention explicite.
    """
    jour = aujourdhui or date.today()

    if not releves:
        return fr.aucun_prix(produit)

    # Un prix par marché : la liste est déjà triée du plus récent au plus ancien,
    # la première occurrence de chaque marché est donc le bon relevé.
    prix_par_marche: dict[int, RelevePrix] = {}
    for releve in releves:
        prix_par_marche.setdefault(releve.marche_id, releve)

    lignes = [fr.titre_comparatif(produit)]
    nb_anciens = 0
    for releve in prix_par_marche.values():
        ancien = est_ancien(releve, jour, delai_jours)
        if ancien:
            nb_anciens += 1
        lignes.append(
            fr.ligne_prix(
                releve.marche.nom,
                releve.prix_fcfa,
                releve.unite,
                releve.date_releve,
                releve.source,
                ancien,
            )
        )

    if marche_proche_nom:
        lignes.append(fr.marche_le_plus_proche(marche_proche_nom, distance_km))

    if nb_anciens:
        lignes.append(fr.avertissement_prix_anciens(nb_anciens, delai_jours))

    lignes.append("Prix issus de la base uniquement — aucune valeur inventée.")
    return "\n".join(lignes)
