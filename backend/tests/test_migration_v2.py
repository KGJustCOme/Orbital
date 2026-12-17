"""Migration v2: strictly additive, verified backup first, recoverable, v1 code still works on it."""
import json
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import textwrap
from pathlib import Path

import pytest

import app.database.db as dbmod
from app.database.db import (LATEST_SCHEMA, MIGRATIONS, V1_TABLES, V2_NEW_INDEXES, V2_NEW_TABLES, V3_NEW_TABLES, V4_NEW_TABLES, BackupInvalid, Database,
                             MigrationBackupError, database_fingerprints, file_sha256, table_fingerprint,
                             verify_backup)

REPO = Path(__file__).resolve().parents[2]
V1_COMMIT = "6dd559eb12e2763bcc8fb25257890aef5f103fc7"   # reference v1 code (pinned)


def make_v1_db(path: Path) -> None:
    """A populated schema-v1 database in WAL mode, with uncheckpointed WAL content."""
    c = sqlite3.connect(path)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(MIGRATIONS[0])
    c.execute("PRAGMA user_version=1")
    c.executescript("""
    INSERT INTO settings VALUES ('app','{"autostart":false}',1);
    INSERT INTO candles VALUES ('BTC/USDT','5m',0,299999,1.5,2.0,1.0,1.75,10.0,NULL,'binance',1);
    INSERT INTO candles VALUES ('BTC/USDT','5m',300000,599999,0.1,0.30000000000000004,0.1,0.2,0.0,5.5,'okx',2);
    INSERT INTO tickers VALUES ('BTC/USDT',50000.25,NULL,NULL,NULL,-0.0,1.0,2.0,'binance',3,4);
    INSERT INTO indicator_snapshots VALUES ('BTC/USDT','5m',0,'{}','binance');
    INSERT INTO signals (symbol,timeframe,strategy,ts,created_at,classification,score,price,source,indicators,
        conditions,explanation,risk_notes,status) VALUES ('BTC/USDT','5m','s',0,0,'BUY',60.5,1.0,'binance','{}','[]','x','[]','new');
    INSERT INTO positions (symbol,strategy,status,qty,entry_price,entry_time,entry_fee) VALUES ('BTC/USDT','s','OPEN',0.1,1.0,0,0.001);
    INSERT INTO trades (position_id,symbol,strategy,side,qty,ref_price,fill_price,value,fee,slippage_cost,ts,reason)
        VALUES (1,'BTC/USDT','s','BUY',0.1,1.0,1.0005,0.10005,0.0001,0.00005,0,'entry');
    INSERT INTO account VALUES (1,9876.54321,10000.0,0.0,1.25,10000.0,0,1);
    INSERT INTO portfolio_snapshots VALUES (5,10000.0,9000.0,1000.0,0.0,0.0,10.0,0.0);
    INSERT INTO risk_events (ts,level,kind,message) VALUES (1,'warning','k','m');
    INSERT INTO logs (ts,level,category,message,details) VALUES (1,'info','c','héllo ✓',NULL);
    INSERT INTO logs (ts,level,category,message,details) VALUES (2,'info','c','',x'00ff');
    INSERT INTO backtests (created_at,symbol,timeframe,strategy,params,result) VALUES (1,'BTC/USDT','1h','s','{}','{}');
    DELETE FROM logs WHERE id=2;
    """)
    c.commit()
    c.close()


def fp_file(path: Path) -> dict:
    c = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        return database_fingerprints(c)
    finally:
        c.close()


# ------------------------------------------------------------------ migration text
def test_v2_is_create_only_without_autoincrement():
    v2 = MIGRATIONS[1]
    stmts = [s.strip() for s in v2.split(";") if s.strip()]
    assert all(s.upper().startswith(("CREATE TABLE ", "CREATE INDEX ")) for s in stmts)
    assert "AUTOINCREMENT" not in v2.upper() and "ALTER" not in v2.upper() and "DROP" not in v2.upper()
    for t in V1_TABLES:
        assert f"CREATE TABLE {t} " not in v2 and f"CREATE TABLE {t}(" not in v2


