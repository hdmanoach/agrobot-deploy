"""Squelette FastAPI du service IA (port 7860, 1 worker uvicorn)."""

import logging
import sys
import threading
import traceback
from contextlib import asynccontextmanager

from config import reglages
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

# Imports à côté des routes : enregistrent les fabricants paresseux
# (aucun torch à l'import — les modèles ne se chargent qu'à la demande).
from inference import asr as _asr  # noqa: F401
from inference import traduction as _traduction  # noqa: F401
from inference import tts as _tts  # noqa: F401
from routes import health, texte, voix

logger = logging.getLogger("service.ia")


class FiltreSansContenu(logging.Filter):
    """Les logs ne portent jamais le contenu des messages (confidentialité)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return True


def configurer_journalisation() -> None:
    """Logs JSON sur stdout, sans contenu utilisateur."""
    import json
    import time

    class FormatJSON(logging.Formatter):
        def format(self, record: logging.LogRecord) -> str:
            entree = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "niveau": record.levelname,
                "journal": record.name,
                "message": record.getMessage(),
            }
            if record.exc_info:
                entree["exception"] = self.formatException(record.exc_info)
            return json.dumps(entree, ensure_ascii=False)

    racine = logging.getLogger()
    if not racine.handlers:
        sortie = logging.StreamHandler(sys.stdout)
        sortie.setFormatter(FormatJSON())
        racine.addHandler(sortie)
        racine.setLevel(logging.INFO)


def _prechauffer_en_tache() -> None:
    """Charge tous les modèles en tâche de fond (démarrage non bloquant).

    Les appels entrants attendent les mêmes verrous par modèle : un premier
    client en cours de route paie simplement le chargement en parallèle.
    """
    from inference import prechauffer

    try:
        noms = prechauffer()
        logger.info("préchauffage terminé : %s", ", ".join(noms) or "aucun modèle")
    except (
        Exception
    ) as exc:  # noqa: BLE001 — un chargement qui échoue ne tue pas le service
        logger.warning("préchauffage interrompu : %s", exc)


def creer_app() -> FastAPI:
    configurer_journalisation()

    @asynccontextmanager
    async def lifespan(_application: FastAPI):
        if reglages.prechauffer_demarrage:
            threading.Thread(
                target=_prechauffer_en_tache,
                name="prechauffage",
                daemon=True,
            ).start()
        yield

    application = FastAPI(
        title="Service IA — AgroBot",
        version="1.0.0",
        description=(
            "Voix et traduction locaux : STT, traduction fr/fon/yoruba, TTS. "
            "Aucun prix n'est produit ici — c'est l'affaire de l'API."
        ),
        lifespan=lifespan,
    )
    application.include_router(health.router)
    application.include_router(voix.router)
    application.include_router(texte.router)

    @application.exception_handler(Exception)
    def _erreur_sans_fuite(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "erreur non gérée sur %s : %s",
            request.url.path,
            "".join(traceback.format_exception(exc))[-2000:],
        )
        return JSONResponse(status_code=500, content={"detail": "Erreur interne."})

    return application


app = creer_app()
