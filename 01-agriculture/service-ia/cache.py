"""Cache disque TTL : clé = empreinte SHA-256 du contenu + paramètres."""

import base64
import json
import os
import tempfile
import threading
import time
from pathlib import Path

from config import reglages

_verrou = threading.Lock()


def empreinte(*blocs: bytes) -> str:
    """Déterministe : même entrée → même clé (hash séparateur nul)."""
    import hashlib

    h = hashlib.sha256()
    for bloc in blocs:
        h.update(bloc)
        h.update(b"\x00")
    return h.hexdigest()


def _chemin(cle: str) -> Path:
    dossier = Path(reglages.cache_dir)
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier / f"{cle}.json"


def obtenir(cle: str) -> tuple[bytes, str] | None:
    """(octets, mime) si l'entrée existe et n'est pas expirée, sinon None.

    Une entrée illisible est supprimée (cache corrupt = cache absent).
    """
    chemin = _chemin(cle)
    try:
        with _verrou:
            brut = chemin.read_bytes()
    except OSError:
        return None
    try:
        entree = json.loads(brut)
        if float(entree["exp"]) < time.time():
            supprimer(cle)
            return None
        return base64.b64decode(entree["data"]), str(entree["mime"])
    except Exception:  # noqa: BLE001 — JSON/valeurs corrompus → purger
        supprimer(cle)
        return None


def poser(cle: str, donnees: bytes, mime: str) -> None:
    """Écrit de façon atomique (temporaire puis remplacement)."""
    entree = {
        "exp": time.time() + reglages.cache_ttl_s,
        "mime": mime,
        "data": base64.b64encode(donnees).decode("ascii"),
    }
    chemin = _chemin(cle)
    with _verrou:
        fd, tmp = tempfile.mkstemp(dir=str(chemin.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as flux:
                json.dump(entree, flux)
            os.replace(tmp, chemin)
        except Exception:  # noqa: BLE001
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def supprimer(cle: str) -> None:
    try:
        with _verrou:
            _chemin(cle).unlink(missing_ok=True)
    except OSError:
        pass


def purger() -> int:
    """Supprime les entrées expirées ; renvoie le nombre purgées."""
    dossier = Path(reglages.cache_dir)
    if not dossier.is_dir():
        return 0
    maintenant = time.time()
    compte = 0
    for fichier in dossier.glob("*.json"):
        try:
            entree = json.loads(fichier.read_bytes())
            if float(entree["exp"]) < maintenant:
                fichier.unlink(missing_ok=True)
                compte += 1
        except Exception:  # noqa: BLE001
            fichier.unlink(missing_ok=True)
            compte += 1
    return compte
