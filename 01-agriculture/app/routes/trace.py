"""Consultation des traces; la vue de démo ne reçoit que des champs expurgés."""

import csv
import hmac
import io
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import settings
from app.observability.store import (
    counters_for_trace,
    events_for_trace,
    global_counters,
    recent_traces,
)

router = APIRouter(tags=["trace"])
_STATIC = Path(__file__).resolve().parent.parent / "static"
_TRACE_HTML = _STATIC / "trace.html"
_basic = HTTPBasic(auto_error=False)


def _autoriser_trace(
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> None:
    if not settings.trace_token:
        raise HTTPException(status_code=404, detail="Trace désactivée.")
    if credentials is None or not (
        hmac.compare_digest(credentials.username, "trace")
        and hmac.compare_digest(credentials.password, settings.trace_token)
    ):
        raise HTTPException(
            status_code=401,
            detail="Authentification requise.",
            headers={"WWW-Authenticate": "Basic"},
        )


@router.get("/trace", include_in_schema=False)
def page_trace(_: None = Depends(_autoriser_trace)) -> FileResponse:
    """Console d'observabilité protégée par HTTP Basic (mot de passe TRACE_TOKEN)."""
    return FileResponse(_TRACE_HTML, media_type="text/html; charset=utf-8")


@router.get("/trace/api/recent")
def traces_recentes(
    limit: int = 100,
    _: None = Depends(_autoriser_trace),
) -> list[dict]:
    return recent_traces(limit)


@router.get("/trace/api/counters")
def compteurs_globaux(_: None = Depends(_autoriser_trace)) -> dict:
    return global_counters()


@router.get("/trace/api/traces/{trace_id}")
def detail_trace(
    trace_id: str,
    _: None = Depends(_autoriser_trace),
) -> dict:
    events = events_for_trace(trace_id, include_content=settings.trace_log_content)
    if not events:
        raise HTTPException(status_code=404, detail="Trace introuvable.")
    return {"events": events, "counters": counters_for_trace(trace_id)}


@router.get("/trace/api/export.csv")
def exporter_csv(_: None = Depends(_autoriser_trace)) -> StreamingResponse:
    output = io.StringIO(newline="")
    champs = (
        "trace_id",
        "channel",
        "message_type",
        "order",
        "stage",
        "service",
        "direction",
        "host",
        "data_type",
        "size_bytes",
        "mime_type",
        "started_at",
        "finished_at",
        "duration_ms",
        "status",
        "http_status",
        "cause",
        "attempt",
        "language",
        "model",
    )
    writer = csv.DictWriter(output, fieldnames=champs, extrasaction="ignore")
    writer.writeheader()
    for trace in recent_traces(500):
        for event in events_for_trace(trace["trace_id"]):
            writer.writerow(event)
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="agrobot-traces.csv"'},
    )


@router.get("/trace/api/demo/{trace_id}", include_in_schema=False)
def detail_trace_demo(trace_id: str) -> dict:
    """Vue minimale destinée au panneau debug; aucun contenu utilisateur."""
    events = events_for_trace(trace_id, include_content=False)
    if not events:
        raise HTTPException(status_code=404, detail="Trace introuvable.")
    return {"events": events, "counters": counters_for_trace(trace_id)}
