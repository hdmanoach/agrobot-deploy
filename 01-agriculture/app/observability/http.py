"""Clients HTTP et appels SDK instrumentés au même format de trace."""

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

import httpx

from app.observability.trace import exception_details, http_cause, record_event


@dataclass(frozen=True)
class ExternalCall:
    stage: str
    service: str
    host: str
    data_type: str
    size_bytes: int | None = None
    mime_type: str | None = None
    language: str | None = None
    model: str | None = None
    attempt: int = 1


_CURRENT_CALL: ContextVar[ExternalCall | None] = ContextVar(
    "agrobot_external_call", default=None
)
_CLIENT: "TraceHTTPXClient | None" = None


@contextmanager
def external_context(call: ExternalCall) -> Iterator[None]:
    token = _CURRENT_CALL.set(call)
    try:
        yield
    finally:
        _CURRENT_CALL.reset(token)


def _guess_service(host: str) -> str:
    host = host.lower()
    if "huggingface" in host or host.endswith("hf.co"):
        return "huggingface"
    if "googleapis.com" in host:
        return "gemini"
    if "agroflux" in host:
        return "agroflux"
    if "facebook.com" in host or "fbcdn.net" in host or "fbsbx.com" in host:
        return "meta"
    if "twilio.com" in host:
        return "twilio"
    return "http"


def _request_size(request: httpx.Request, explicit_size: int | None) -> int | None:
    header = request.headers.get("content-length")
    if header and header.isdigit():
        return int(header)
    try:
        body = request.content
    except (httpx.RequestNotRead, RuntimeError):
        body = None
    return len(body) if body is not None else explicit_size


def _event_metadata(request: httpx.Request) -> tuple[ExternalCall, datetime]:
    started = request.extensions.get("agrobot_started_at")
    if not isinstance(started, datetime):
        started = datetime.now(timezone.utc)
    meta = request.extensions.get("agrobot_call")
    if not isinstance(meta, ExternalCall):
        meta = _CURRENT_CALL.get()
    if not isinstance(meta, ExternalCall):
        host = request.url.host
        meta = ExternalCall(
            stage="HTTP_REQUEST",
            service=_guess_service(host),
            host=host,
            data_type="json",
        )
    return meta, started


def _on_request(request: httpx.Request) -> None:
    request.extensions["agrobot_started_at"] = datetime.now(timezone.utc)
    request.extensions["agrobot_call"] = _CURRENT_CALL.get()
    request.extensions["agrobot_logged"] = False


def _record_http(
    request: httpx.Request,
    *,
    response: httpx.Response | None = None,
    exc: BaseException | None = None,
) -> None:
    if request.extensions.get("agrobot_logged"):
        return
    request.extensions["agrobot_logged"] = True
    meta, started = _event_metadata(request)
    if exc is not None:
        status, code, cause = exception_details(exc)
    else:
        code = response.status_code if response is not None else None
        cause = http_cause(code)
        status = "ok" if code is None or code < 400 else "erreur"
    record_event(
        meta.stage,
        service=meta.service,
        direction="sortant",
        host=request.url.host,
        data_type=meta.data_type,
        size_bytes=_request_size(request, meta.size_bytes),
        mime_type=meta.mime_type or request.headers.get("content-type"),
        started_at=started,
        duration_ms=max(
            0.0, (datetime.now(timezone.utc) - started).total_seconds() * 1000
        ),
        status=status,
        http_status=code,
        cause=cause,
        attempt=meta.attempt,
        language=meta.language,
        model=meta.model,
    )


def _on_response(response: httpx.Response) -> None:
    _record_http(response.request, response=response)


class TraceHTTPXClient(httpx.Client):
    """Client partagé; les hooks tracent chaque requête et chaque réponse."""

    def __init__(self) -> None:
        super().__init__(
            timeout=60.0,
            event_hooks={"request": [_on_request], "response": [_on_response]},
        )

    def send(self, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        try:
            return super().send(request, **kwargs)
        except Exception as exc:
            _record_http(request, exc=exc)
            raise


def get_http_client() -> TraceHTTPXClient:
    global _CLIENT
    if _CLIENT is None or _CLIENT.is_closed:
        _CLIENT = TraceHTTPXClient()
    return _CLIENT


def close_http_client() -> None:
    global _CLIENT
    if _CLIENT is not None:
        _CLIENT.close()
        _CLIENT = None


def observed_http_request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    call: ExternalCall,
    **kwargs: Any,
) -> httpx.Response:
    """Requête HTTPX observée via les hooks partagés, y compris les clients de test."""
    if isinstance(client, TraceHTTPXClient):
        with external_context(call):
            return getattr(client, method.lower())(url, **kwargs)
    return service_call(
        lambda: getattr(client, method.lower())(url, **kwargs),
        stage=call.stage,
        service=call.service,
        host=call.host,
        data_type=call.data_type,
        size_bytes=call.size_bytes,
        mime_type=call.mime_type,
        language=call.language,
        model=call.model,
        attempt=call.attempt,
    )


def service_call(
    call: Callable[[], Any],
    *,
    stage: str,
    service: str,
    host: str,
    data_type: str,
    size_bytes: int | None = None,
    mime_type: str | None = None,
    language: str | None = None,
    model: str | None = None,
    attempt: int = 1,
    retries: int = 0,
    retry_causes: frozenset[str] = frozenset(),
    retry_http_statuses: frozenset[int] = frozenset(),
    retry_delay: float = 0.0,
) -> Any:
    """Instrumente un appel de SDK; les retries sont explicitement comptés."""
    final_attempt = attempt + retries
    for attempt_number in range(attempt, final_attempt + 1):
        started = datetime.now(timezone.utc)
        meta = ExternalCall(
            stage=stage,
            service=service,
            host=host,
            data_type=data_type,
            size_bytes=size_bytes,
            mime_type=mime_type,
            language=language,
            model=model,
            attempt=attempt_number,
        )
        with external_context(meta):
            try:
                result = call()
            except Exception as exc:
                status, http_status, cause = exception_details(exc)
                retry = attempt_number < final_attempt and (
                    cause in retry_causes or http_status in retry_http_statuses
                )
                record_event(
                    stage,
                    service=service,
                    direction="sortant",
                    host=host,
                    data_type=data_type,
                    size_bytes=size_bytes,
                    mime_type=mime_type,
                    started_at=started,
                    status="retry" if retry else status,
                    http_status=http_status,
                    cause=cause,
                    attempt=attempt_number,
                    language=language,
                    model=model,
                )
                if not retry:
                    raise
            else:
                status_code = getattr(result, "status_code", None)
                cause = http_cause(status_code)
                record_event(
                    stage,
                    service=service,
                    direction="sortant",
                    host=host,
                    data_type=data_type,
                    size_bytes=size_bytes,
                    mime_type=mime_type,
                    started_at=started,
                    status=(
                        "ok" if status_code is None or status_code < 400 else "erreur"
                    ),
                    http_status=status_code,
                    cause=cause,
                    attempt=attempt_number,
                    language=language,
                    model=model,
                )
                return result
        if retry_delay:
            time.sleep(retry_delay * attempt)
    raise RuntimeError("service_call terminé sans résultat")
