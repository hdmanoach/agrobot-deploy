"""Contexte et événements de trace pour une requête de démonstration."""

import contextvars
import functools
import inspect
import logging
import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings

logger = logging.getLogger("app.observability.trace")
DELIVERY_STATUSES = frozenset({"sent", "delivered", "read", "failed"})


@dataclass
class TraceContext:
    trace_id: str
    channel: str
    message_type: str
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    language: str | None = None
    order: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)


_CURRENT_TRACE: contextvars.ContextVar[TraceContext | None] = contextvars.ContextVar(
    "agrobot_trace", default=None
)


def new_trace(channel: str = "demo", message_type: str = "texte") -> TraceContext:
    return TraceContext(
        trace_id=str(uuid.uuid4()), channel=channel, message_type=message_type
    )


def current_trace() -> TraceContext | None:
    return _CURRENT_TRACE.get()


@contextmanager
def bind_trace(trace: TraceContext) -> Iterator[TraceContext]:
    token = _CURRENT_TRACE.set(trace)
    try:
        yield trace
    finally:
        _CURRENT_TRACE.reset(token)


def set_language(language: str | None) -> None:
    trace = current_trace()
    if trace is not None and language:
        trace.language = language


def host_from_url(url: str | None) -> str:
    """Ne conserve que l'hôte; chemin, paramètres et identifiants sont exclus."""
    if not url:
        return ""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def http_cause(status_code: int | None) -> str | None:
    if status_code == 429:
        return "quota_429"
    if status_code == 402:
        return "credits_402"
    if status_code == 503:
        return "model_loading_503"
    if status_code in (401, 403):
        return "auth_401_403"
    if status_code is not None and status_code >= 400:
        return f"http_{status_code}"
    return None


def exception_details(exc: BaseException) -> tuple[str, int | None, str]:
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    status_code = status_code or getattr(exc, "status_code", None)
    status_code = status_code or getattr(exc, "code", None)
    if not isinstance(status_code, int):
        status_code = None

    name = type(exc).__name__.lower()
    if isinstance(exc, TimeoutError) or "timeout" in name:
        return "timeout", status_code, "timeout"
    if str(exc) == "HF_TOKEN absent":
        return "erreur", status_code, "HF_TOKEN_absent"
    if str(exc) == "GEMINI_API_KEY absent":
        return "erreur", status_code, "GEMINI_API_KEY_absente"
    if str(exc).startswith("Transcription indisponible"):
        return "erreur", status_code, "asr_services_indisponibles"
    cause = http_cause(status_code)
    if cause:
        return "erreur", status_code, cause
    if isinstance(exc, (ConnectionError, OSError)) or any(
        word in name for word in ("connect", "network", "transport")
    ):
        return "erreur", status_code, "network"
    return "erreur", status_code, "external_error"


def _text_excerpt(content: str | None, data_type: str) -> str | None:
    if not settings.trace_log_content or data_type != "texte" or not content:
        return None
    excerpt = re.sub(r"https?://\S+", "[url masquée]", content, flags=re.IGNORECASE)
    excerpt = re.sub(
        r"(?i)\b(?:bearer\s+|(?:hf_|AIza|sk-)[A-Za-z0-9_-]{8,})\S*",
        "[secret masqué]",
        excerpt,
    )
    excerpt = re.sub(
        r"(?i)\b(?:token|api[_ -]?key)\s*[:=]\s*\S+",
        "[secret masqué]",
        excerpt,
    )
    excerpt = re.sub(r"(?<!\w)\+?\d[\d\s()-]{7,}\d(?!\w)", "[numéro masqué]", excerpt)
    return re.sub(r"\s+", " ", excerpt)[:80]


def record_event(
    stage: str,
    *,
    service: str = "interne",
    direction: str = "entrant",
    host: str = "",
    data_type: str = "json",
    size_bytes: int | None = None,
    mime_type: str | None = None,
    started_at: datetime | None = None,
    duration_ms: float | None = None,
    status: str = "ok",
    http_status: int | None = None,
    cause: str | None = None,
    attempt: int = 1,
    language: str | None = None,
    model: str | None = None,
    content: str | None = None,
) -> dict[str, Any] | None:
    trace = current_trace()
    if trace is None:
        return None

    finished_at = datetime.now(timezone.utc)
    started_at = started_at or finished_at
    if duration_ms is None:
        duration_ms = max(0.0, (finished_at - started_at).total_seconds() * 1000)
    if language:
        trace.language = language
    trace.order += 1
    event = {
        "trace_id": trace.trace_id,
        "channel": trace.channel,
        "message_type": trace.message_type,
        "order": trace.order,
        "stage": stage,
        "service": service,
        "direction": direction,
        "host": host_from_url(host) if "://" in host else host,
        "data_type": data_type,
        "size_bytes": max(0, size_bytes) if size_bytes is not None else None,
        "mime_type": mime_type.split(";", 1)[0].strip() if mime_type else None,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "duration_ms": round(duration_ms, 2),
        "status": status,
        "http_status": http_status,
        "cause": cause,
        "attempt": max(1, attempt),
        "language": language or trace.language,
        "model": model,
        "content": _text_excerpt(content, data_type),
    }
    trace.events.append(event)

    try:
        from app.observability.store import append_event

        append_event(event)
    except Exception:
        logger.exception("Échec d'enregistrement d'un événement de trace")
    if direction == "sortant" and service in {"huggingface", "gemini"}:
        try:
            from app.observability.quotas import verifier_seuils

            verifier_seuils(service)
        except Exception:
            logger.exception(
                "Échec de vérification du quota observé service=%s", service
            )
    return event


