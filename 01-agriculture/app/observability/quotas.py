"""Alertes non bloquantes basées sur les appels sortants observés."""

import logging
import math
import threading
from datetime import datetime, timezone

from app.config import settings
from app.observability.store import global_counters
from app.observability.trace import record_event

logger = logging.getLogger("app.observability.quotas")
_alert_lock = threading.Lock()
_alerted: set[tuple[str, str, str, str]] = set()


def verifier_seuils(service: str) -> None:
    limites = {
        "gemini": ("minute", settings.gemini_rpm_max),
        "huggingface": ("day", settings.hf_req_jour_max),
    }
    if service not in limites:
        return

    periode, limite = limites[service]
    if limite <= 0:
        return
    nombre = global_counters()[periode].get(service, {}).get("requests", 0)
    now = datetime.now(timezone.utc)
    bucket = (
        now.strftime("%Y-%m-%dT%H:%M")
        if periode == "minute"
        else now.strftime("%Y-%m-%d")
    )
    seuils = (("80%", math.ceil(limite * 0.8)), ("100%", limite))
    for libelle, seuil in seuils:
        cle = (service, periode, bucket, libelle)
        if nombre < seuil:
            continue
        with _alert_lock:
            if cle in _alerted:
                continue
            _alerted.add(cle)
        logger.warning(
            "Quota observé %s à %s: %d/%d",
            service,
            libelle,
            nombre,
            limite,
        )
        record_event(
            "QUOTA_ALERTE",
            service="quota",
            direction="interne",
            data_type="json",
            status="ok",
            cause=f"{service}_{libelle}",
        )
