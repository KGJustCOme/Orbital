"""Phase G — calculation audit with small, hand-checkable numbers.

Every expected value below is computed by hand in the comment next to it.
Settings: fee 0.1 % per side, slippage 0 bps unless stated, initial balance 1 000 USDT.
"""
import math

import pytest

from app.config import SimulationSettings
from app.paper_trading.broker import PaperBroker
from app.paper_trading.metrics import drawdown_series, json_safe, max_drawdown, trade_stats

NOSLIP = SimulationSettings(initial_balance=1_000, fee_rate=0.001, slippage_bps=0, min_order_value=1)
SLIP = SimulationSettings(initial_balance=1_000, fee_rate=0.001, slippage_bps=100, min_order_value=1)   # 1 %


def test_buy_mark_sell_known_numbers():
    b = PaperBroker.new(NOSLIP)
    p = b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    # qty = 100/10 = 10 ; fee = 0.10 ; cash = 1000 - 100 - 0.10 = 899.90
    assert p.qty == pytest.approx(10.0) and p.entry_fee == pytest.approx(0.10)
    assert b.cash == pytest.approx(899.90)
    b.mark("X/USDT", 12.0, ts=2)
    # value = 120 ; unrealized = 120 - (100 + 0.10) = 19.90 ; equity = 899.90 + 120 = 1019.90
    assert b.positions_value() == pytest.approx(120.0)
    assert b.unrealized_pnl() == pytest.approx(19.90)
    acc = b.account_dict()
    assert acc["equity"] == pytest.approx(1019.90)
    assert acc["total_pnl"] == pytest.approx(19.90)
    assert acc["total_return_pct"] == pytest.approx(1.99)            # 19.90 / 1000 * 100
    assert acc["exposure_pct"] == pytest.approx(120 / 1019.90 * 100)
    assert acc["realized_pnl"] == 0.0                                  # nothing closed yet
    closed = b.close_position(p.id, 12.0, 3, "manual close")
    # exit value 120, exit fee 0.12 ; realized = 120 - 0.12 - 100.10 = 19.78
    assert closed.realized_pnl == pytest.approx(19.78)
    assert closed.return_pct == pytest.approx(19.78 / 100.10 * 100)
    assert b.cash == pytest.approx(1019.78)
    assert b.fees_paid == pytest.approx(0.22)
    acc = b.account_dict()
    assert acc["realized_pnl"] == pytest.approx(19.78) and acc["unrealized_pnl"] == 0
    assert acc["equity"] == pytest.approx(acc["initial_balance"] + acc["realized_pnl"])


def test_slippage_is_in_the_fill_price_and_not_charged_twice():
    b = PaperBroker.new(SLIP)
    p = b.open_manual_position("X/USDT", 100.0, 1, notional=101.0, max_value=1_000)
    # fill = 100 * 1.01 = 101 ; qty = 101/101 = 1 ; fee = 0.101 ; slippage cost reported = (101-100)*1 = 1
    assert p.entry_price == pytest.approx(101.0) and p.qty == pytest.approx(1.0)
    buy = b.fills[-1]
    assert buy.slippage_cost == pytest.approx(1.0) and buy.fee == pytest.approx(0.101)
    assert b.cash == pytest.approx(1_000 - 101 - 0.101)              # slippage NOT deducted again
    c = b.close_position(p.id, 100.0, 2, "manual close")
    # sell fill = 99 ; fee = 0.099 ; realized = 99 - 0.099 - (101 + 0.101) = -2.2
    assert c.exit_price == pytest.approx(99.0)
    assert c.realized_pnl == pytest.approx(-2.2)
    assert b.cash == pytest.approx(1_000 - 2.2)
    # the round-trip loss is exactly 2 slippages (1 + 1) + 2 fees (0.101 + 0.099)
    assert sum(f.slippage_cost for f in b.fills) + b.fees_paid == pytest.approx(2.2)


def test_stale_position_is_valued_at_entry_until_marked():
    b = PaperBroker.new(NOSLIP)
    p = b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    p.last_price, p.last_price_at = None, None        # what a restart looks like before the first tick
    assert p.market_value() == pytest.approx(100.0)   # entry price, flagged as stale
    assert p.to_dict()["price_stale"] is True
    assert b.account_dict()["stale_positions"] == 1


