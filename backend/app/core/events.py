"""In-process event bus (fan-out to WebSocket clients) and the activity log."""
from __future__ import annotations

import asyncio
import logging
from logging.handlers import RotatingFileHandler
from typing import Any

from ..config import LOG_DIR
from ..database.db import Database, dumps, now_ms


class EventBus:
    """Fan-out pub/sub. Slow subscribers drop their oldest messages instead of blocking the engine."""

    def __init__(self, maxsize: int = 1000):
        self._subs: set[asyncio.Queue] = set()
        self._maxsize = maxsize

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(self._maxsize)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def publish(self, type_: str, data: Any) -> None:
        msg = {"type": type_, "ts": now_ms(), "data": data}
        for q in list(self._subs):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                pass


def setup_file_logging() -> logging.Logger:
    logger = logging.getLogger("orbital")
    if not logger.handlers:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(LOG_DIR / "orbital.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        logger.addHandler(h)
        logger.setLevel(logging.INFO)
    return logger


class ActivityLog:
    """Records system activity in SQLite, the rotating log file and the event bus."""

    LEVELS = {"debug": logging.DEBUG, "info": logging.INFO, "success": logging.INFO,
              "warning": logging.WARNING, "error": logging.ERROR}

    def __init__(self, db: Database, bus: EventBus, retention: int = 50_000):
        self.db = db
        self.bus = bus
        self.retention = retention
        self.logger = setup_file_logging()
        self._writes = 0

    def log(self, level: str, category: str, message: str, details: dict | None = None) -> dict:
        ts = now_ms()
        cur = self.db.execute("INSERT INTO logs (ts, level, category, message, details) VALUES (?,?,?,?,?)",
                              (ts, level, category, message, dumps(details) if details else None))
        entry = {"id": cur.lastrowid, "ts": ts, "level": level, "category": category, "message": message,
                 "details": details}
        self.logger.log(self.LEVELS.get(level, logging.INFO), "[%s] %s", category, message)
        self.bus.publish("log", entry)
        self._writes += 1
        if self._writes % 1000 == 0:
            self.db.execute("DELETE FROM logs WHERE id <= (SELECT MAX(id) FROM logs) - ?", (self.retention,))
        return entry

    def info(self, category: str, message: str, details: dict | None = None) -> dict:
        return self.log("info", category, message, details)

    def success(self, category: str, message: str, details: dict | None = None) -> dict:
        return self.log("success", category, message, details)

    def warning(self, category: str, message: str, details: dict | None = None) -> dict:
        return self.log("warning", category, message, details)

    def error(self, category: str, message: str, details: dict | None = None) -> dict:
        return self.log("error", category, message, details)
