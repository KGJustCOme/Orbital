"""Simulated (paper) execution engine. NO REAL ORDERS ARE EVER SENT.

Execution model (documented in documentation/SIMULATION.md):
  * Long-only spot positions, one per (symbol, strategy).
  * Market fills at the reference price moved adversely by ``slippage_bps``.
  * Taker fee ``fee_rate`` charged on the notional of every fill, in USDT.
  * Position size = equity * risk_per_trade / (ATR * stop_atr_multiple),
    capped by the risk engine's allowance and available cash (incl. fee).
  * Protective stop at entry - k*ATR and take-profit at entry + m*ATR.
    Bar-based checks assume the stop is hit first when both are inside one bar
    (conservative); a gap through the stop fills at the bar open.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Protocol

from ..config import SimulationSettings


@dataclass
class Position:
    symbol: str
    strategy: str
    qty: float
    entry_price: float
    entry_time: int
    entry_fee: float
    stop_price: float | None
    take_profit: float | None
    risk_amount: float
    signal_id: int | None = None
    id: int | None = None
    side: str = "LONG"
    status: str = "open"
    last_price: float | None = None
    exit_price: float | None = None
    exit_time: int | None = None
    exit_fee: float | None = None
    exit_reason: str | None = None
    realized_pnl: float | None = None
    return_pct: float | None = None
    r_multiple: float | None = None
    exit_signal_id: int | None = None

    @property
    def cost_basis(self) -> float:
        return self.qty * self.entry_price + self.entry_fee

    def market_value(self, price: float | None = None) -> float:
        p = price if price is not None else (self.last_price or self.entry_price)
        return self.qty * p

    def unrealized_pnl(self, price: float | None = None) -> float:
        return self.market_value(price) - self.cost_basis

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.status == "open":
            d["market_value"] = self.market_value()
            d["unrealized_pnl"] = self.unrealized_pnl()
            d["unrealized_pct"] = self.unrealized_pnl() / self.cost_basis * 100 if self.cost_basis else 0.0
        return d


@dataclass
class Fill:
    position_id: int | None
    symbol: str
    strategy: str
    side: str
    qty: float
    ref_price: float
    fill_price: float
    value: float
    fee: float
    slippage_cost: float
    ts: int
    reason: str
    id: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class BrokerStore(Protocol):
    def save_account(self, broker: "PaperBroker", ts: int) -> None: ...
    def insert_position(self, pos: Position) -> int: ...
    def update_position(self, pos: Position) -> None: ...
    def insert_trade(self, fill: Fill) -> int: ...


class OrderRejected(Exception):
    pass


@dataclass
class PaperBroker:
    settings: SimulationSettings
    store: BrokerStore | None = None
    cash: float = 0.0
    initial_balance: float = 0.0
    realized_pnl: float = 0.0
    fees_paid: float = 0.0
    peak_equity: float = 0.0
    started_at: int = 0
    positions: dict[int, Position] = field(default_factory=dict)
    closed: list[Position] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    _next_id: int = 1

    @classmethod
    def new(cls, settings: SimulationSettings, store: BrokerStore | None = None, ts: int = 0) -> "PaperBroker":
        b = cls(settings=settings, store=store, cash=settings.initial_balance,
                initial_balance=settings.initial_balance, peak_equity=settings.initial_balance, started_at=ts)
        if store:
            store.save_account(b, ts)
        return b

    # ---------------------------------------------------------------- pricing
    def _slip(self) -> float:
        return self.settings.slippage_bps / 10_000

    def buy_fill_price(self, ref: float) -> float:
        return ref * (1 + self._slip())

    def sell_fill_price(self, ref: float) -> float:
        return ref * (1 - self._slip())

    # ------------------------------------------------------------- valuation
    def positions_value(self) -> float:
        return sum(p.market_value() for p in self.positions.values())

    def unrealized_pnl(self) -> float:
        return sum(p.unrealized_pnl() for p in self.positions.values())

    def equity(self) -> float:
        return self.cash + self.positions_value()

    def exposure_pct(self) -> float:
        eq = self.equity()
        return self.positions_value() / eq * 100 if eq > 0 else 0.0

    def asset_exposure(self, symbol: str) -> float:
        return sum(p.market_value() for p in self.positions.values() if p.symbol == symbol)

    def drawdown_pct(self) -> float:
        eq = self.equity()
        self.peak_equity = max(self.peak_equity, eq)
        return (self.peak_equity - eq) / self.peak_equity * 100 if self.peak_equity > 0 else 0.0

    def mark(self, symbol: str, price: float) -> None:
        for p in self.positions.values():
            if p.symbol == symbol:
                p.last_price = price

    def open_for(self, symbol: str, strategy: str) -> Position | None:
        for p in self.positions.values():
            if p.symbol == symbol and p.strategy == strategy:
                return p
        return None

    # ------------------------------------------------------------------ sizing
    def size_order(self, ref_price: float, atr: float | None, max_value: float) -> tuple[float, float, float, float]:
        """Return (qty, fill_price, stop_price, take_profit). Raises OrderRejected."""
        s = self.settings
        if ref_price <= 0:
            raise OrderRejected("invalid reference price")
        if atr is None or atr <= 0:
            raise OrderRejected("ATR unavailable: cannot place a volatility-based stop")
        fill = self.buy_fill_price(ref_price)
        stop_dist = atr * s.stop_atr_multiple
        stop = fill - stop_dist
        if stop <= 0:
            raise OrderRejected("stop distance exceeds price")
        equity = self.equity()
        risk_amount = equity * s.risk_per_trade_pct / 100
        qty = risk_amount / stop_dist
        value = qty * fill
        cash_cap = self.cash / (1 + s.fee_rate)
        cap = min(max_value, cash_cap)
        if value > cap:
            value = cap
            qty = value / fill
        if value < s.min_order_value:
            raise OrderRejected(f"order value {value:.2f} below minimum {s.min_order_value:.2f} "
                                f"(cash {self.cash:.2f}, allowance {max_value:.2f})")
        return qty, fill, stop, fill + atr * s.take_profit_atr_multiple

    # -------------------------------------------------------------- execution
    def open_position(self, symbol: str, strategy: str, ref_price: float, ts: int, atr: float | None,
                      max_value: float, signal_id: int | None = None) -> Position:
        if self.open_for(symbol, strategy):
            raise OrderRejected(f"position already open for {symbol} / {strategy}")
        qty, fill, stop, tp = self.size_order(ref_price, atr, max_value)
        value = qty * fill
        fee = value * self.settings.fee_rate
        self.cash -= value + fee
        self.fees_paid += fee
        pos = Position(symbol=symbol, strategy=strategy, qty=qty, entry_price=fill, entry_time=ts, entry_fee=fee,
                       stop_price=stop, take_profit=tp, risk_amount=qty * (fill - stop), signal_id=signal_id,
                       last_price=ref_price)
        pos.id = self.store.insert_position(pos) if self.store else self._alloc_id()
        self.positions[pos.id] = pos
        f = Fill(pos.id, symbol, strategy, "BUY", qty, ref_price, fill, value, fee, (fill - ref_price) * qty, ts,
                 f"entry (signal #{signal_id})" if signal_id else "entry")
        self._record_fill(f, ts)
        return pos

    def close_position(self, pos_id: int, ref_price: float, ts: int, reason: str,
                       exit_signal_id: int | None = None, apply_slippage: bool = True) -> Position:
        pos = self.positions.pop(pos_id)
        fill = self.sell_fill_price(ref_price) if apply_slippage else ref_price
        value = pos.qty * fill
        fee = value * self.settings.fee_rate
        self.cash += value - fee
        self.fees_paid += fee
        pnl = value - fee - pos.cost_basis
        self.realized_pnl += pnl
        pos.status = "closed"
        pos.exit_price, pos.exit_time, pos.exit_fee, pos.exit_reason = fill, ts, fee, reason
        pos.realized_pnl = pnl
        pos.return_pct = pnl / pos.cost_basis * 100 if pos.cost_basis else 0.0
        pos.r_multiple = pnl / pos.risk_amount if pos.risk_amount else None
        pos.exit_signal_id = exit_signal_id
        pos.last_price = ref_price
        self.closed.append(pos)
        if self.store:
            self.store.update_position(pos)
        f = Fill(pos.id, pos.symbol, pos.strategy, "SELL", pos.qty, ref_price, fill, value, fee,
                 (ref_price - fill) * pos.qty, ts, reason)
        self._record_fill(f, ts)
        return pos

    def check_exits(self, symbol: str, open_: float, high: float, low: float, ts: int) -> list[Position]:
        """Evaluate stop-loss / take-profit for one price bar (or a tick: open=high=low=price)."""
        closed: list[Position] = []
        for pos in [p for p in self.positions.values() if p.symbol == symbol]:
            if pos.stop_price is not None and low <= pos.stop_price:
                ref = min(open_, pos.stop_price)   # gap through the stop fills at the open
                closed.append(self.close_position(pos.id, ref, ts, "stop-loss"))
            elif pos.take_profit is not None and high >= pos.take_profit:
                # take-profit modelled as a resting limit order: fills at the limit, no slippage
                closed.append(self.close_position(pos.id, pos.take_profit, ts, "take-profit", apply_slippage=False))
        return closed

    # -------------------------------------------------------------- internals
    def _alloc_id(self) -> int:
        i = self._next_id
        self._next_id += 1
        return i

    def _record_fill(self, f: Fill, ts: int) -> None:
        if self.store:
            f.id = self.store.insert_trade(f)
            self.store.save_account(self, ts)
        self.fills.append(f)
        if len(self.fills) > 500 and self.store:   # live mode keeps history in the DB
            del self.fills[:-500]

    def account_dict(self) -> dict:
        eq = self.equity()
        return {
            "cash": self.cash, "initial_balance": self.initial_balance, "equity": eq,
            "positions_value": self.positions_value(), "unrealized_pnl": self.unrealized_pnl(),
            "realized_pnl": self.realized_pnl, "total_pnl": eq - self.initial_balance,
            "total_return_pct": (eq / self.initial_balance - 1) * 100 if self.initial_balance else 0.0,
            "fees_paid": self.fees_paid, "peak_equity": max(self.peak_equity, eq),
            "drawdown_pct": self.drawdown_pct(), "exposure_pct": self.exposure_pct(),
            "open_positions": len(self.positions), "started_at": self.started_at, "simulated": True,
        }
