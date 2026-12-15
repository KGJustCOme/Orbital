"""SQLite storage with controlled, versioned schema migrations.

A single connection is shared and guarded by a lock. WAL journaling keeps the
database consistent if the process is interrupted. All timestamps are stored as
UTC epoch milliseconds (INTEGER).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

MIGRATIONS: list[str] = [
    # v1 — initial schema
    """
    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at INTEGER NOT NULL
    );
    CREATE TABLE candles (
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        open_time INTEGER NOT NULL,
        close_time INTEGER NOT NULL,
        open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
        volume REAL NOT NULL,
        quote_volume REAL,
        source TEXT NOT NULL,
        fetched_at INTEGER NOT NULL,
        PRIMARY KEY (symbol, timeframe, open_time)
    ) WITHOUT ROWID;
    CREATE TABLE tickers (
        symbol TEXT PRIMARY KEY,
        price REAL NOT NULL,
        open_24h REAL, high_24h REAL, low_24h REAL,
        change_pct REAL, volume REAL, quote_volume REAL,
        source TEXT NOT NULL,
        ts INTEGER NOT NULL,
        received_at INTEGER NOT NULL
    );
    CREATE TABLE indicator_snapshots (
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        ts INTEGER NOT NULL,
        data TEXT NOT NULL,
        source TEXT NOT NULL,
        PRIMARY KEY (symbol, timeframe, ts)
    ) WITHOUT ROWID;
    CREATE TABLE signals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        strategy TEXT NOT NULL,
        ts INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        classification TEXT NOT NULL,
        score REAL NOT NULL,
        price REAL NOT NULL,
        source TEXT NOT NULL,
        indicators TEXT NOT NULL,
        conditions TEXT NOT NULL,
        explanation TEXT NOT NULL,
        risk_notes TEXT NOT NULL,
        status TEXT NOT NULL,
        status_reason TEXT,
        UNIQUE (symbol, timeframe, strategy, ts)
    );
    CREATE INDEX idx_signals_created ON signals(created_at DESC);
    CREATE TABLE positions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol TEXT NOT NULL,
        strategy TEXT NOT NULL,
        side TEXT NOT NULL DEFAULT 'LONG',
        status TEXT NOT NULL,
        qty REAL NOT NULL,
        entry_price REAL NOT NULL,
        entry_time INTEGER NOT NULL,
        entry_fee REAL NOT NULL,
        stop_price REAL,
        take_profit REAL,
        risk_amount REAL,
        exit_price REAL,
        exit_time INTEGER,
        exit_fee REAL,
        exit_reason TEXT,
        realized_pnl REAL,
        return_pct REAL,
        r_multiple REAL,
        signal_id INTEGER,
        exit_signal_id INTEGER
    );
    CREATE INDEX idx_positions_status ON positions(status);
    CREATE TABLE trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        position_id INTEGER NOT NULL REFERENCES positions(id),
        symbol TEXT NOT NULL,
        strategy TEXT NOT NULL,
        side TEXT NOT NULL,
        qty REAL NOT NULL,
        ref_price REAL NOT NULL,
        fill_price REAL NOT NULL,
        value REAL NOT NULL,
        fee REAL NOT NULL,
        slippage_cost REAL NOT NULL,
        ts INTEGER NOT NULL,
        reason TEXT NOT NULL
    );
    CREATE TABLE account (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        cash REAL NOT NULL,
        initial_balance REAL NOT NULL,
        realized_pnl REAL NOT NULL DEFAULT 0,
        fees_paid REAL NOT NULL DEFAULT 0,
        peak_equity REAL NOT NULL,
        started_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    );
    CREATE TABLE portfolio_snapshots (
        ts INTEGER PRIMARY KEY,
        equity REAL NOT NULL,
        cash REAL NOT NULL,
        positions_value REAL NOT NULL,
        unrealized_pnl REAL NOT NULL,
        realized_pnl REAL NOT NULL,
        exposure_pct REAL NOT NULL,
        drawdown_pct REAL NOT NULL
    );
    CREATE TABLE risk_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts INTEGER NOT NULL,
        level TEXT NOT NULL,
        kind TEXT NOT NULL,
        message TEXT NOT NULL,
        action TEXT,
        details TEXT
    );
    CREATE INDEX idx_risk_events_ts ON risk_events(ts DESC);
    CREATE TABLE logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts INTEGER NOT NULL,
        level TEXT NOT NULL,
        category TEXT NOT NULL,
        message TEXT NOT NULL,
        details TEXT
    );
    CREATE INDEX idx_logs_ts ON logs(ts DESC);
    CREATE TABLE backtests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at INTEGER NOT NULL,
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        strategy TEXT NOT NULL,
        params TEXT NOT NULL,
        result TEXT NOT NULL
    );
    """,
]


def now_ms() -> int:
    return int(time.time() * 1000)


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if self.path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
        self.migrate()

    # ------------------------------------------------------------------ schema
    def schema_version(self) -> int:
        return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> int:
        """Apply pending migrations, each atomically. Safe to call repeatedly."""
        with self._lock:
            current = self.schema_version()
            for idx, sql in enumerate(MIGRATIONS[current:], start=current + 1):
                self._conn.execute("BEGIN")
                try:
                    for stmt in _split_sql(sql):
                        self._conn.execute(stmt)
                    self._conn.execute(f"PRAGMA user_version = {idx}")
                    self._conn.execute("COMMIT")
                except Exception:
                    self._conn.execute("ROLLBACK")
                    raise
            return self.schema_version()

    # ----------------------------------------------------------------- helpers
    def execute(self, sql: str, params: Iterable[Any] | dict[str, Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params if isinstance(params, dict) else tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                self._conn.executemany(sql, rows)
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def transaction(self) -> "_Tx":
        return _Tx(self)

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def integrity_check(self) -> str:
        with self._lock:
            return str(self._conn.execute("PRAGMA integrity_check").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _Tx:
    """Explicit transaction that holds the connection lock for its duration."""

    def __init__(self, db: Database):
        self.db = db

    def __enter__(self) -> sqlite3.Connection:
        self.db._lock.acquire()
        try:
            self.db._conn.execute("BEGIN IMMEDIATE")
        except Exception:
            self.db._lock.release()
            raise
        return self.db._conn

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.db._conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.db._lock.release()


def _split_sql(sql: str) -> list[str]:
    return [s.strip() for s in sql.split(";") if s.strip()]


def dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), default=_json_default, allow_nan=False)


def loads(text: str | None) -> Any:
    return json.loads(text) if text else None


def _json_default(o: Any) -> Any:
    if hasattr(o, "model_dump"):
        return o.model_dump()
    if hasattr(o, "__dict__"):
        return o.__dict__
    return str(o)
