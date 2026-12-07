"""One JSON object per log line, so CloudWatch Logs Insights can query any field.

Fields bound with `bind()` (order_id, request_id, ...) are added to every line
until the next `bind()` call, which makes it easy to follow one order through
the logs of all three functions.
"""

import json
import logging
import os
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

_context: ContextVar[dict] = ContextVar("log_context", default={})  # noqa: B039 (never mutated)

_RESERVED = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            **_context.get(),
        }
        line.update({k: v for k, v in vars(record).items() if k not in _RESERVED})
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str)


def bind(**fields) -> None:
    """Replace the fields added to every following log line."""
    _context.set({k: v for k, v in fields.items() if v is not None})


def get_logger(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    if not log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        log.addHandler(handler)
        log.propagate = False  # the Lambda runtime's root handler would print it twice
        log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))
    return log
