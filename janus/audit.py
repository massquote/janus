"""Action log. Every tool call is written here so you can see what Claude did."""

import json
import logging
from datetime import datetime
from logging.handlers import RotatingFileHandler

from .config import LOG_DIR

_log = logging.getLogger("janus.audit")


def setup() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        LOG_DIR / "actions.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    _log.addHandler(handler)
    _log.setLevel(logging.INFO)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def record(event: str, /, **details) -> None:
    entry = {"time": datetime.now().isoformat(timespec="seconds"), "event": event, **details}
    _log.info(json.dumps(entry, default=str))