# ------------------------------------------------------------------ fingerprints
def test_fingerprint_is_deterministic_and_type_sensitive(tmp_path):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE t (a)")
    c.executemany("INSERT INTO t VALUES (?)", [(None,), (0,), ("",), (0.0,), (-0.0,), (b"",), ("0",)])
    f1 = table_fingerprint(c, "t")
    c2 = sqlite3.connect(":memory:")
    c2.execute("CREATE TABLE t (a)")
    c2.executemany("INSERT INTO t VALUES (?)", [("0",), (b"",), (-0.0,), (0.0,), ("",), (0,), (None,)])  # other order
    assert table_fingerprint(c2, "t") == f1
    c2.execute("UPDATE t SET a=NULL WHERE a=''")    # '' -> NULL must change the hash
    assert table_fingerprint(c2, "t")["sha256"] != f1["sha256"]
    c3 = sqlite3.connect(":memory:")
    c3.execute("CREATE TABLE t (a)")
    c3.execute("INSERT INTO t VALUES (0.30000000000000004)")
    c4 = sqlite3.connect(":memory:")
    c4.execute("CREATE TABLE t (a)")
    c4.execute("INSERT INTO t VALUES (0.3)")
    assert table_fingerprint(c3, "t")["sha256"] != table_fingerprint(c4, "t")["sha256"]


# ------------------------------------------------------------------ migration + backup
def test_migration_preserves_every_v1_table_and_sqlite_sequence(tmp_path):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    before = fp_file(p)
    assert set(V1_TABLES) | {"sqlite_sequence"} == set(before)
    db = Database(p)
    assert db.schema_version() == LATEST_SCHEMA and db.integrity_check() == "ok"
    db.close()
    after = fp_file(p)
    for t in (*V1_TABLES, "sqlite_sequence"):
        assert after[t] == before[t], t                    # rows, content hash and SQL identical
    assert set(after) - set(before) == set(V2_NEW_TABLES) | set(V3_NEW_TABLES) | set(V4_NEW_TABLES)
    c = sqlite3.connect(p)
    idx = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'")}
    assert set(V2_NEW_INDEXES) <= idx
    assert c.execute("SELECT * FROM account").fetchall() == [(1, 9876.54321, 10000.0, 0.0, 1.25, 10000.0, 0, 1)]
    for name, sql in c.execute("SELECT name, sql FROM sqlite_master WHERE type='table'"):
        if name in V2_NEW_TABLES + V3_NEW_TABLES + V4_NEW_TABLES:
            assert "AUTOINCREMENT" not in sql.upper()
    c.close()


def test_migration_is_idempotent(tmp_path):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    Database(p).close()
    snap = fp_file(p)
    backups = sorted((tmp_path / "backups").iterdir())
    db = Database(p)
    assert db.migrate() == LATEST_SCHEMA and db.last_backup is None
    db.close()
    assert fp_file(p) == snap and sorted((tmp_path / "backups").iterdir()) == backups


def test_backup_created_verified_and_restorable(tmp_path):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    before = fp_file(p)
    db = Database(p)
    info = db.last_backup
    db.close()
    bak = Path(info["path"])
    assert bak.parent == tmp_path / "backups" and bak.name.startswith("orbital-v1-")
    man = json.loads(Path(info["manifest"]).read_text(encoding="utf-8"))
    assert man["file_sha256"] == file_sha256(bak) and man["user_version"] == 1
    assert man["integrity_check"] == "ok" and man["tables"] == before
    # restore into a new location, exactly as documented, and compare
    restored = tmp_path / "restore" / "orbital.db"
    restored.parent.mkdir()
    shutil.copy2(bak, restored)
    assert file_sha256(restored) == man["file_sha256"]
    c = sqlite3.connect(restored)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 1
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    c.close()
    assert fp_file(restored) == before
    # the restored v1 copy can be opened (and migrated again) by ORBITAL
    rdb = Database(restored)
    assert rdb.schema_version() == LATEST_SCHEMA
    rdb.close()