def stats_rows(pnls, exit_times=None):
    exit_times = exit_times or list(range(1, len(pnls) + 1))
    return [{"realized_pnl": x, "return_pct": x, "r_multiple": x / 10, "entry_fee": 0.1, "exit_fee": 0.1,
             "exit_time": t} for x, t in zip(pnls, exit_times)]


def test_trade_stats_known_numbers():
    s = trade_stats(stats_rows([10, -5, 20, -5, -5]))
    assert (s["trades"], s["wins"], s["losses"]) == (5, 2, 3)
    assert s["win_rate"] == pytest.approx(40.0)            # 2 / 5
    assert s["total_pnl"] == pytest.approx(15.0)
    assert s["gross_profit"] == 30 and s["gross_loss"] == 15
    assert s["profit_factor"] == pytest.approx(2.0)        # 30 / 15
    assert s["avg_win"] == pytest.approx(15.0) and s["avg_loss"] == pytest.approx(5.0)
    assert s["reward_risk"] == pytest.approx(3.0)          # 15 / 5
    assert s["expectancy"] == pytest.approx(3.0)           # 15 / 5 trades
    assert s["avg_r"] == pytest.approx(0.3)
    assert s["max_consecutive_losses"] == 2 and s["current_consecutive_losses"] == 2
    assert s["fees"] == pytest.approx(1.0)                 # 5 * (0.1 + 0.1)


def test_trade_stats_edge_cases():
    empty = trade_stats([])
    assert empty["trades"] == 0 and empty["win_rate"] is None and empty["expectancy"] is None
    all_wins = trade_stats(stats_rows([1, 2]))
    assert math.isinf(all_wins["profit_factor"]) and json_safe(all_wins)["profit_factor"] == "inf"
    assert all_wins["reward_risk"] is None and all_wins["avg_loss"] is None
    # a break-even trade (0.00 after fees) counts as NOT a win: the win rate is never inflated
    be = trade_stats(stats_rows([0.0, 5.0]))
    assert be["wins"] == 1 and be["losses"] == 1 and be["win_rate"] == pytest.approx(50.0)
    # open positions carry no realized_pnl and are excluded from the win rate
    mixed = stats_rows([5.0]) + [{"realized_pnl": None, "exit_time": None}]
    assert trade_stats(mixed)["trades"] == 1
    # streaks follow exit time, not row order
    s = trade_stats(stats_rows([-1, 5, -1], exit_times=[3, 1, 2]))
    assert s["current_consecutive_losses"] == 2 and s["max_consecutive_losses"] == 2


def test_drawdown_known_numbers():
    curve = [100, 120, 90, 110, 60, 130]
    pct, abs_ = max_drawdown(curve)
    assert abs_ == pytest.approx(60) and pct == pytest.approx(50.0)   # 120 -> 60
    assert drawdown_series(curve) == pytest.approx([0, 0, 25.0, 100 * 10 / 120, 50.0, 0])
    assert max_drawdown([]) == (0.0, 0.0)


def test_drawdown_pct_uses_peak_equity():
    b = PaperBroker.new(NOSLIP)
    p = b.open_manual_position("X/USDT", 10.0, 1, notional=500.0, max_value=1_000)   # cash 499.5
    b.mark("X/USDT", 12.0, 2)          # equity 499.5 + 600 = 1099.5 -> new peak
    assert b.drawdown_pct() == pytest.approx(0.0) and b.peak_equity == pytest.approx(1099.5)
    b.mark("X/USDT", 9.0, 3)           # equity 499.5 + 450 = 949.5 ; dd = 150 / 1099.5
    assert b.drawdown_pct() == pytest.approx(150 / 1099.5 * 100)
    assert p.unrealized_pnl() == pytest.approx(450 - 500.5)


def test_reading_drawdown_does_not_change_state():
    b = PaperBroker.new(NOSLIP)
    b.cash = 1_200                                       # equity above the peak without a mark/fill
    assert b.drawdown_pct() == pytest.approx(0.0)
    assert b.peak_equity == pytest.approx(1_000)          # reading did not move the peak
    assert b.account_dict()["peak_equity"] == pytest.approx(1_200)   # reported peak includes current equity
    b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    assert b.peak_equity == pytest.approx(1_199.9)        # a fill advances the stored peak (1200 - 0.10 fee)
