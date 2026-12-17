"""Schema v3 (paper_orders): strictly additive, backed up first, idempotent, and applied to a
temporary copy of a v2 database without changing a single existing row."""
import json
import sqlite3
from pathlib import Path

from app.database.db import (LATEST_SCHEMA, MIGRATIONS, V3_NEW_INDEXES, V3_NEW_TABLES, V4_NEW_TABLES, Database,
                             verify_backup)

from .test_migration_v2 import fp_file, make_v1_db


def make_v2_db(path: Path) -> None:
    """A populated schema-v2 database (v1 content + v2 tables), WAL content not checkpointed."""
    make_v1_db(path)
    c = sqlite3.connect(path)
    c.executescript(MIGRATIONS[1])
    c.execute("PRAGMA user_version=2")
    c.execute("INSERT INTO fx_fetch_log VALUES ('cycle',1,1,'ok',200,NULL)")
    c.execute("INSERT INTO fx_reference_rates VALUES ('EUR','USD','2026-12-15','ECB',1.07,1,1)")
    c.commit()
    c.close()


def test_v3_text_is_create_only():
    sql = MIGRATIONS[2].upper()
    assert "AUTOINCREMENT" not in sql and "ALTER" not in sql and "DROP" not in sql and "DELETE" not in sql
    assert LATEST_SCHEMA >= 3


def test_v2_to_v3_preserves_everything_and_backs_up_first(tmp_path):
    p = tmp_path / "orbital.db"
    make_v2_db(p)
    before = fp_file(p)
    db = Database(p)
    assert db.schema_version() == LATEST_SCHEMA and db.integrity_check() == "ok"
    assert db.last_backup is not None
    db.close()
    after = fp_file(p)
    for t, fp in before.items():
        assert after[t] == fp, t                          # every pre-existing table byte-identical
    assert set(after) - set(before) == set(V3_NEW_TABLES) | set(V4_NEW_TABLES)
    c = sqlite3.connect(p)
    idx = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert set(V3_NEW_INDEXES) <= idx
    c.close()
    # the backup is a verified, restorable copy of the v2 database
    bak = Path(db.last_backup["path"])
    man = json.loads(bak.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    assert man["status"] == "verified" and man["user_version"] == 2
    verify_backup(bak)
    assert fp_file(bak) == before
    # idempotent: reopening neither migrates nor backs up again
    n_backups = len(list((tmp_path / "backups").iterdir()))
    db2 = Database(p)
    assert db2.migrate() == LATEST_SCHEMA and db2.last_backup is None
    db2.close()
    assert len(list((tmp_path / "backups").iterdir())) == n_backups


def test_paper_orders_constraints(tmp_path):
    db = Database(tmp_path / "o.db")
    ins = ("INSERT INTO paper_orders (client_order_id, created_at, symbol, side, status, reason, request) "
           "VALUES (?, 1, 'BTC/USDT', ?, ?, 'r', '{}')")
    db.execute(ins, ("k1", "BUY", "filled"))
    for args in (("k1", "BUY", "filled"), ("k2", "SHORT", "filled"), ("k3", "BUY", "pending")):
        try:
            db.execute(ins, args)
        except sqlite3.IntegrityError:
            continue
        raise AssertionError(f"constraint not enforced for {args}")
    db.close()
