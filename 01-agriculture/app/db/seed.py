"""Importe les CSV de data/ dans la base de données (opération rejouable).

Usage :
    python -m app.db.seed
"""

import csv
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import DATA_DIR
from app.db.models import Base, Commune, Marche, Produit, RelevePrix
from app.db.session import SessionLocal, engine


def _lire_csv(nom_fichier: str) -> list[dict]:
    """Lit un CSV de data/ et retourne une liste de dictionnaires."""
    chemin = DATA_DIR / nom_fichier
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def seed(session: Session) -> dict[str, int]:
    """Remplace les données de test par celles des CSV. Idempotent.

    Retourne un compteur d'inscriptions par table.
    """
    Base.metadata.create_all(bind=session.get_bind())

    # On repart de zéro pour pouvoir relancer le seed sans doublon
    for modele in (RelevePrix, Marche, Produit, Commune):
        session.execute(delete(modele))

    # 1. Communes
    for ligne in _lire_csv("communes.csv"):
        session.add(
            Commune(
                nom=ligne["nom"],
                latitude=float(ligne["latitude"]),
                longitude=float(ligne["longitude"]),
            )
        )
    session.flush()
    communes = {c.nom: c for c in session.scalars(select(Commune)).all()}

    # 2. Marchés (liés à leur commune)
    for ligne in _lire_csv("marches.csv"):
        commune = communes[ligne["commune"]]
        session.add(
            Marche(
                nom=ligne["nom"],
                commune_id=commune.id,
                latitude=float(ligne["latitude"]),
                longitude=float(ligne["longitude"]),
            )
        )
    session.flush()
    marches = {m.nom: m for m in session.scalars(select(Marche)).all()}

    # 3. Produits (synonymes français/fon ; la colonne historique est conservée)
    for ligne in _lire_csv("produits.csv"):
        session.add(
            Produit(
                nom=ligne["nom"],
                synonymes_fr=ligne["synonymes_fr"],
                synonymes_fon=ligne["synonymes_fon"],
                synonymes_yoruba=ligne["synonymes_yoruba"],
            )
        )
    session.flush()
    produits = {p.nom: p for p in session.scalars(select(Produit)).all()}

    # 4. Relevés de prix — source obligatoirement DONNEES_TEST
    for ligne in _lire_csv("releves_prix.csv"):
        source = ligne["source"]
        if source != "DONNEES_TEST":
            raise ValueError(
                f"Relevé {ligne} : source interdite ({source}). "
                "Seul DONNEES_TEST est accepté pour l'instant."
            )
        session.add(
            RelevePrix(
                produit_id=produits[ligne["produit"]].id,
                marche_id=marches[ligne["marche"]].id,
                prix_fcfa=float(ligne["prix_fcfa"]),
                unite=ligne["unite"],
                date_releve=date.fromisoformat(ligne["date_releve"]),
                source=source,
                statut=ligne["statut"],
            )
        )

    session.commit()

    # 5. Référentiel AgroFlux (CSV déjà raclés) → produits + marchés manquants
    from app.services.agroflux import importer_referentiel_csv

    ref = importer_referentiel_csv(session)

    return {
        "communes": len(communes),
        "marches": len(marches) + ref.get("marches_ajoutes", 0),
        "produits": len(produits) + ref.get("produits_ajoutes", 0),
        "releves_prix": len(_lire_csv("releves_prix.csv")),
        "agroflux": ref,
    }


def sync_agroflux(session: Session) -> dict:
    """Import AgroFlux : référentiel (scraping /donnees) + prix (API si clé).

    Implémenté dans app/services/agroflux.py — les services de calcul
    (prix, geoloc, comparatif) n'ont besoin d'aucune modification.
    """
    from app.services.agroflux import sync_agroflux as _sync

    return _sync(session)


if __name__ == "__main__":
    with SessionLocal() as s:
        compteurs = seed(s)
        print("Seed terminé :", compteurs)
