"""Data-access layer. All SQL lives here."""
from __future__ import annotations

from typing import Any

from ..config import Settings, load_default_settings
from ..market_data.models import Candle, Ticker
from ..paper_trading.broker import Fill, PaperBroker, Position
from ..risk.engine import RiskEvent
from ..strategies.base import Signal
from .db import Database, dumps, loads, now_ms

POSITION_COLS = ["symbol", "strategy", "side", "status", "qty", "entry_price", "entry_time", "entry_fee",
                 "stop_price", "take_profit", "risk_amount", "exit_price", "exit_time", "exit_fee", "exit_reason",
                 "realized_pnl", "return_pct", "r_multiple", "signal_id", "exit_signal_id"]


class Repository:
    def __init__(self, db: Database):
        self.db = db

    # ---------------------------------------------------------------- settings
    def load_settings(self) -> Settings:
        row = self.db.query_one("SELECT value FROM settings WHERE key='app'")
        if row:
            return Settings.model_validate(loads(row["value"]))
        s = load_default_settings()
        self.save_settings(s)
        return s

    def save_settings(self, s: Settings) -> None:
        self.db.execute("INSERT INTO settings (key, value, updated_at) VALUES ('app', ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                        (s.model_dump_json(), now_ms()))

    # ----------------------------------------------------------------- candles
    def upsert_candles(self, candles: list[Candle]) -> int:
        """Insert or update *closed* candles; the primary key prevents duplicates."""
        rows = [(c.symbol, c.timeframe, c.open_time, c.close_time, c.open, c.high, c.low, c.close, c.volume,
                 c.quote_volume, c.source, now_ms()) for c in candles if c.closed]
        if rows:
            self.db.executemany(
                "INSERT INTO candles (symbol,timeframe,open_time,close_time,open,high,low,close,volume,quote_volume,"
                "source,fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,timeframe,open_time) DO UPDATE "
                "SET close_time=excluded.close_time, open=excluded.open, high=excluded.high, low=excluded.low, "
                "close=excluded.close, volume=excluded.volume, quote_volume=excluded.quote_volume, "
                "source=excluded.source, fetched_at=excluded.fetched_at", rows)
        return len(rows)

    def get_candles(self, symbol: str, timeframe: str, limit: int = 500, end_time: int | None = None) -> list[Candle]:
        sql = "SELECT * FROM candles WHERE symbol=? AND timeframe=?"
        params: list[Any] = [symbol, timeframe]
        if end_time is not None:
            sql += " AND open_time <= ?"
            params.append(end_time)
        sql += " ORDER BY open_time DESC LIMIT ?"
        params.append(limit)
        rows = self.db.query(sql, params)
        return [Candle(symbol=r["symbol"], timeframe=r["timeframe"], open_time=r["open_time"],
                       close_time=r["close_time"], open=r["open"], high=r["high"], low=r["low"], close=r["close"],
                       volume=r["volume"], quote_volume=r["quote_volume"], source=r["source"], closed=True)
                for r in reversed(rows)]

    def candle_stats(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT symbol, timeframe, COUNT(*) AS bars, MIN(open_time) AS first, "
                             "MAX(open_time) AS last FROM candles GROUP BY symbol, timeframe ORDER BY symbol, timeframe")

    # ----------------------------------------------------------------- tickers
    def upsert_ticker(self, t: Ticker) -> None:
        self.db.execute(
            "INSERT INTO tickers (symbol,price,open_24h,high_24h,low_24h,change_pct,volume,quote_volume,source,ts,"
            "received_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET price=excluded.price, "
            "open_24h=excluded.open_24h, high_24h=excluded.high_24h, low_24h=excluded.low_24h, "
            "change_pct=excluded.change_pct, volume=excluded.volume, quote_volume=excluded.quote_volume, "
            "source=excluded.source, ts=excluded.ts, received_at=excluded.received_at",
            (t.symbol, t.price, t.open_24h, t.high_24h, t.low_24h, t.change_pct, t.volume, t.quote_volume, t.source,
             t.ts, t.received_at))

    # --------------------------------------------------------------- indicators
    def save_indicator_snapshot(self, symbol: str, timeframe: str, ts: int, data: dict, source: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO indicator_snapshots (symbol,timeframe,ts,data,source) "
                        "VALUES (?,?,?,?,?)", (symbol, timeframe, ts, dumps(data), source))

    # ----------------------------------------------------------------- signals
    def insert_signal(self, s: Signal) -> int | None:
        """Returns the new id, or None if this (symbol, timeframe, strategy, bar) was already recorded."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO signals (symbol,timeframe,strategy,ts,created_at,classification,score,price,source,"
            "indicators,conditions,explanation,risk_notes,status,status_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (s.symbol, s.timeframe, s.strategy, s.ts, now_ms(), s.classification, s.score, s.price, s.source,
             dumps(s.indicators), dumps(s.conditions), s.explanation, dumps(s.risk_notes), s.status, s.status_reason))
        return cur.lastrowid if cur.rowcount == 1 else None

    def update_signal_status(self, sid: int, status: str, reason: str | None) -> None:
        self.db.execute("UPDATE signals SET status=?, status_reason=? WHERE id=?", (status, reason, sid))

    def list_signals(self, limit: int = 200, symbol: str | None = None, strategy: str | None = None,
                     classification: str | None = None, before_id: int | None = None) -> list[dict[str, Any]]:
        sql, p = "SELECT * FROM signals WHERE 1=1", []
        for col, val in (("symbol", symbol), ("strategy", strategy), ("classification", classification)):
            if val:
                sql += f" AND {col}=?"
                p.append(val)
        if before_id:
            sql += " AND id < ?"
            p.append(before_id)
        sql += " ORDER BY id DESC LIMIT ?"
        p.append(limit)
        return [self._signal_row(r) for r in self.db.query(sql, p)]

    @staticmethod
    def _signal_row(r: dict[str, Any]) -> dict[str, Any]:
        for k in ("indicators", "conditions", "risk_notes"):
            r[k] = loads(r[k])
        return r

    def signal_counts(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT strategy, classification, status, COUNT(*) AS n FROM signals "
                             "GROUP BY strategy, classification, status")

    # ---------------------------------------------------------- broker store
    def save_account(self, b: PaperBroker, ts: int) -> None:
        self.db.execute(
            "INSERT INTO account (id,cash,initial_balance,realized_pnl,fees_paid,peak_equity,started_at,updated_at) "
            "VALUES (1,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET cash=excluded.cash, "
            "initial_balance=excluded.initial_balance, realized_pnl=excluded.realized_pnl, "
            "fees_paid=excluded.fees_paid, peak_equity=excluded.peak_equity, started_at=excluded.started_at, "
            "updated_at=excluded.updated_at",
            (b.cash, b.initial_balance, b.realized_pnl, b.fees_paid, b.peak_equity, b.started_at, ts or now_ms()))

    def insert_position(self, p: Position) -> int:
        vals = [getattr(p, c) for c in POSITION_COLS]
        cur = self.db.execute(f"INSERT INTO positions ({','.join(POSITION_COLS)}) VALUES "
                              f"({','.join('?' * len(POSITION_COLS))})", vals)
        return int(cur.lastrowid)

    def update_position(self, p: Position) -> None:
        self.db.execute(f"UPDATE positions SET {','.join(c + '=?' for c in POSITION_COLS)} WHERE id=?",
                        [getattr(p, c) for c in POSITION_COLS] + [p.id])

    def insert_trade(self, f: Fill) -> int:
        cur = self.db.execute(
            "INSERT INTO trades (position_id,symbol,strategy,side,qty,ref_price,fill_price,value,fee,slippage_cost,ts,"
            "reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (f.position_id, f.symbol, f.strategy, f.side, f.qty, f.ref_price, f.fill_price, f.value, f.fee,
             f.slippage_cost, f.ts, f.reason))
        return int(cur.lastrowid)

    def load_broker(self, b: PaperBroker) -> bool:
        """Restore account + open positions into ``b``. Returns False if no account exists yet."""
        acc = self.db.query_one("SELECT * FROM account WHERE id=1")
        if not acc:
            return False
        b.cash, b.initial_balance = acc["cash"], acc["initial_balance"]
        b.realized_pnl, b.fees_paid = acc["realized_pnl"], acc["fees_paid"]
        b.peak_equity, b.started_at = acc["peak_equity"], acc["started_at"]
        b.positions.clear()
        for r in self.db.query("SELECT * FROM positions WHERE status='open' AND entry_time >= ?", (b.started_at,)):
            p = Position(**{c: r[c] for c in POSITION_COLS if c not in ("side", "status")}, id=r["id"],
                         side=r["side"], status="open")
            p.last_price = p.entry_price
            b.positions[p.id] = p
        return True

    def closed_positions(self, since: int, limit: int = 1000, strategy: str | None = None) -> list[dict[str, Any]]:
        sql, p = "SELECT * FROM positions WHERE status='closed' AND entry_time >= ?", [since]
        if strategy:
            sql += " AND strategy=?"
            p.append(strategy)
        sql += " ORDER BY exit_time DESC LIMIT ?"
        p.append(limit)
        return self.db.query(sql, p)

    def list_trades(self, since: int, limit: int = 500) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM trades WHERE ts >= ? ORDER BY id DESC LIMIT ?", (since, limit))

    def archive_open_positions(self, since: int) -> None:
        self.db.execute("UPDATE positions SET status='archived' WHERE status='open' AND entry_time < ?", (since,))

    # ---------------------------------------------------------- snapshots
    def insert_snapshot(self, ts: int, b: PaperBroker) -> dict[str, Any]:
        snap = {"ts": ts, "equity": b.equity(), "cash": b.cash, "positions_value": b.positions_value(),
                "unrealized_pnl": b.unrealized_pnl(), "realized_pnl": b.realized_pnl,
                "exposure_pct": b.exposure_pct(), "drawdown_pct": b.drawdown_pct()}
        self.db.execute("INSERT OR REPLACE INTO portfolio_snapshots (ts,equity,cash,positions_value,unrealized_pnl,"
                        "realized_pnl,exposure_pct,drawdown_pct) VALUES (:ts,:equity,:cash,:positions_value,"
                        ":unrealized_pnl,:realized_pnl,:exposure_pct,:drawdown_pct)", snap)
        return snap

    def snapshots(self, since: int, limit: int = 5000) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM portfolio_snapshots WHERE ts >= ? ORDER BY ts DESC LIMIT ?", (since, limit))
        return list(reversed(rows))

    # ---------------------------------------------------------- risk events
    def insert_risk_event(self, e: RiskEvent) -> int:
        cur = self.db.execute("INSERT INTO risk_events (ts,level,kind,message,action,details) VALUES (?,?,?,?,?,?)",
                              (e.ts, e.level, e.kind, e.message, e.action, dumps(e.details)))
        e.id = int(cur.lastrowid)
        return e.id

    def risk_events(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM risk_events ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["details"] = loads(r["details"])
        return rows

    # ----------------------------------------------------------------- logs
    def logs(self, limit: int = 300, level: str | None = None, category: str | None = None,
             before_id: int | None = None) -> list[dict[str, Any]]:
        sql, p = "SELECT * FROM logs WHERE 1=1", []
        if level:
            sql += " AND level=?"
            p.append(level)
        if category:
            sql += " AND category=?"
            p.append(category)
        if before_id:
            sql += " AND id < ?"
            p.append(before_id)
        sql += " ORDER BY id DESC LIMIT ?"
        p.append(limit)
        rows = self.db.query(sql, p)
        for r in rows:
            r["details"] = loads(r["details"])
        return rows

    # ------------------------------------------------------------- backtests
    def insert_backtest(self, result: dict[str, Any]) -> int:
        cur = self.db.execute("INSERT INTO backtests (created_at,symbol,timeframe,strategy,params,result) "
                              "VALUES (?,?,?,?,?,?)", (now_ms(), result["symbol"], result["timeframe"],
                                                       result["strategy"], dumps(result["params"]), dumps(result)))
        return int(cur.lastrowid)

    def list_backtests(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id, created_at, symbol, timeframe, strategy, params, result FROM backtests "
                             "ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in rows:
            res = loads(r["result"])
            out.append({"id": r["id"], "created_at": r["created_at"], "symbol": r["symbol"],
                        "timeframe": r["timeframe"], "strategy": r["strategy"], "params": loads(r["params"]),
                        "in_sample": _bt_summary(res["in_sample"]), "out_of_sample": _bt_summary(res["out_of_sample"]),
                        "bars": res.get("bars")})
        return out

    def get_backtest(self, bid: int) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT result FROM backtests WHERE id=?", (bid,))
        return loads(r["result"]) if r else None


def _bt_summary(seg: dict[str, Any]) -> dict[str, Any]:
    return {k: seg.get(k) for k in ("return_pct", "buy_and_hold_pct", "max_drawdown_pct", "start", "end")} | {
        "trades": seg["stats"]["trades"], "win_rate": seg["stats"]["win_rate"],
        "profit_factor": seg["stats"]["profit_factor"]}
