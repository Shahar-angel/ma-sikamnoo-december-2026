"""JSON log lines on stdout for the cloud (Railway shows them, a monitor can filter on "level"). The app's own loggers all use the name "app".
A line is the level and the message only: call sites already keep texts, names and tokens out of messages, and a traceback (which can quote values) is never printed."""
import json
import logging
import sys
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        return json.dumps({"ts": datetime.fromtimestamp(r.created, timezone.utc).isoformat(timespec="seconds"), "level": r.levelname, "logger": r.name,
                           "msg": r.getMessage()}, ensure_ascii=False)


def setup() -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    app = logging.getLogger("app")
    app.handlers, app.level, app.propagate = [h], logging.INFO, False
    logging.getLogger("httpx").setLevel(logging.WARNING)
