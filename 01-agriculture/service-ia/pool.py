"""Sémaphore de concurrence : au plus AI_MAX_CONCURRENT calcul(s) lourd(s)."""

import threading
from contextlib import contextmanager
from typing import Iterator

from config import reglages


class ServiceOccupe(Exception):
    """File d'attente pleine : l'appelant doit renvoyer 503."""


_semaphore: threading.Semaphore | None = None
_verrou = threading.Lock()


def semaphore() -> threading.Semaphore:
    """Sémaphore unique du processus, créé à la première utilisation."""
    global _semaphore
    if _semaphore is None:
        with _verrou:
            if _semaphore is None:
                _semaphore = threading.BoundedSemaphore(
                    max(1, reglages.ai_max_concurrent)
                )
    return _semaphore


def recreer(n: int) -> None:
    """Remplace la sémaphore (tests / réglages)."""
    global _semaphore
    with _verrou:
        _semaphore = threading.BoundedSemaphore(max(1, n))


@contextmanager
def occuper_place(attendre_s: float | None = None) -> Iterator[None]:
    """Bloque jusqu'à obtention d'une place, ou lève ServiceOccupe.

    La place est toujours rendue, même en cas d'erreur (finally).
    """
    attente = reglages.ai_attente_s if attendre_s is None else attendre_s
    pris = semaphore().acquire(timeout=attente)
    if not pris:
        raise ServiceOccupe("Service IA surchargé (file pleine).")
    try:
        yield
    finally:
        semaphore().release()
