"""Session SQLAlchemy et moteur de base de données."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings


def _normaliser_url(url: str) -> str:
    """Render/Supabase envoient postgres://… — SQLAlchemy 2 + psycopg3
    attend postgresql+psycopg://… (le schéma par défaut psycopg2 n'est pas installé).
    """
    if url.startswith("postgres://"):
        url = "postgresql://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://") and "+psycopg" not in url:
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def _args_moteur() -> dict:
    """SQLite exige check_same_thread=False avec FastAPI (threads multiples).
    Aucun argument particulier pour PostgreSQL : la bascule est donc neutre.
    """
    if settings.database_url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    return {}


engine = create_engine(_normaliser_url(settings.database_url), **_args_moteur())
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session():
    """Dépendance FastAPI : fournit une session par requête, toujours fermée."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
