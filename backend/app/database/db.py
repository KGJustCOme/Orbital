"""SQLite storage with controlled, versioned schema migrations.

A single connection is shared and guarded by a lock. WAL journaling keeps the
database consistent if the process is interrupted. All timestamps are stored as
UTC epoch milliseconds (INTEGER).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import struct
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from ..config import LOG_DIR

_log = logging.getLogger("orbital")

# Migration events are appended to a plain-text file that does not depend on the engine's logger
# (migrations run before the engine configures logging). Fallback: next to the database file.
MIGRATION_LOG_NAME = "orbital-migration.log"
MIGRATION_LOG_DIR: Path = LOG_DIR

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
    # v2 — multi-market layer (Phase 1). STRICTLY ADDITIVE: only CREATE TABLE / CREATE INDEX,
    # no ALTER, no AUTOINCREMENT (sqlite_sequence is never touched), v1 tables unchanged.
    """
    CREATE TABLE instruments (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        asset_class TEXT NOT NULL,
        underlying TEXT NOT NULL,
        quote_ccy TEXT NOT NULL,
        session_id TEXT NOT NULL,
        spec TEXT NOT NULL,
        catalog_version INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE market_bars (
        instrument_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        provider_symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        open_time INTEGER NOT NULL,
        close_time INTEGER NOT NULL,
        open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
        volume REAL,
        volume_kind TEXT NOT NULL,
        currency TEXT NOT NULL,
        latency TEXT NOT NULL,
        delay_seconds INTEGER,
        quality_flags TEXT NOT NULL,
        received_at INTEGER NOT NULL,
        PRIMARY KEY (instrument_id, provider, timeframe, open_time)
    ) WITHOUT ROWID;
    CREATE TABLE market_quotes (
        instrument_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        provider_symbol TEXT NOT NULL,
        price REAL NOT NULL,
        bid REAL, ask REAL,
        ts INTEGER NOT NULL,
        received_at INTEGER NOT NULL,
        currency TEXT NOT NULL,
        latency TEXT NOT NULL,
        delay_seconds INTEGER,
        quality_flags TEXT NOT NULL,
        PRIMARY KEY (instrument_id, provider)
    ) WITHOUT ROWID;
    CREATE TABLE market_data_gaps (
        instrument_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        gap_start INTEGER NOT NULL,
        gap_end INTEGER NOT NULL,
        kind TEXT NOT NULL,
        absent_bars INTEGER NOT NULL,
        expected_bars INTEGER NOT NULL,
        details TEXT,
        detected_at INTEGER NOT NULL,
        PRIMARY KEY (instrument_id, provider, timeframe, gap_start)
    ) WITHOUT ROWID;
    CREATE TABLE fx_reference_rates (
        base TEXT NOT NULL,
        quote TEXT NOT NULL,
        rate_date TEXT NOT NULL,
        source TEXT NOT NULL,
        rate REAL NOT NULL,
        official INTEGER NOT NULL,
        fetched_at INTEGER NOT NULL,
        PRIMARY KEY (base, quote, rate_date, source)
    ) WITHOUT ROWID;
    CREATE TABLE fx_fetch_log (
        cycle_id TEXT NOT NULL,
        attempt INTEGER NOT NULL,
        attempted_at INTEGER NOT NULL,
        outcome TEXT NOT NULL,
        http_status INTEGER,
        error TEXT,
        PRIMARY KEY (cycle_id, attempt)
    );
    CREATE INDEX idx_fx_fetch_log_time ON fx_fetch_log(attempted_at);
    """,
    # v3 — manual paper orders (idempotency + audit trail). STRICTLY ADDITIVE, same rules as v2.
    # One row per client_order_id: a retried/double-clicked submission returns the stored outcome
    # instead of executing twice. Rejected orders are stored too, with the reason.
    """
    CREATE TABLE paper_orders (
        id INTEGER PRIMARY KEY,
        client_order_id TEXT NOT NULL UNIQUE,
        created_at INTEGER NOT NULL,
        symbol TEXT NOT NULL,
        side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
        notional REAL,
        position_id INTEGER,
        ref_price REAL,
        price_source TEXT,
        price_ts INTEGER,
        status TEXT NOT NULL CHECK (status IN ('filled', 'rejected')),
        reason TEXT NOT NULL,
        request TEXT NOT NULL
    );
    CREATE INDEX idx_paper_orders_created ON paper_orders(created_at);
    """,
    # v4 — persistent risk state + partial sells. STRICTLY ADDITIVE, same rules as v2.
    # risk_state: one row (id = 1) with the manual pause and the automatic (rule) pause as two
    # independent layers, plus the user's acknowledgements of automatic blocks, so a restart never
    # silently re-enables simulated trading and a user decision survives restarts.
    # position_splits: a partial sell closes a NEW position row for the sold quantity (its own
    # entry fee share, exit, realized P&L) and reduces the open parent row; this table links them.
    """
    CREATE TABLE risk_state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        manual_paused INTEGER NOT NULL DEFAULT 0 CHECK (manual_paused IN (0, 1)),
        manual_reason TEXT,
        manual_paused_at INTEGER,
        auto_paused INTEGER NOT NULL DEFAULT 0 CHECK (auto_paused IN (0, 1)),
        auto_kind TEXT,
        auto_reason TEXT,
        auto_paused_at INTEGER,
        acknowledgements TEXT NOT NULL DEFAULT '{}',
        disabled_strategies TEXT NOT NULL DEFAULT '{}',
        updated_at INTEGER NOT NULL
    );
    CREATE TABLE position_splits (
        child_id INTEGER PRIMARY KEY REFERENCES positions(id),
        parent_id INTEGER NOT NULL REFERENCES positions(id),
        created_at INTEGER NOT NULL,
        qty REAL NOT NULL CHECK (qty > 0),
        client_order_id TEXT
    );
    CREATE INDEX idx_position_splits_parent ON position_splits(parent_id);
    -- closed-position history sorted by exit time (read backwards = exit_time DESC, id DESC)
    CREATE INDEX idx_positions_status_exit ON positions(status, exit_time);
    """,
]

V1_TABLES = ("settings", "candles", "tickers", "indicator_snapshots", "signals", "positions", "trades",
             "account", "portfolio_snapshots", "risk_events", "logs", "backtests")
V2_NEW_TABLES = ("instruments", "market_bars", "market_quotes", "market_data_gaps", "fx_reference_rates",
                 "fx_fetch_log")
V2_NEW_INDEXES = ("idx_fx_fetch_log_time",)
V3_NEW_TABLES = ("paper_orders",)
V3_NEW_INDEXES = ("idx_paper_orders_created",)
V4_NEW_TABLES = ("risk_state", "position_splits")
V4_NEW_INDEXES = ("idx_position_splits_parent", "idx_positions_status_exit")
LATEST_SCHEMA = len(MIGRATIONS)


class MigrationBackupError(RuntimeError):
    """The pre-migration backup could not be created or verified: the migration is not applied."""


class MigrationVerificationError(RuntimeError):
    """A migration changed pre-existing data or schema: it was rolled back."""


class BackupInvalid(ValueError):
    """A file in backups/ is not a complete, verified backup (missing/mismatched manifest...)."""


def record_migration_event(db_path: str, level: str, message: str) -> str | None:
    """Append a human-readable migration event to orbital-migration.log; never raises.
    Returns the file written, or None if no location was writable."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} [{level}] {message} | database: {db_path}\n"
    getattr(_log, level.lower(), _log.error)("%s (database: %s)", message, db_path)
    for d in (Path(MIGRATION_LOG_DIR), Path(db_path).parent):
        try:
            d.mkdir(parents=True, exist_ok=True)
            target = d / MIGRATION_LOG_NAME
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
                os.fsync(fh.fileno())
            return str(target)
        except Exception:
            continue
    return None