def ignorer_etape(
    stage: str,
    raison: str,
    *,
    service: str = "interne",
    language: str | None = None,
    data_type: str = "json",
    size_bytes: int | None = None,
) -> None:
    record_event(
        stage,
        service=service,
        direction="entrant",
        data_type=data_type,
        size_bytes=size_bytes,
        status="ignoré",
        cause=raison,
        language=language,
    )


def enregistrer_repli(
    stage: str, raison: str, *, service: str = "interne", language: str | None = None
) -> None:
    record_event(
        "REPLI",
        service=service,
        direction="entrant",
        data_type="json",
        status="repli",
        cause=f"{stage}:{raison}",
        language=language,
    )


def _size_of(value: Any) -> int | None:
    if isinstance(value, bytes):
        return len(value)
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    if isinstance(value, (dict, list, tuple)):
        try:
            import json

            return len(
                json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")
            )
        except (TypeError, ValueError):
            return None
    return None


def etape(
    name: str,
    *,
    service: str = "interne",
    data_arg: str | None = None,
    data_type: str = "json",
    language_arg: str | None = None,
) -> Callable:
    """Décorateur qui trace la durée et l'issue d'une étape métier."""

    def decorate(function: Callable) -> Callable:
        signature = inspect.signature(function)

        def metadata(args: tuple, kwargs: dict) -> tuple[int | None, str | None]:
            bound = signature.bind_partial(*args, **kwargs)
            data = bound.arguments.get(data_arg) if data_arg else None
            language = bound.arguments.get(language_arg) if language_arg else None
            return _size_of(data), language

        def record(start: datetime, size: int | None, language: str | None, exc=None):
            if exc is None:
                record_event(
                    name,
                    service=service,
                    data_type=data_type,
                    size_bytes=size,
                    started_at=start,
                    language=language,
                )
            else:
                status, http_status, cause = exception_details(exc)
                record_event(
                    name,
                    service=service,
                    data_type=data_type,
                    size_bytes=size,
                    started_at=start,
                    status=status,
                    http_status=http_status,
                    cause=cause,
                    language=language,
                )

        if inspect.iscoroutinefunction(function):

            @functools.wraps(function)
            async def async_wrapper(*args, **kwargs):
                size, language = metadata(args, kwargs)
                start = datetime.now(timezone.utc)
                try:
                    result = await function(*args, **kwargs)
                except Exception as exc:
                    record(start, size, language, exc)
                    raise
                record(start, size, language)
                return result

        else:

            @functools.wraps(function)
            def sync_wrapper(*args, **kwargs):
                size, language = metadata(args, kwargs)
                start = datetime.now(timezone.utc)
                try:
                    result = function(*args, **kwargs)
                except Exception as exc:
                    record(start, size, language, exc)
                    raise
                record(start, size, language)
                return result

            return sync_wrapper

        return async_wrapper

    return decorate


def record_response(status_code: int, size_bytes: int | None) -> None:
    cause = f"application_http_{status_code}" if status_code >= 400 else None
    record_event(
        "REPONSE",
        service="agrobot",
        direction="sortant",
        host="navigateur",
        data_type="json",
        size_bytes=size_bytes,
        status="ok" if status_code < 400 else "erreur",
        http_status=status_code,
        cause=cause,
    )


def trace_ack_webhook(channel: str, status_code: int = 200) -> None:
    """Point d'entrée prévu pour tracer l'ACK Meta/Twilio lors du branchement."""
    record_event(
        "ACK_WEBHOOK",
        service=channel,
        direction="sortant",
        data_type="json",
        status="ok" if status_code < 400 else "erreur",
        http_status=status_code,
        cause=http_cause(status_code),
    )


def trace_delivery_status(channel: str, delivery_status: str) -> None:
    """Point d'entrée futur pour sent/delivered/read/failed."""
    status = delivery_status.lower()
    if status not in DELIVERY_STATUSES:
        logger.warning("Statut de livraison non reconnu service=%s", channel)
        return
    record_event(
        f"DELIVERY_{status.upper()}",
        service=channel,
        direction="entrant",
        data_type="json",
        status="erreur" if status == "failed" else "ok",
        cause="delivery_failed" if status == "failed" else None,
    )


class DemoTraceMiddleware(BaseHTTPMiddleware):
    """Crée le trace_id au début des deux routes de simulation."""

    async def dispatch(self, request, call_next):
        if request.url.path not in {"/chat", "/chat/voice"}:
            return await call_next(request)

        message_type = "audio" if request.url.path == "/chat/voice" else "texte"
        trace = new_trace(channel="demo", message_type=message_type)
        token = _CURRENT_TRACE.set(trace)
        try:
            response = await call_next(request)
            response.headers["X-Trace-Id"] = trace.trace_id
            length = response.headers.get("content-length")
            try:
                size = int(length) if length is not None else None
            except ValueError:
                size = None
            record_response(response.status_code, size)
            return response
        except Exception as exc:
            status, http_status, cause = exception_details(exc)
            record_event(
                "REPONSE",
                service="agrobot",
                direction="sortant",
                host="navigateur",
                data_type="json",
                status=status,
                http_status=http_status or 500,
                cause=cause,
            )
            raise
        finally:
            _CURRENT_TRACE.reset(token)
