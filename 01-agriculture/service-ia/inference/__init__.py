"""Registre des modèles chargés (paresseux) + préchauffage.

Les chargeurs réels (asr / traduction / tts) s'enregistrent ici (fiche 2).
Aucun import de torch/transformers à ce niveau : le service démarre vite
et les tests tournent sans modèle.
"""

import logging
import threading

logger = logging.getLogger("service.ia.inference")

_verrou = threading.Lock()
# Un verrou PAR modèle : le chargement (minutes) ne bloque jamais le verrou
# global, sinon tout healthcheck qui appelle modeles_chargees() attend.
_verrous_modeles: dict[str, threading.Lock] = {}
_chargees: dict[str, object] = {}

# (nom logique, callable de chargement) — rempli par les modules d'inférence.
_fabricants: list[tuple[str, callable]] = []


def enregistrer(nom: str, fabricant: callable) -> None:
    """Ajoute un chargeur paresseux (appelé à l'import du module d'inférence)."""
    with _verrou:
        if not any(n == nom for n, _ in _fabricants):
            _fabricants.append((nom, fabricant))


def obtenir(nom: str) -> object:
    """Charge (une seule fois) et renvoie le modèle `nom`.

    Double verrouillage : `_verrou` (registre, bref) puis le verrou du modèle
    pendant le chargement — les healthchecks lisent le registre sans attendre.
    """
    with _verrou:
        modele = _chargees.get(nom)
        if modele is not None:
            return modele
        verrou_modele = _verrous_modeles.setdefault(nom, threading.Lock())
        fabricant = next((f for n, f in _fabricants if n == nom), None)
    if fabricant is None:
        raise KeyError(f"modèle inconnu : {nom}")
    with verrou_modele:
        with _verrou:
            modele = _chargees.get(nom)
            if modele is not None:
                return modele
        logger.info("chargement du modèle %s", nom)
        modele = fabricant()
        with _verrou:
            _chargees[nom] = modele
        return modele


def modeles_chargees() -> list[str]:
    """Noms des modèles actuellement en mémoire."""
    with _verrou:
        return sorted(_chargees)


def prechauffer() -> list[str]:
    """Charge tous les modèles enregistrés ; renvoie ceux réussis."""
    reussis: list[str] = []
    with _verrou:
        noms = [n for n, _ in _fabricants]
    for nom in noms:
        try:
            obtenir(nom)
            reussis.append(nom)
        except Exception as exc:  # noqa: BLE001 — un modèle absent ne bloque pas
            logger.warning("préchauffage impossible pour %s : %s", nom, exc)
    return reussis


def reinitialiser() -> None:
    """Vide le registre (tests)."""
    with _verrou:
        _chargees.clear()
        _fabricants.clear()
        _verrous_modeles.clear()
