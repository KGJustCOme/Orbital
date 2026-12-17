"""Phase F (second mission): backup -> restore round trip, on temporary databases only.

Procedure verified here (documented in docs/PROXIMOS_PASOS.md / documentation/DESKTOP.md):
1. close ORBITAL; 2. ``verify_backup(<file>)``; 3. copy the backup file (never the -wal/-shm of the live DB)
to a NEW path or move the current database away first; 4. open it: it migrates again if needed, making
a NEW backup and never overwriting an existing one.
"""
import shutil
import sqlite3
from pathlib import Path

import pytest

from app.database.db import LATEST_SCHEMA, BackupInvalid, Database, verify_backup

from .test_migration_v2 import fp_file
from .test_migration_v3 import make_v2_db


def table_rows(path, table):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return c.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
    finally:
        c.close()


def table_rows_where(path, sql):
    c = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_restore_a_pre_migration_backup_round_trip(tmp_path):
    live = tmp_path / "live" / "orbital.db"
    live.parent.mkdir()
    make_v2_db(live)
    original = fp_file(live)

    db = Database(live)                             # migrates v2 -> latest, backing up first
    assert db.last_backup is not None
    bak = Path(db.last_backup["path"])
    assert db.schema_version() == LATEST_SCHEMA
    # the user keeps working after the migration: these rows must NOT be in the restored copy
    db.execute("INSERT INTO logs(ts, level, category, message) VALUES (1, 'info', 'test', 'after migration')")
    db.close()

    manifest = verify_backup(bak)
    assert manifest["user_version"] == 2
    bak_sha = manifest["file_sha256"]

    restored = tmp_path / "restored" / "orbital.db"
    restored.parent.mkdir()
    shutil.copyfile(bak, restored)                  # the backup file is self-contained (no -wal needed)
    assert fp_file(restored) == original                      # exactly the pre-migration data

    db2 = Database(restored)                        # migrates the restored copy again, with its own backup
    assert db2.schema_version() == LATEST_SCHEMA and db2.integrity_check() == "ok"
    assert db2.last_backup is not None
    second = Path(db2.last_backup["path"])
    db2.close()
    assert second != bak and second.parent == restored.parent / "backups"
    assert not table_rows_where(restored, "SELECT 1 FROM logs WHERE message = 'after migration'")
    assert table_rows_where(live, "SELECT 1 FROM logs WHERE message = 'after migration'")   # it IS in the live DB
    verify_backup(bak)                              # the original backup is untouched
    assert verify_backup(bak)["file_sha256"] == bak_sha


def test_a_tampered_backup_is_refused(tmp_path):
    live = tmp_path / "orbital.db"
    make_v2_db(live)
    db = Database(live)
    bak = Path(db.last_backup["path"])
    db.close()
    copy = tmp_path / "copy" / bak.name
    copy.parent.mkdir()
    shutil.copyfile(bak, copy)
    shutil.copyfile(bak.with_suffix(".manifest.json"), copy.with_suffix(".manifest.json"))
    verify_backup(copy)
    with open(copy, "r+b") as f:                    # flip one byte in the copy
        f.seek(200)
        b = f.read(1)
        f.seek(200)
        f.write(bytes([b[0] ^ 0xFF]))
    with pytest.raises(BackupInvalid):
        verify_backup(copy)
