import contextvars
import json
import logging
import os
import urllib.request
import uuid
from datetime import datetime, timezone

_correlation_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default="-"
)

request_logger = logging.getLogger("sdyt.request")


def get_correlation_id() -> str:
    return _correlation_id_ctx.get()


def set_correlation_id(cid: str | None) -> str:
    value = cid or uuid.uuid4().hex
    _correlation_id_ctx.set(value)
    return value


class CorrelationIdMiddleware:
    """Her isteğe X-Correlation-ID atar, yanıta ekler ve isteği loglar."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        cid = set_correlation_id(request.headers.get("X-Correlation-ID"))
        request.correlation_id = cid

        response = self.get_response(request)
        response["X-Correlation-ID"] = cid

        request_logger.info(
            "%s %s -> %s",
            request.method,
            request.path,
            response.status_code,
        )
        return response


class JsonLogFormatter(logging.Formatter):
    """Terminal loglarını servis adı ve korelasyon ID ile JSON formatında yazar."""

    def __init__(self, service_name: str):
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service_name,
            "correlation_id": get_correlation_id(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class SeqLogHandler(logging.Handler):
    """Logları Docker'daki Seq ekranına gönderir; Seq kapalıysa servisi bozmaz."""

    LEVEL_MAP = {
        "DEBUG": "Debug",
        "INFO": "Information",
        "WARNING": "Warning",
        "ERROR": "Error",
        "CRITICAL": "Fatal",
    }

    def __init__(self, service_name: str, seq_url: str | None = None):
        super().__init__()
        self.service_name = service_name
        self.seq_url = (
            seq_url or os.getenv("SEQ_URL") or "http://127.0.0.1:5341"
        ).rstrip("/")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            event = {
                "@t": datetime.now(timezone.utc).isoformat(),
                "@l": self.LEVEL_MAP.get(record.levelname, "Information"),
                "@mt": record.getMessage(),
                "Service": self.service_name,
                "CorrelationId": get_correlation_id(),
                "Logger": record.name,
            }
            if record.exc_info:
                event["@x"] = self.formatException(record.exc_info)

            data = json.dumps(event, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                f"{self.seq_url}/api/events/raw?clef",
                data=data,
                headers={"Content-Type": "application/vnd.serilog.clef"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=0.5):
                pass
        except Exception:
            pass