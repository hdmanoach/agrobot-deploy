"""Persistance des événements de trace en base et en JSON Lines."""

import json
import logging
import sys
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import case, delete, func, select

from app.config import settings

logger = logging.getLogger("app.observability.store")
_store_lock = threading.Lock()
_store_ready = False
_last_purge: datetime | None = None


def _ensure_store() -> None:
    global _store_ready
    if _store_ready:
        return
    with _store_lock:
        if _store_ready:
            return
        from app.db.models import TraceEvent
        from app.db.session import engine

        TraceEvent.__table__.create(bind=engine, checkfirst=True)
        _store_ready = True


def _purger_si_echu(session) -> None:
    global _last_purge
    now = datetime.now(timezone.utc)
    if _last_purge is not None and now - _last_purge < timedelta(hours=1):
        return
    from app.db.models import TraceEvent

    retention = max(1, settings.trace_retention_days)
    limite = now - timedelta(days=retention)
    session.execute(delete(TraceEvent).where(TraceEvent.started_at < limite))
    _last_purge = now


def append_event(event: dict[str, Any]) -> None:
    """Écrit un seul événement sur stdout et dans trace_events."""
    _ensure_store()
    from app.db.models import TraceEvent
    from app.db.session import SessionLocal

    safe_event = {key: value for key, value in event.items() if value is not None}
    print(
        json.dumps(safe_event, ensure_ascii=False, separators=(",", ":")),
        file=sys.stdout,
        flush=True,
    )

    started_at = datetime.fromisoformat(event["started_at"])
    finished_at = datetime.fromisoformat(event["finished_at"])
    with SessionLocal() as session:
        _purger_si_echu(session)
        session.add(
            TraceEvent(
                trace_id=event["trace_id"],
                channel=event["channel"],
                message_type=event["message_type"],
                ordinal=event["order"],
                stage=event["stage"],
                service=event["service"],
                direction=event["direction"],
                host=event["host"],
                data_type=event["data_type"],
                size_bytes=event["size_bytes"],
                mime_type=event["mime_type"],
                started_at=started_at,
                finished_at=finished_at,
                duration_ms=event["duration_ms"],
                status=event["status"],
                http_status=event["http_status"],
                cause=event["cause"],
                attempt=event["attempt"],
                language=event["language"],
                model=event["model"],
                content=event["content"],
            )
        )
        session.commit()


def events_for_trace(
    trace_id: str, *, include_content: bool = False
) -> list[dict[str, Any]]:
    _ensure_store()
    from app.db.models import TraceEvent
    from app.db.session import SessionLocal

    with SessionLocal() as session:
        rows = session.scalars(
            select(TraceEvent)
            .where(TraceEvent.trace_id == trace_id)
            .order_by(TraceEvent.ordinal)
        ).all()
        return [_as_dict(row, include_content=include_content) for row in rows]


def recent_traces(limit: int = 100) -> list[dict[str, Any]]:
    _ensure_store()
    from app.db.models import TraceEvent
    from app.db.session import SessionLocal

    with SessionLocal() as session:
        rows = session.execute(
            select(
                TraceEvent.trace_id,
                TraceEvent.channel,
                TraceEvent.message_type,
                func.min(TraceEvent.started_at).label("started_at"),
                func.max(TraceEvent.finished_at).label("finished_at"),
                func.max(TraceEvent.language).label("language"),
                func.max(
                    case((TraceEvent.status.in_(("erreur", "timeout")), 1), else_=0)
                ).label("failed"),
                func.count().label("events"),
            )
            .group_by(
                TraceEvent.trace_id,
                TraceEvent.channel,
                TraceEvent.message_type,
            )
            .order_by(func.max(TraceEvent.started_at).desc())
            .limit(max(1, min(limit, 500)))
        ).all()
        result = []
        for row in rows:
            first_failure = session.scalar(
                select(TraceEvent.stage)
                .where(
                    TraceEvent.trace_id == row.trace_id,
                    TraceEvent.status.in_(("erreur", "timeout")),
                )
                .order_by(TraceEvent.ordinal)
                .limit(1)
            )
            result.append(
                {
                    "trace_id": row.trace_id,
                    "channel": row.channel,
                    "message_type": row.message_type,
                    "started_at": row.started_at.isoformat(),
                    "finished_at": row.finished_at.isoformat(),
                    "language": row.language,
                    "failed": bool(row.failed),
                    "failed_stage": first_failure,
                    "events": row.events,
                }
            )
        return result


