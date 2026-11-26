"""Génération du texte de comparatif en français.

À partir des SEULS relevés fournis : un prix par marché (le plus récent),
avec date et source. Sans donnée → message honnête, aucun prix affiché.
"""

from datetime import date

from app.db.models import RelevePrix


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
        return (
            f"Aucun prix disponible pour « {produit} » : "
            "aucun relevé en base pour cette recherche. "
            "Je n'affiche aucun prix inventé."
        )

    # Un prix par marché : la liste est déjà triée du plus récent au plus ancien,
    # la première occurrence de chaque marché est donc le bon relevé.
    prix_par_marche: dict[int, RelevePrix] = {}
    for releve in releves:
        prix_par_marche.setdefault(releve.marche_id, releve)

    lignes = [f"Comparatif des prix — {produit}"]
    nb_anciens = 0
    for releve in prix_par_marche.values():
        mention = ""
        if est_ancien(releve, jour, delai_jours):
            mention = " — ANCIEN relevé"
            nb_anciens += 1
        lignes.append(
            f"• {releve.marche.nom} : {releve.prix_fcfa:g} FCFA/{releve.unite} — "
            f"relevé du {releve.date_releve.strftime('%d/%m/%Y')} — "
            f"source {releve.source}{mention}"
        )

    if marche_proche_nom:
        distance = f" ({distance_km:.1f} km)" if distance_km is not None else ""
        lignes.append(f"Marché le plus proche : {marche_proche_nom}{distance}.")

    if nb_anciens:
        lignes.append(
            f"Attention : {nb_anciens} relevé(s) ont plus de {delai_jours} jours, "
            "les prix ont pu changer."
        )

    lignes.append("Prix issus de la base uniquement — aucune valeur inventée.")
    return "\n".join(lignes)
