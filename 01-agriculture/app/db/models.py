"""Modèles de données du PoC (SQLAlchemy 2.x, style Mapped)."""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base commune à toutes les tables."""


class Produit(Base):
    __tablename__ = "produits"

    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(80), unique=True)
    # La colonne historique synonymes_yoruba est conservée pour compatibilité
    # de schéma, mais n'est plus utilisée par l'assistant.
    synonymes_fr: Mapped[str] = mapped_column(String(255), default="")
    synonymes_fon: Mapped[str] = mapped_column(String(255), default="")
    synonymes_yoruba: Mapped[str] = mapped_column(String(255), default="")

    releves: Mapped[list["RelevePrix"]] = relationship(back_populates="produit")

    def tous_les_noms(self) -> list[str]:
        """Nom principal + synonymes pris en charge, en minuscules."""
        brut = ",".join([self.nom, self.synonymes_fr, self.synonymes_fon])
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


class TraceEvent(Base):
    """Événement d'observabilité, sans corps audio ni secret."""

    __tablename__ = "trace_events"
    __table_args__ = (
        Index("ix_trace_events_trace_order", "trace_id", "ordinal"),
        Index("ix_trace_events_started_service", "started_at", "service"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(36), index=True)
    channel: Mapped[str] = mapped_column(String(32))
    message_type: Mapped[str] = mapped_column(String(16))
    ordinal: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(64))
    service: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str] = mapped_column(String(16))
    host: Mapped[str] = mapped_column(String(255), default="")
    data_type: Mapped[str] = mapped_column(String(16))
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cause: Mapped[str | None] = mapped_column(String(80), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