def counters_for_trace(trace_id: str) -> dict[str, Any]:
    events = events_for_trace(trace_id)
    outbound = [
        event
        for event in events
        if event["direction"] == "sortant"
        and event["service"] in {"huggingface", "gemini", "agroflux", "meta", "twilio"}
    ]
    by_service: dict[str, int] = {}
    durations: dict[str, float] = {}
    for event in events:
        durations[event["stage"]] = round(
            durations.get(event["stage"], 0) + event["duration_ms"], 2
        )
    if events:
        first_started = min(
            datetime.fromisoformat(event["started_at"]) for event in events
        )
        last_finished = max(
            datetime.fromisoformat(event["finished_at"]) for event in events
        )
        total_duration = max(
            0.0, (last_finished - first_started).total_seconds() * 1000
        )
    else:
        total_duration = 0.0
    for event in outbound:
        by_service[event["service"]] = by_service.get(event["service"], 0) + 1
    return {
        "outbound_total": len(outbound),
        "outbound_by_service": by_service,
        "failures": sum(event["status"] in {"erreur", "timeout"} for event in outbound),
        "retries": sum(event["status"] == "retry" for event in outbound),
        "duration_total_ms": round(total_duration, 2),
        "duration_by_stage_ms": durations,
    }


def global_counters() -> dict[str, Any]:
    _ensure_store()
    from app.db.models import TraceEvent
    from app.db.session import SessionLocal

    now = datetime.now(timezone.utc)
    minute = now - timedelta(minutes=1)
    day = now - timedelta(days=1)
    result: dict[str, Any] = {}
    with SessionLocal() as session:
        for label, cutoff in (("minute", minute), ("day", day)):
            rows = session.execute(
                select(
                    TraceEvent.service,
                    func.count().label("requests"),
                    func.sum(
                        case(
                            (TraceEvent.status.in_(("erreur", "timeout")), 1),
                            else_=0,
                        )
                    ).label("failures"),
                    func.sum(case((TraceEvent.status == "retry", 1), else_=0)).label(
                        "retries"
                    ),
                )
                .where(
                    TraceEvent.direction == "sortant",
                    TraceEvent.started_at >= cutoff,
                    TraceEvent.service.in_(
                        ("huggingface", "gemini", "agroflux", "meta", "twilio")
                    ),
                )
                .group_by(TraceEvent.service)
            ).all()
            result[label] = {
                row.service: {
                    "requests": row.requests,
                    "failures": int(row.failures or 0),
                    "retries": int(row.retries or 0),
                }
                for row in rows
            }
    return result


def _as_dict(row, *, include_content: bool) -> dict[str, Any]:
    result = {
        "trace_id": row.trace_id,
        "channel": row.channel,
        "message_type": row.message_type,
        "order": row.ordinal,
        "stage": row.stage,
        "service": row.service,
        "direction": row.direction,
        "host": row.host,
        "data_type": row.data_type,
        "size_bytes": row.size_bytes,
        "mime_type": row.mime_type,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat(),
        "duration_ms": row.duration_ms,
        "status": row.status,
        "http_status": row.http_status,
        "cause": row.cause,
        "attempt": row.attempt,
        "language": row.language,
        "model": row.model,
    }
    if include_content and row.content:
        result["content"] = row.content
    return result
