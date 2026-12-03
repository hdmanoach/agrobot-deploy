"""X-API-Key (comparaison temps constant) et limitation de débit."""

import hashlib
import hmac
import threading
import time
from collections import deque

from config import reglages
from fastapi import HTTPException, Request

_verrou = threading.Lock()
_fenetres: dict[str, deque[float]] = {}


def verifier_cle(cle_recue: str | None) -> bool:
    """Vrai seulement si la clé correspond exactement.

    Service verrouillé (tout 401) tant que SERVICE_IA_CLE est vide.
    """
    attendue = reglages.service_ia_cle
    if not attendue:
        return False
    if not cle_recue:
        return False
    return hmac.compare_digest(cle_recue.encode("utf-8"), attendue.encode("utf-8"))


def exiger_cle(request: Request) -> None:
    """Dépendance : 401 si l'en-tête X-API-Key est absent ou faux."""
    cle = request.headers.get("X-API-Key")
    if not verifier_cle(cle):
        raise HTTPException(status_code=401, detail="Clé API invalide.")


def _identite(request: Request) -> str:
    """Empreinte de la clé (jamais la clé elle-même) ou IP du client."""
    cle = request.headers.get("X-API-Key") or ""
    if cle:
        return "cle:" + hashlib.sha256(cle.encode("utf-8")).hexdigest()[:16]
    hote = request.client.host if request.client else "inconnu"
    return "ip:" + hote


def _autorise(identite: str) -> bool:
    """Fenêtre glissante : au plus `requetes_par_minute` par minute."""
    maintenant = time.monotonic()
    limite = reglages.requetes_par_minute
    with _verrou:
        fenetre = _fenetres.setdefault(identite, deque())
        while fenetre and maintenant - fenetre[0] > 60.0:
            fenetre.popleft()
        if len(fenetre) >= limite:
            return False
        fenetre.append(maintenant)
        return True


def proteger(request: Request) -> None:
    """Dépendance complète : clé valide + quota par minute."""
    exiger_cle(request)
    if not _autorise(_identite(request)):
        raise HTTPException(status_code=429, detail="Trop de requêtes (quota minute).")


def reinitialiser() -> None:
    """Vide les fenêtres de débit (tests)."""
    with _verrou:
        _fenetres.clear()
