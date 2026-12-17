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

    def atomic(self):
        """Nested-safe transaction (see Database.atomic); used by the broker for each fill."""
        return self.db.atomic()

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
        sql = ("SELECT positions.*, s.parent_id AS partial_of FROM positions "
               "LEFT JOIN position_splits s ON s.child_id = positions.id "
               "WHERE status='closed' AND entry_time >= ?")
        p: list[Any] = [since]
        if strategy:
            sql += " AND strategy=?"
            p.append(strategy)
        sql += " ORDER BY exit_time DESC, positions.id DESC LIMIT ?"
        p.append(limit)
        return self.db.query(sql, p)

    def closed_stats_rows(self, since: int, strategy: str | None = None) -> list[dict[str, Any]]:
        """Every closed position of the account (only the columns trade_stats needs). Metrics must
        never depend on how many rows a page happens to show."""
        # root_id: the position a partial-sell part was split from (itself for ordinary rows)
        sql = ("SELECT positions.id, strategy, realized_pnl, return_pct, r_multiple, entry_fee, exit_fee, exit_time, "
               "COALESCE(s.parent_id, positions.id) AS root_id FROM positions "
               "LEFT JOIN position_splits s ON s.child_id = positions.id "
               "WHERE status='closed' AND entry_time >= ?")
        p: list[Any] = [since]
        if strategy:
            sql += " AND strategy=?"
            p.append(strategy)
        return self.db.query(sql + " ORDER BY exit_time DESC, positions.id DESC", p)

    def closed_fingerprint(self, since: int) -> tuple:
        """Cheap summary that changes whenever the set of closed positions (or a result) changes."""
        r = self.db.query("SELECT COUNT(*) AS n, MAX(id) AS mx, MAX(exit_time) AS mt, TOTAL(realized_pnl) AS pnl "
                          "FROM positions WHERE status='closed' AND entry_time >= ?", [since])[0]
        return (since, r["n"], r["mx"], r["mt"], r["pnl"])

    def list_trades(self, since: int, limit: int = 500, before_id: int | None = None,
                    symbol: str | None = None) -> list[dict[str, Any]]:
        sql, p = "SELECT * FROM trades WHERE ts >= ?", [since]
        if before_id:
            sql += " AND id < ?"
            p.append(before_id)
        if symbol:
            sql += " AND symbol = ?"
            p.append(symbol)
        sql += " ORDER BY id DESC LIMIT ?"
        p.append(limit)
        return self.db.query(sql, p)

    def archive_open_positions(self, since: int) -> None:
        self.db.execute("UPDATE positions SET status='archived' WHERE status='open' AND entry_time < ?", (since,))

    # ---------------------------------------------------------- manual paper orders (schema v3)
    def insert_position_split(self, child_id: int, parent_id: int, ts: int, qty: float,
                              client_order_id: str | None = None) -> None:
        self.db.execute("INSERT INTO position_splits (child_id, parent_id, created_at, qty, client_order_id) "
                        "VALUES (?,?,?,?,?)", (child_id, parent_id, ts, qty, client_order_id))

    def split_for_order(self, client_order_id: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM position_splits WHERE client_order_id=?", (client_order_id,))

    def splits_of(self, parent_id: int) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM position_splits WHERE parent_id=? ORDER BY child_id", (parent_id,))

    def get_paper_order(self, client_order_id: str) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM paper_orders WHERE client_order_id=?", (client_order_id,))
        if r:
            r["request"] = loads(r["request"])
        return r

    def insert_paper_order(self, o: dict[str, Any]) -> int:
        cur = self.db.execute(
            "INSERT INTO paper_orders (client_order_id, created_at, symbol, side, notional, position_id, ref_price, "
            "price_source, price_ts, status, reason, request) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (o["client_order_id"], o["created_at"], o["symbol"], o["side"], o.get("notional"), o.get("position_id"),
             o.get("ref_price"), o.get("price_source"), o.get("price_ts"), o["status"], o["reason"],
             dumps(o["request"])))
        return int(cur.lastrowid)

    def list_paper_orders(self, limit: int = 200, before_id: int | None = None) -> list[dict[str, Any]]:
        sql, p = "SELECT * FROM paper_orders", []
        if before_id:
            sql += " WHERE id < ?"
            p.append(before_id)
        sql += " ORDER BY id DESC LIMIT ?"
        p.append(limit)
        rows = self.db.query(sql, p)
        for r in rows:
            r["request"] = loads(r["request"])
        return rows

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

    def load_risk_state(self) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM risk_state WHERE id=1")
        if not r:
            return None
        manual = {"reason": r["manual_reason"], "at": r["manual_paused_at"]} if r["manual_paused"] else None
        auto_extra = loads(r["acknowledgements"]) or {}
        auto = ({"kind": r["auto_kind"], "reason": r["auto_reason"], "at": r["auto_paused_at"],
                 "value": auto_extra.pop("__auto_value", None)} if r["auto_paused"] else None)
        auto_extra.pop("__auto_value", None)
        return {"manual_pause": manual, "auto_pause": auto, "acks": auto_extra,
                "disabled_strategies": loads(r["disabled_strategies"]) or {}, "updated_at": r["updated_at"]}

    def save_risk_state(self, st: dict[str, Any], ts: int) -> None:
        m, a = st.get("manual_pause"), st.get("auto_pause")
        acks = dict(st.get("acks") or {})
        if a and a.get("value") is not None:
            acks["__auto_value"] = a["value"]     # trigger value of the automatic pause (for its acknowledgement)
        self.db.execute(
            "INSERT INTO risk_state (id, manual_paused, manual_reason, manual_paused_at, auto_paused, auto_kind, "
            "auto_reason, auto_paused_at, acknowledgements, disabled_strategies, updated_at) "
            "VALUES (1,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET manual_paused=excluded.manual_paused, "
            "manual_reason=excluded.manual_reason, manual_paused_at=excluded.manual_paused_at, "
            "auto_paused=excluded.auto_paused, auto_kind=excluded.auto_kind, auto_reason=excluded.auto_reason, "
            "auto_paused_at=excluded.auto_paused_at, acknowledgements=excluded.acknowledgements, "
            "disabled_strategies=excluded.disabled_strategies, updated_at=excluded.updated_at",
            (1 if m else 0, m and m["reason"], m and m["at"], 1 if a else 0, a and a["kind"], a and a["reason"],
             a and a["at"], dumps(acks), dumps(st.get("disabled_strategies") or {}), ts))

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


    # ================================================================ v2 (Phase 1) — additive
    # ---------------------------------------------------------------- instruments
    def upsert_instruments(self, instruments: list[Any], catalog_version: int) -> int:
        ts = now_ms()
        rows = [(i.id, i.name, i.asset_class.value, i.underlying, i.quote_ccy, i.session_id, dumps(i.to_dict()),
                 catalog_version, ts) for i in instruments]
        if rows:
            self.db.executemany(
                "INSERT INTO instruments (id,name,asset_class,underlying,quote_ccy,session_id,spec,catalog_version,"
                "updated_at) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
                "asset_class=excluded.asset_class, underlying=excluded.underlying, quote_ccy=excluded.quote_ccy, "
                "session_id=excluded.session_id, spec=excluded.spec, catalog_version=excluded.catalog_version, "
                "updated_at=excluded.updated_at", rows)
        return len(rows)

    def list_instrument_rows(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM instruments ORDER BY id")
        for r in rows:
            r["spec"] = loads(r["spec"])
        return rows

    # ---------------------------------------------------------------- market bars / quotes / gaps
    def upsert_market_bars(self, bars: list[Any]) -> int:
        rows = [(b.instrument_id, b.provider, b.provider_symbol, b.timeframe, b.open_time, b.close_time, b.open,
                 b.high, b.low, b.close, b.volume, b.volume_kind, b.currency, b.latency.value, b.delay_seconds,
                 dumps(sorted(b.quality_flags)), b.received_at) for b in bars]
        if rows:
            self.db.executemany(
                "INSERT INTO market_bars (instrument_id,provider,provider_symbol,timeframe,open_time,close_time,open,"
                "high,low,close,volume,volume_kind,currency,latency,delay_seconds,quality_flags,received_at) VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(instrument_id,provider,timeframe,open_time) DO UPDATE "
                "SET provider_symbol=excluded.provider_symbol, close_time=excluded.close_time, open=excluded.open, "
                "high=excluded.high, low=excluded.low, close=excluded.close, volume=excluded.volume, "
                "volume_kind=excluded.volume_kind, currency=excluded.currency, latency=excluded.latency, "
                "delay_seconds=excluded.delay_seconds, quality_flags=excluded.quality_flags, "
                "received_at=excluded.received_at", rows)
        return len(rows)

    def get_market_bars(self, instrument_id: str, provider: str, timeframe: str,
                        limit: int = 500) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM market_bars WHERE instrument_id=? AND provider=? AND timeframe=? "
                             "ORDER BY open_time DESC LIMIT ?", (instrument_id, provider, timeframe, limit))
        for r in rows:
            r["quality_flags"] = loads(r["quality_flags"])
        return rows[::-1]

    def upsert_market_quote(self, q: Any) -> None:
        self.db.execute(
            "INSERT INTO market_quotes (instrument_id,provider,provider_symbol,price,bid,ask,ts,received_at,currency,"
            "latency,delay_seconds,quality_flags) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(instrument_id,provider) "
            "DO UPDATE SET provider_symbol=excluded.provider_symbol, price=excluded.price, bid=excluded.bid, "
            "ask=excluded.ask, ts=excluded.ts, received_at=excluded.received_at, currency=excluded.currency, "
            "latency=excluded.latency, delay_seconds=excluded.delay_seconds, quality_flags=excluded.quality_flags",
            (q.instrument_id, q.provider, q.provider_symbol, q.price, q.bid, q.ask, q.ts, q.received_at, q.currency,
             q.latency.value, q.delay_seconds, dumps(sorted(q.quality_flags))))

    def record_gaps(self, instrument_id: str, provider: str, timeframe: str, gaps: list[Any]) -> int:
        ts = now_ms()
        rows = [(instrument_id, provider, timeframe, g.gap_start, g.gap_end, g.kind, g.absent_bars,
                 g.expected_bars, dumps({"holidays": list(g.holidays), "calendar_covered": g.calendar_covered,
                        "unknown_bars": g.unknown_bars}), ts)
                for g in gaps]
        if rows:
            self.db.executemany(
                "INSERT INTO market_data_gaps (instrument_id,provider,timeframe,gap_start,gap_end,kind,absent_bars,"
                "expected_bars,details,detected_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(instrument_id,provider,timeframe,gap_start) DO UPDATE SET gap_end=excluded.gap_end, "
                "kind=excluded.kind, absent_bars=excluded.absent_bars, expected_bars=excluded.expected_bars, "
                "details=excluded.details, detected_at=excluded.detected_at", rows)
        return len(rows)

    def list_gaps(self, instrument_id: str, provider: str, timeframe: str) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM market_data_gaps WHERE instrument_id=? AND provider=? AND timeframe=? "
                             "ORDER BY gap_start", (instrument_id, provider, timeframe))
        for r in rows:
            r["details"] = loads(r["details"])
        return rows

    # ---------------------------------------------------------------- fx reference rates
    def upsert_fx_rates(self, rates: list[Any]) -> int:
        rows = [(r.base, r.quote, r.rate_date, r.source, r.rate, int(r.official), r.fetched_at) for r in rates]
        if rows:
            self.db.executemany(
                "INSERT INTO fx_reference_rates (base,quote,rate_date,source,rate,official,fetched_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(base,quote,rate_date,source) DO UPDATE SET rate=excluded.rate, "
                "official=excluded.official, fetched_at=excluded.fetched_at", rows)
        return len(rows)

    def latest_fx_rates(self, source: str) -> list[dict[str, Any]]:
        """Latest stored rate per pair (the last valid value is always kept)."""
        return self.db.query(
            "SELECT r.* FROM fx_reference_rates r JOIN (SELECT base, quote, MAX(rate_date) d FROM fx_reference_rates "
            "WHERE source=? GROUP BY base, quote) m ON r.base=m.base AND r.quote=m.quote AND r.rate_date=m.d "
            "WHERE r.source=? ORDER BY r.quote", (source, source))

    # ---------------------------------------------------------------- fx fetch log (persistent limits)
    @staticmethod
    def _fx_log_stats(conn: Any, day_start: int, day_end: int) -> dict[str, Any]:
        q = conn.execute
        today = q("SELECT COUNT(*) FROM fx_fetch_log WHERE attempted_at >= ? AND attempted_at < ?",
                  (day_start, day_end)).fetchone()[0]
        max_at = q("SELECT MAX(attempted_at) FROM fx_fetch_log").fetchone()[0]
        bad = q("SELECT COUNT(*) FROM fx_fetch_log WHERE outcome NOT IN ('pending','ok','error','timeout')"
                ).fetchone()[0]
        last = q("SELECT cycle_id FROM fx_fetch_log ORDER BY attempted_at DESC, attempt DESC LIMIT 1").fetchone()
        stats: dict[str, Any] = {"today": int(today), "max_attempted_at": max_at, "unknown_outcomes": int(bad),
                                 "last_cycle_id": None, "last_cycle_ok": None, "last_cycle_at": None,
                                 "last_cycle_attempts": 0}
        if last:
            rows = q("SELECT outcome, attempted_at FROM fx_fetch_log WHERE cycle_id=?", (last[0],)).fetchall()
            stats.update(last_cycle_id=last[0], last_cycle_ok=any(r[0] == "ok" for r in rows),
                         last_cycle_at=max(r[1] for r in rows), last_cycle_attempts=len(rows))
        return stats

    def fx_log_stats(self, day_start: int, day_end: int) -> dict[str, Any]:
        with self.db._lock:
            return self._fx_log_stats(self.db._conn, day_start, day_end)

    def fx_reserve_attempt(self, cycle_id: str, attempt: int, now: int, day_start: int, day_end: int,
                           decide: Any) -> tuple[bool, str | None]:
        """Atomically (BEGIN IMMEDIATE): read the limits, let ``decide(stats)`` judge, and record the
        attempt as 'pending' BEFORE any request is sent. ``decide`` may raise to abort (rolled back)."""
        with self.db.transaction() as conn:
            ok, reason = decide(self._fx_log_stats(conn, day_start, day_end))
            if ok:
                conn.execute("INSERT INTO fx_fetch_log (cycle_id, attempt, attempted_at, outcome) "
                             "VALUES (?,?,?,'pending')", (cycle_id, attempt, now))
            return ok, reason

    def fx_finish_attempt(self, cycle_id: str, attempt: int, outcome: str, http_status: int | None,
                          error: str | None) -> None:
        cur = self.db.execute("UPDATE fx_fetch_log SET outcome=?, http_status=?, error=? WHERE cycle_id=? AND "
                              "attempt=? AND outcome='pending'", (outcome, http_status, error, cycle_id, attempt))
        if cur.rowcount != 1:
            raise RuntimeError("fx fetch-log row not found")

    def fx_fetch_log(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM fx_fetch_log ORDER BY attempted_at DESC, attempt DESC LIMIT ?", (limit,))

def _bt_summary(seg: dict[str, Any]) -> dict[str, Any]:
    return {k: seg.get(k) for k in ("return_pct", "buy_and_hold_pct", "max_drawdown_pct", "start", "end")} | {
        "trades": seg["stats"]["trades"], "win_rate": seg["stats"]["win_rate"],
        "profit_factor": seg["stats"]["profit_factor"]}