def test_failed_backup_blocks_migration(tmp_path, monkeypatch):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    before = fp_file(p)

    def no_space(_):
        return shutil._ntuple_diskusage(10, 10, 0)
    monkeypatch.setattr(dbmod.shutil, "disk_usage", no_space)
    with pytest.raises(MigrationBackupError):
        Database(p)
    assert fp_file(p) == before
    assert sqlite3.connect(p).execute("PRAGMA user_version").fetchone()[0] == 1


def test_failed_backup_verification_blocks_migration(tmp_path, monkeypatch):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    real = dbmod.database_fingerprints
    calls = {"n": 0}

    def tampered(conn, tables=None):
        out = real(conn, tables)
        calls["n"] += 1
        if calls["n"] == 2:                          # the backup copy's fingerprints
            out = {**out, "logs": {**out["logs"], "sha256": "0" * 64}}
        return out
    monkeypatch.setattr(dbmod, "database_fingerprints", tampered)
    with pytest.raises(MigrationBackupError, match="differs"):
        Database(p)
    c = sqlite3.connect(p)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 1
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='instruments'").fetchall()
    c.close()


def test_fresh_database_needs_no_backup(tmp_path):
    db = Database(tmp_path / "new.db")
    assert db.schema_version() == LATEST_SCHEMA and db.last_backup is None
    assert not (tmp_path / "backups").exists()
    db.close()


# ------------------------------------------------------------------ persistent log + partial backups
@pytest.fixture
def mig_log(tmp_path, monkeypatch):
    d = tmp_path / "logs"
    monkeypatch.setattr(dbmod, "MIGRATION_LOG_DIR", d)
    return d / dbmod.MIGRATION_LOG_NAME


def test_backup_failure_is_logged_persistently_and_blocks(tmp_path, monkeypatch, mig_log):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    monkeypatch.setattr(dbmod.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(10, 10, 0))
    with pytest.raises(MigrationBackupError):
        Database(p)
    text = mig_log.read_text(encoding="utf-8")
    assert "[ERROR] Pre-migration backup FAILED" in text and "NOT migrated" in text
    assert "remains at schema v1" in text and str(p) in text
    assert sqlite3.connect(p).execute("PRAGMA user_version").fetchone()[0] == 1