def verify_backup(path: Path | str) -> dict[str, Any]:
    """Check that ``path`` is a complete, verified ORBITAL backup: its manifest exists and says
    'verified', the file SHA-256 matches, integrity_check is ok and every table hash matches.
    Raises BackupInvalid otherwise. Opens the file read-only."""
    path = Path(path)
    if path.suffix != ".db" or not path.is_file():
        raise BackupInvalid(f"{path.name}: not a backup .db file")
    mpath = path.with_suffix(".manifest.json")
    if not mpath.is_file():
        raise BackupInvalid(f"{path.name}: no manifest (incomplete or failed backup)")
    try:
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as exc:
        raise BackupInvalid(f"{mpath.name}: unreadable manifest ({exc})") from exc
    if manifest.get("status") != "verified":
        raise BackupInvalid(f"{mpath.name}: manifest status is not 'verified'")
    if file_sha256(path) != manifest.get("file_sha256"):
        raise BackupInvalid(f"{path.name}: SHA-256 does not match the manifest")
    c = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        if str(c.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise BackupInvalid(f"{path.name}: integrity_check failed")
        if int(c.execute("PRAGMA user_version").fetchone()[0]) != manifest.get("user_version"):
            raise BackupInvalid(f"{path.name}: user_version does not match the manifest")
        if database_fingerprints(c) != manifest.get("tables"):
            raise BackupInvalid(f"{path.name}: table contents do not match the manifest")
    finally:
        c.close()
    return manifest


# ------------------------------------------------------------------ fingerprints
def _canon(value: Any) -> bytes:
    """Type-tagged canonical encoding of one SQLite value (NULL, 0 and '' all differ)."""
    if value is None:
        return b"N;"
    if isinstance(value, int):
        return b"I" + str(value).encode() + b";"
    if isinstance(value, float):
        return b"F" + struct.pack(">d", value).hex().encode() + b";"
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return b"T" + str(len(raw)).encode() + b":" + raw + b";"
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        return b"B" + str(len(raw)).encode() + b":" + raw.hex().encode() + b";"
    raise TypeError(f"unexpected SQLite value type {type(value)}")


def table_fingerprint(conn: sqlite3.Connection, table: str) -> dict[str, Any]:
    """Row count, SHA-256 of the full content (deterministic order) and of the table's SQL."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if row is None:
        return {"exists": False}
    schema_sql = row[0] or ""
    # Rows are encoded canonically and sorted in Python: a total order on the encoded bytes, so the
    # hash never depends on storage order (SQL ORDER BY treats 0, 0.0 and -0.0 as ties).
    encoded = sorted(b"".join(_canon(v) for v in tuple(rec))
                     for rec in conn.execute(f'SELECT * FROM "{table}"'))
    h = hashlib.sha256()
    for row in encoded:
        h.update(b"R" + str(len(row)).encode() + b":" + row)
    n = len(encoded)
    return {"exists": True, "rows": n, "sha256": h.hexdigest(),
            "schema_sha256": hashlib.sha256(schema_sql.encode("utf-8")).hexdigest()}


def database_fingerprints(conn: sqlite3.Connection, tables: Iterable[str] | None = None) -> dict[str, Any]:
    """Fingerprints of the given tables, or of every table (sqlite_sequence included)."""
    if tables is None:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
    return {t: table_fingerprint(conn, t) for t in tables}


def file_sha256(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_ms() -> int:
    return int(time.time() * 1000)


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._sp_seq = 0                                 # savepoint names for nested atomic() blocks
        self.last_backup: dict[str, Any] | None = None   # set when a pre-migration backup is written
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
        """Apply pending migrations, each atomically. Safe to call repeatedly.

        For an existing database (user_version >= 1) a verified backup is written first; if it
        cannot be created or verified, ``MigrationBackupError`` is raised and nothing is migrated.
        Each migration must leave every pre-existing table byte-for-byte identical (content and
        SQL); otherwise it is rolled back and ``MigrationVerificationError`` is raised.
        """
        with self._lock:
            current = self.schema_version()
            if current >= len(MIGRATIONS):
                return current
            if current >= 1 and self.path != ":memory:":
                try:
                    self.last_backup = self._backup_before_migration(current)
                except MigrationBackupError as exc:
                    record_migration_event(
                        self.path, "ERROR",
                        f"Pre-migration backup FAILED: {exc}. The database was NOT migrated and remains at "
                        f"schema v{current}. ORBITAL will not start until the cause is fixed.")
                    raise
                record_migration_event(self.path, "INFO",
                                       f"Verified backup of schema v{current} written: {self.last_backup['path']} "
                                       f"(sha256 {self.last_backup['file_sha256']})")
            for idx, sql in enumerate(MIGRATIONS[current:], start=current + 1):
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    before = database_fingerprints(self._conn) if idx > 1 else {}
                    if self.last_backup and idx == current + 1 and before != self.last_backup["tables"]:
                        raise MigrationVerificationError("database changed between backup and migration")
                    objects_before = self._schema_objects()
                    for stmt in _split_sql(sql):
                        self._conn.execute(stmt)
                    if idx > 1:
                        self._verify_additive(before, objects_before)
                    self._conn.execute(f"PRAGMA user_version = {idx}")
                    self._conn.execute("COMMIT")
                except Exception as exc:
                    self._conn.execute("ROLLBACK")
                    if current >= 1:
                        record_migration_event(
                            self.path, "ERROR",
                            f"Migration to schema v{idx} FAILED and was rolled back: {type(exc).__name__}: {exc}. "
                            f"The database remains at schema v{self.schema_version()}.")
                    raise
                if current >= 1:
                    record_migration_event(self.path, "INFO", f"Database migrated to schema v{idx}")
            return self.schema_version()

    def _schema_objects(self) -> set[tuple[str, str]]:
        return {(r[0], r[1]) for r in self._conn.execute("SELECT type, name FROM sqlite_master").fetchall()}

    def _verify_additive(self, before: dict[str, Any], objects_before: set[tuple[str, str]]) -> None:
        after = database_fingerprints(self._conn, before.keys())
        changed = sorted(t for t in before if before[t] != after[t])
        if changed:
            raise MigrationVerificationError(f"migration modified existing tables: {changed}")
        added = self._schema_objects() - objects_before
        bad = sorted(n for typ, n in added if typ not in ("table", "index") or n == "sqlite_sequence")
        if bad:
            raise MigrationVerificationError(f"migration created unexpected objects: {bad}")
        for typ, name in added:
            sql = self._conn.execute("SELECT sql FROM sqlite_master WHERE type=? AND name=?",
                                     (typ, name)).fetchone()[0] or ""
            if "AUTOINCREMENT" in sql.upper():
                raise MigrationVerificationError(f"new table {name} uses AUTOINCREMENT")

    def _backup_before_migration(self, version: int) -> dict[str, Any]:
        """Online backup to ``<db dir>/backups`` + independent verification + SHA-256 manifest.

        The copy is written as ``*.db.partial`` and only renamed to ``*.db`` after verification;
        the manifest (``*.manifest.json``, status 'verified') is renamed into place LAST, so its
        presence marks a complete backup. On any failure only the files created by this attempt
        are removed; existing backups are never touched. Always raises MigrationBackupError on failure.
        """
        src = Path(self.path)
        bdir = src.parent / "backups"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        final = bdir / f"{src.stem}-v{version}-{stamp}.db"
        partial = final.with_name(final.name + ".partial")
        mfinal = final.with_suffix(".manifest.json")
        mpartial = mfinal.with_name(mfinal.name + ".partial")
        created: list[Path] = []
        try:
            bdir.mkdir(parents=True, exist_ok=True)
            if any(p.exists() for p in (final, partial, mfinal, mpartial)):
                raise MigrationBackupError(f"backup name collision: {final.name}")
            size = sum(p.stat().st_size for p in (src, Path(f"{src}-wal")) if p.exists())
            free = shutil.disk_usage(bdir).free
            if free < 2 * size + 10 * 1024 * 1024:
                raise MigrationBackupError(f"not enough free disk space for the backup ({free} bytes free)")
            source_fp = database_fingerprints(self._conn)
            created.append(partial)
            dst = sqlite3.connect(str(partial))
            try:
                self._conn.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")   # self-contained single file
            finally:
                dst.close()
            chk = sqlite3.connect(f"file:{partial.as_posix()}?mode=ro", uri=True)
            try:
                integrity = str(chk.execute("PRAGMA integrity_check").fetchone()[0])
                backup_version = int(chk.execute("PRAGMA user_version").fetchone()[0])
                backup_fp = database_fingerprints(chk)
            finally:
                chk.close()
            if integrity != "ok":
                raise MigrationBackupError(f"backup integrity_check failed: {integrity}")
            if backup_version != version:
                raise MigrationBackupError(f"backup user_version {backup_version} != {version}")
            if backup_fp != source_fp:
                diff = sorted(t for t in set(source_fp) | set(backup_fp) if source_fp.get(t) != backup_fp.get(t))
                raise MigrationBackupError(f"backup content differs from source in tables {diff}")
            manifest = {
                "status": "verified", "source": str(src), "backup": str(final), "created_at_utc": stamp,
                "user_version": version, "sqlite_version": sqlite3.sqlite_version,
                "file_sha256": file_sha256(partial), "file_size": partial.stat().st_size,
                "integrity_check": integrity, "tables": backup_fp,
                "restore": "Close ORBITAL, move orbital.db, orbital.db-wal and orbital.db-shm aside, "
                           "copy this backup to orbital.db, then verify file_sha256.",
            }
            created.append(mpartial)
            with open(mpartial, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(manifest, indent=1, sort_keys=True))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(partial, final)
            created[created.index(partial)] = final
            if file_sha256(final) != manifest["file_sha256"]:
                raise MigrationBackupError("backup changed while being finalised")
            os.replace(mpartial, mfinal)                   # last step: the backup is now valid
            created = []
            return {"path": str(final), "manifest": str(mfinal), "tables": source_fp,
                    "file_sha256": manifest["file_sha256"]}
        except Exception as exc:
            removed = []
            for p in created:                              # only what this attempt created
                try:
                    p.unlink()
                    removed.append(p.name)
                except OSError:
                    pass
            note = f" (incomplete files removed: {', '.join(removed)})" if removed else ""
            if isinstance(exc, MigrationBackupError):
                raise MigrationBackupError(f"{exc}{note}") from exc
            raise MigrationBackupError(f"pre-migration backup failed: {type(exc).__name__}: {exc}{note}") from exc

    # ----------------------------------------------------------------- helpers
    def execute(self, sql: str, params: Iterable[Any] | dict[str, Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params if isinstance(params, dict) else tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self.atomic() as conn:
            conn.executemany(sql, rows)

    @contextmanager
    def atomic(self) -> Iterator[sqlite3.Connection]:
        """All-or-nothing unit of work that may be nested.

        The outermost call opens ``BEGIN IMMEDIATE`` and commits on success / rolls back on any
        exception; a nested call (connection already inside a transaction, e.g. within
        :meth:`transaction` or another ``atomic``) uses a SAVEPOINT so an inner failure undoes only
        its own writes and the error still propagates. The connection lock is held throughout, so
        no other thread can interleave writes with the unit of work.
        """
        with self._lock:
            if self._conn.in_transaction:
                self._sp_seq += 1
                name = f"orbital_sp_{self._sp_seq}"
                self._conn.execute(f"SAVEPOINT {name}")
                try:
                    yield self._conn
                except BaseException:
                    self._conn.execute(f"ROLLBACK TO {name}")
                    self._conn.execute(f"RELEASE {name}")
                    raise
                self._conn.execute(f"RELEASE {name}")
                return
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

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
