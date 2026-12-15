"""--import-db must copy the data faithfully and leave the source files byte-identical.

Run:  desktop\\.venv-build\\Scripts\\python.exe -m pytest desktop\\tests -q
"""
import hashlib
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import orbital_desktop as od  # noqa: E402


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def target(tmp_path, monkeypatch):
    data = tmp_path / "home" / "data"
    monkeypatch.setattr(od, "DATA_DIR", data)
    monkeypatch.setattr(od, "DB_PATH", data / "orbital.db")
    return data / "orbital.db"


@pytest.fixture
def live_wal_db(tmp_path):
    """A WAL database whose latest rows exist only in the -wal file (writer still open)."""
    src = tmp_path / "src" / "orbital.db"
    src.parent.mkdir()
    con = sqlite3.connect(src)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY, symbol TEXT, pnl REAL)")
    con.executemany("INSERT INTO trades (symbol, pnl) VALUES (?, ?)", [("BTC/USDT", i * 1.5) for i in range(500)])
    con.commit()
    yield src
    con.close()


def test_import_copies_wal_content_and_leaves_source_untouched(live_wal_db, target):
    files = [Path(f"{live_wal_db}{s}") for s in od.SQLITE_SIDECARS]
    assert all(f.is_file() for f in files), "fixture must have -wal and -shm"
    before = {f.name: sha(f) for f in files}

    msg = od.import_database(live_wal_db)

    assert msg.startswith("Base de datos importada"), msg
    assert {f.name: sha(f) for f in files} == before  # byte-identical, -shm included
    con = sqlite3.connect(target)
    assert con.execute("SELECT count(*), round(sum(pnl), 2) FROM trades").fetchone() == (500, 187125.0)  # 1.5 * sum(range(500))
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()
    assert not target.with_suffix(".importing").exists()


def test_import_never_overwrites(live_wal_db, target):
    target.parent.mkdir(parents=True)
    target.write_bytes(b"existing")
    msg = od.import_database(live_wal_db)
    assert "No se ha sobrescrito nada" in msg
    assert target.read_bytes() == b"existing"


def test_import_missing_source(tmp_path, target):
    assert od.import_database(tmp_path / "nope.db").startswith("No existe")
    assert not target.exists()