def test_log_falls_back_next_to_database(tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(dbmod, "MIGRATION_LOG_DIR", blocker / "logs")   # cannot be created
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    monkeypatch.setattr(dbmod.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(10, 10, 0))
    with pytest.raises(MigrationBackupError):
        Database(p)
    assert "Pre-migration backup FAILED" in (tmp_path / dbmod.MIGRATION_LOG_NAME).read_text(encoding="utf-8")


def test_logging_failure_never_lets_migration_continue(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "record_migration_event", lambda *a, **k: None)   # nowhere to log
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    monkeypatch.setattr(dbmod.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(10, 10, 0))
    with pytest.raises(MigrationBackupError):
        Database(p)
    assert sqlite3.connect(p).execute("PRAGMA user_version").fetchone()[0] == 1


def test_success_is_logged(tmp_path, mig_log):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    db = Database(p)
    db.close()
    text = mig_log.read_text(encoding="utf-8")
    assert "[INFO] Verified backup of schema v1 written" in text and "[INFO] Database migrated to schema v2" in text


def test_failed_backup_leaves_no_partial_files_and_keeps_valid_backups(tmp_path, monkeypatch, mig_log):
    a = tmp_path / "a.db"
    make_v1_db(a)
    good = Path(Database(a).last_backup["path"])     # a valid backup already in backups/
    good_manifest = good.with_suffix(".manifest.json")
    good_hashes = (file_sha256(good), file_sha256(good_manifest))
    b = tmp_path / "b.db"
    make_v1_db(b)
    real = dbmod.database_fingerprints
    calls = {"n": 0}

    def tampered(conn, tables=None):
        out = real(conn, tables)
        calls["n"] += 1
        if calls["n"] == 2:
            out = {**out, "logs": {**out["logs"], "sha256": "0" * 64}}
        return out
    monkeypatch.setattr(dbmod, "database_fingerprints", tampered)
    with pytest.raises(MigrationBackupError, match="incomplete files removed"):
        Database(b)
    monkeypatch.undo()
    names = sorted(x.name for x in (tmp_path / "backups").iterdir())
    assert names == sorted([good.name, good_manifest.name])          # nothing of b's attempt left
    assert (file_sha256(good), file_sha256(good_manifest)) == good_hashes
    verify_backup(good)


def test_crash_before_manifest_rename_removes_unvalidated_db(tmp_path, monkeypatch):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    real_replace = dbmod.os.replace

    def flaky(src, dst):
        if str(dst).endswith(".manifest.json"):
            raise OSError("simulated crash before the manifest is in place")
        return real_replace(src, dst)
    monkeypatch.setattr(dbmod.os, "replace", flaky)
    with pytest.raises(MigrationBackupError):
        Database(p)
    assert list((tmp_path / "backups").iterdir()) == []
    assert sqlite3.connect(p).execute("PRAGMA user_version").fetchone()[0] == 1


def test_verify_backup_rejects_anything_incomplete(tmp_path):
    p = tmp_path / "orbital.db"
    make_v1_db(p)
    bak = Path(Database(p).last_backup["path"])
    man = verify_backup(bak)
    assert man["status"] == "verified" and man["user_version"] == 1
    lone = bak.with_name("orbital-v1-lonely.db")                     # a .db without manifest
    shutil.copy2(bak, lone)
    with pytest.raises(BackupInvalid, match="no manifest"):
        verify_backup(lone)
    partial = bak.with_name(bak.name + ".partial")
    shutil.copy2(bak, partial)
    with pytest.raises(BackupInvalid):
        verify_backup(partial)
    mpath = bak.with_suffix(".manifest.json")
    m = json.loads(mpath.read_text(encoding="utf-8"))
    mpath.write_text(json.dumps({**m, "status": "partial"}), encoding="utf-8")
    with pytest.raises(BackupInvalid, match="status"):
        verify_backup(bak)
    mpath.write_text(json.dumps(m), encoding="utf-8")
    with open(bak, "r+b") as fh:                                     # corrupt one byte
        fh.seek(200)
        b = fh.read(1)
        fh.seek(200)
        fh.write(bytes([b[0] ^ 0xFF]))
    with pytest.raises(BackupInvalid, match="SHA-256"):
        verify_backup(bak)


# ------------------------------------------------------------------ real v1 code on a v2 database
V1_SCRIPT = textwrap.dedent('''
    import asyncio, json, sys
    db_path = sys.argv[1]
    from app.database.db import Database, MIGRATIONS
    from app.database.repository import Repository
    from app.core.engine import OrbitalCore
    from app.market_data.models import Candle, Ticker
    from app.strategies.base import Signal
    from app.risk.engine import RiskEvent
    from app.paper_trading.broker import PaperBroker
    from app.config import Settings
    assert len(MIGRATIONS) == 1, "not the v1 code"
    out = {}
    SEG = {"return_pct": 1.0, "stats": {"trades": 0, "win_rate": 0.0, "profit_factor": None}}
    db = Database(db_path)
    out["user_version"] = db.schema_version()
    repo = Repository(db)
    s = repo.load_settings(); s.autostart = False; repo.save_settings(s)
    out["settings_roundtrip"] = repo.load_settings().autostart is False
    T = 1_700_000_000_000
    cs = [Candle("V1/USDT", "5m", T + i*300000, T + (i+1)*300000 - 1, 1.0+i, 2.0+i, 0.5+i, 1.5+i, 10.0, 15.0, "v1-test", True) for i in range(3)]
    out["candles_written"] = repo.upsert_candles(cs)
    out["candles_read"] = len(repo.get_candles("V1/USDT", "5m", 10))
    repo.upsert_ticker(Ticker("V1/USDT", 1.5, None, None, None, None, None, None, "v1-test", T, T))
    sig = Signal(symbol="V1/USDT", timeframe="5m", strategy="v1_strat", ts=T, bar_time=T - 300000, price=1.5,
                 source="v1-test", classification="BUY", score=70.0, conditions=[], indicators={},
                 explanation="v1", risk_notes=[])
    sid = repo.insert_signal(sig)
    out["signal_id"] = sid
    out["signal_dup_ignored"] = repo.insert_signal(sig) is None
    b = PaperBroker.new(s.simulation, repo, ts=T)
    pos = b.open_position("V1/USDT", "v1_strat", 1.5, T, 0.05, 1000.0, signal_id=sid)
    closed = b.close_position(pos.id, 1.6, T + 600000, "v1 test exit")
    out["position_closed"] = closed.status == "closed" and closed.realized_pnl is not None
    repo.save_account(b, T + 600000)
    b2 = PaperBroker(settings=s.simulation, store=repo)
    out["broker_restored"] = repo.load_broker(b2) and abs(b2.cash - b.cash) < 1e-9
    out["account_rows"] = db.query_one("SELECT COUNT(*) n FROM account")["n"]
    repo.insert_snapshot(T, b)
    repo.insert_risk_event(RiskEvent(ts=T, level="warning", kind="v1_kind", message="v1 risk"))
    out["backtest_id"] = repo.insert_backtest({"symbol": "V1/USDT", "timeframe": "1h", "strategy": "v1_strat",
        "params": {}, "in_sample": SEG, "out_of_sample": SEG})
    out["backtests_listed"] = repo.list_backtests(limit=1)[0]["id"] == out["backtest_id"]
    out["integrity"] = db.integrity_check()

    class FakeMarket:
        def __init__(self, settings, repo, log, on_ticker=None, on_candle_closed=None):
            self.settings, self.repo, self.log = settings, repo, log
            self.on_candle_closed = on_candle_closed
            self.tf = settings.primary_timeframe
            self.symbols = list(settings.symbols)
            import random
            rnd = random.Random(1)
            def mk(sym):
                out, price = [], 100.0
                for i in range(300):
                    o = price; c = o * (1 + rnd.gauss(0, 0.01)); h = max(o, c) * 1.002; l = min(o, c) * 0.998
                    out.append(Candle(sym, "5m", T + i*300000, T + (i+1)*300000 - 1, o, h, l, c, 100.0, 100.0*c, "v1-test", True))
                    price = c
                return out
            self.buffers = {x: mk(x) for x in self.symbols}
            self.tickers = {x: Ticker(x, b[-1].close, None, None, None, None, None, None, "v1-test", b[-1].close_time, b[-1].close_time) for x, b in self.buffers.items()}
            self.forming, self.unavailable, self.active, self.mode = {}, {}, "fake", "test"
        async def start(self):
            for bb in self.buffers.values(): self.repo.upsert_candles(bb)
        async def stop(self): pass
        async def close(self): pass
        def data_age_s(self, symbol): return 1.0
        async def get_candles(self, symbol, timeframe, limit=500): return self.buffers[symbol][-limit:]
        async def fetch_history(self, symbol, timeframe, bars): return self.buffers[symbol][-bars:]
        def status_dict(self): return {"mode": "test", "symbols": self.symbols}

    async def engine():
        core = OrbitalCore(db, market_factory=FakeMarket)
        await core.start()
        for _ in range(100):
            if core.state == "running": break
            await asyncio.sleep(0.01)
        out["engine_state"] = core.state
        sym = core.market.symbols[0]
        last = core.market.buffers[sym][-1]
        nc = Candle(sym, "5m", last.open_time + 300000, last.close_time + 300000, last.close, last.close*1.01, last.close*0.99, last.close*1.005, 100.0, 100.0, "v1-test", True)
        core.market.buffers[sym].append(nc); repo.upsert_candles([nc])
        await core.market.on_candle_closed(nc)
        out["engine_candles"] = core.counters["candles"]
        await core.stop()
        out["engine_stopped"] = core.state
    asyncio.run(engine())
    out["logs_from_v1"] = db.query_one("SELECT COUNT(*) n FROM logs WHERE category='engine'")["n"]
    out["integrity_after"] = db.integrity_check()
    out["user_version_after"] = db.schema_version()
    db.close()
    print("RESULT " + json.dumps(out))
''')


def _extract_v1(dest: Path) -> Path:
    git = shutil.which("git")
    if not git:
        pytest.fail("git is required to extract the pinned v1 code (commit %s)" % V1_COMMIT)
    tar = dest / "v1.tar"
    r = subprocess.run([git, "-c", f"safe.directory={REPO.as_posix()}", "-C", str(REPO), "archive",
                        "--format=tar", "-o", str(tar), V1_COMMIT, "backend/app"], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.fail(f"cannot extract v1 code from commit {V1_COMMIT}: {r.stderr.strip()}")
    with tarfile.open(tar) as tf:
        tf.extractall(dest / "v1", filter="data")
    return dest / "v1" / "backend"


def test_v1_code_operates_on_v2_db(tmp_path):
    v1_root = _extract_v1(tmp_path)
    assert "V2_NEW_TABLES" not in (v1_root / "app" / "database" / "db.py").read_text(encoding="utf-8")
    p = tmp_path / "data" / "orbital.db"
    p.parent.mkdir()
    make_v1_db(p)
    db = Database(p)                                   # migrate to v2 with the new code
    from app.database.repository import Repository
    from app.instruments.catalog import CATALOG_VERSION, build_catalog
    from app.fx.models import FxRate
    repo = Repository(db)
    repo.upsert_instruments(list(build_catalog()), CATALOG_VERSION)
    repo.upsert_fx_rates([FxRate("EUR", "USD", 1.07, "2026-12-15", "ECB", True, 1)])
    db.execute("INSERT INTO fx_fetch_log VALUES ('c',1,1,'ok',200,NULL)")
    db.close()
    v2_before = fp_file(p)
    v2_before = {t: v2_before[t] for t in V2_NEW_TABLES}
    script = tmp_path / "run_v1.py"
    script.write_text(V1_SCRIPT, encoding="utf-8")
    env = {"PATH": "", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", ""),
           "ORBITAL_LOG_DIR": str(tmp_path / "logs"), "ORBITAL_DATA_DIR": str(tmp_path / "data"),
           "ORBITAL_CONFIG_DIR": str(tmp_path / "noconfig"), "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": str(v1_root)}
    r = subprocess.run([sys.executable, str(script), str(p)], cwd=str(v1_root), env=env,
                       capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-3000:]
    line = next(x for x in r.stdout.splitlines() if x.startswith("RESULT "))
    out = json.loads(line[7:])
    assert out["user_version"] == LATEST_SCHEMA and out["user_version_after"] == LATEST_SCHEMA
    assert out["settings_roundtrip"] and out["candles_written"] == 3 and out["candles_read"] == 3
    assert out["signal_id"] and out["signal_dup_ignored"]
    assert out["account_rows"] == 1 and out["backtest_id"] and out["backtests_listed"]
    assert out["position_closed"] and out["broker_restored"]
    assert out["engine_state"] == "running" and out["engine_candles"] >= 1 and out["engine_stopped"] == "stopped"
    assert out["logs_from_v1"] >= 2
    assert out["integrity"] == "ok" and out["integrity_after"] == "ok"
    # v2 tables untouched by v1 code; v1 tables hold what v1 wrote
    after = fp_file(p)
    assert {t: after[t] for t in V2_NEW_TABLES} == v2_before
    c = sqlite3.connect(p)
    assert c.execute("SELECT COUNT(*) FROM candles WHERE source='v1-test' AND symbol='V1/USDT'").fetchone()[0] == 3
    assert c.execute("SELECT strategy FROM signals WHERE id=?", (out["signal_id"],)).fetchone()[0] == "v1_strat"
    assert c.execute("SELECT COUNT(*) FROM risk_events WHERE kind='v1_kind'").fetchone()[0] == 1
    assert c.execute("SELECT symbol FROM backtests WHERE id=?", (out["backtest_id"],)).fetchone()[0] == "V1/USDT"
    assert c.execute("SELECT COUNT(*) FROM trades WHERE symbol='V1/USDT'").fetchone()[0] == 2
    assert c.execute("SELECT status FROM positions WHERE symbol='V1/USDT'").fetchone()[0] == "closed"
    c.close()
