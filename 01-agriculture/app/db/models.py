"""Modèles de données du PoC (SQLAlchemy 2.x, style Mapped)."""

from datetime import date

from sqlalchemy import Date, Float, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base commune à toutes les tables."""


class Produit(Base):
    __tablename__ = "produits"

    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(80), unique=True)
    # Synonymes en français, fon et yoruba (CSV, séparés par des virgules)
    synonymes_fr: Mapped[str] = mapped_column(String(255), default="")
    synonymes_fon: Mapped[str] = mapped_column(String(255), default="")
    synonymes_yoruba: Mapped[str] = mapped_column(String(255), default="")

    releves: Mapped[list["RelevePrix"]] = relationship(back_populates="produit")

    def tous_les_noms(self) -> list[str]:
        """Nom principal + tous les synonymes, en minuscules."""
        brut = ",".join(
            [self.nom, self.synonymes_fr, self.synonymes_fon, self.synonymes_yoruba]
        )
        return [m.strip().lower() for m in brut.split(",") if m.strip()]


class Commune(Base):
    __tablename__ = "communes"

    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(80), unique=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)

    marches: Mapped[list["Marche"]] = relationship(back_populates="commune")


class Marche(Base):
    __tablename__ = "marches"

    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(120), unique=True)
    commune_id: Mapped[int] = mapped_column(ForeignKey("communes.id"))
    # Coordonnées approximatives, à vérifier sur le terrain
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)

    commune: Mapped["Commune"] = relationship(back_populates="marches")
    releves: Mapped[list["RelevePrix"]] = relationship(back_populates="marche")


class RelevePrix(Base):
    """Un relevé de prix : toujours daté et sourcé, jamais inventé."""

    __tablename__ = "releves_prix"

    id: Mapped[int] = mapped_column(primary_key=True)
    produit_id: Mapped[int] = mapped_column(ForeignKey("produits.id"))
    marche_id: Mapped[int] = mapped_column(ForeignKey("marches.id"))
    prix_fcfa: Mapped[float] = mapped_column(Float)
    unite: Mapped[str] = mapped_column(String(20))  # ex. "kg"
    date_releve: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(80))  # ex. "DONNEES_TEST"
    statut: Mapped[str] = mapped_column(String(10))  # "test" ou "reel"

    produit: Mapped["Produit"] = relationship(back_populates="releves")
    marche: Mapped["Marche"] = relationship(back_populates="releves")
