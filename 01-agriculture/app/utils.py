"""Utilitaires partagés."""

import hashlib


def hash_numero(numero: str) -> str:
    """Empreinte courte d'un numéro : jamais de clair dans les logs.

    SHA-256 tronqué à 12 caractères suffit pour corréler sans révéler.
    """
    return hashlib.sha256(numero.encode("utf-8")).hexdigest()[:12]
