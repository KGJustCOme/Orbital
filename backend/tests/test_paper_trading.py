import pytest

from app.config import SimulationSettings
from app.database.repository import Repository
from app.paper_trading.broker import OrderRejected, PaperBroker
from app.paper_trading.metrics import max_drawdown, trade_stats

SIM = SimulationSettings(initial_balance=10_000, fee_rate=0.001, slippage_bps=10, risk_per_trade_pct=1,
                         stop_atr_multiple=2, take_profit_atr_multiple=3, min_order_value=10)


def test_entry_sizing_fees_and_slippage():
    b = PaperBroker.new(SIM)
    p = b.open_position("BTC/USDT", "s", 100.0, 1, atr=1.0, max_value=10_000)
    fill = 100.0 * 1.001
    assert p.entry_price == pytest.approx(fill)
    # risk 1% of 10k = 100 over a 2*ATR stop => qty 50, value 5005 (below allowance)
    assert p.qty == pytest.approx(50.0)
    assert p.entry_fee == pytest.approx(50 * fill * 0.001)
    assert b.cash == pytest.approx(10_000 - 50 * fill - p.entry_fee)
    assert p.stop_price == pytest.approx(fill - 2.0)
    assert p.take_profit == pytest.approx(fill + 3.0)
    assert b.fees_paid == pytest.approx(p.entry_fee)


def test_allowance_and_cash_caps():
    b = PaperBroker.new(SIM)
    p = b.open_position("A/USDT", "s", 100.0, 1, atr=0.01, max_value=2_000)
    assert p.qty * p.entry_price == pytest.approx(2_000)
    with pytest.raises(OrderRejected, match="already open"):
        b.open_position("A/USDT", "s", 100.0, 2, atr=1, max_value=2_000)
    with pytest.raises(OrderRejected, match="below minimum"):
        b.open_position("B/USDT", "s", 100.0, 2, atr=1, max_value=5)
    with pytest.raises(OrderRejected, match="ATR"):
        b.open_position("C/USDT", "s", 100.0, 2, atr=None, max_value=1000)


def test_round_trip_accounting_identity():
    b = PaperBroker.new(SIM)
    p = b.open_position("A/USDT", "s", 100.0, 1, atr=1.0, max_value=10_000)
    b.mark("A/USDT", 104.0)
    assert b.equity() == pytest.approx(b.cash + p.qty * 104.0)
    closed = b.close_position(p.id, 104.0, 2, "exit signal")
    exit_fill = 104.0 * (1 - 0.001)
    expected = p.qty * exit_fill * (1 - 0.001) - (p.qty * p.entry_price + p.entry_fee)
    assert closed.realized_pnl == pytest.approx(expected)
    assert b.cash == pytest.approx(10_000 + expected)
    assert b.equity() == pytest.approx(b.initial_balance + b.realized_pnl)
    assert closed.r_multiple == pytest.approx(expected / closed.risk_amount)
    assert len(b.fills) == 2 and b.fills[1].side == "SELL"


def test_stop_loss_gap_fills_at_open_and_stop_before_target():
    b = PaperBroker.new(SIM)
    p = b.open_position("A/USDT", "s", 100.0, 1, atr=1.0, max_value=10_000)
    # bar touches both stop and target => conservative: stop
    [c] = b.check_exits("A/USDT", 100.0, 200.0, 50.0, 2)
    assert c.exit_reason == "stop-loss"
    assert c.exit_price == pytest.approx(p.stop_price * (1 - 0.001))
    b2 = PaperBroker.new(SIM)
    p2 = b2.open_position("A/USDT", "s", 100.0, 1, atr=1.0, max_value=10_000)
    [c2] = b2.check_exits("A/USDT", 90.0, 91.0, 89.0, 2)   # gapped below the stop
    assert c2.exit_price == pytest.approx(90.0 * (1 - 0.001))
    assert c2.realized_pnl < -p2.risk_amount * 0.99


def test_take_profit_limit_fill():
    b = PaperBroker.new(SIM)
    p = b.open_position("A/USDT", "s", 100.0, 1, atr=1.0, max_value=10_000)
    [c] = b.check_exits("A/USDT", p.take_profit - 0.5, p.take_profit + 1, p.take_profit - 1, 2)
    assert c.exit_reason == "take-profit" and c.exit_price == pytest.approx(p.take_profit)
    assert c.realized_pnl > 0


def test_persistence_roundtrip(db):
    repo = Repository(db)
    b = PaperBroker.new(SIM, repo, ts=1)
    p = b.open_position("A/USDT", "s", 100.0, 5, atr=1.0, max_value=10_000)
    b2 = PaperBroker(settings=SIM, store=repo)
    assert repo.load_broker(b2)
    assert b2.cash == pytest.approx(b.cash)
    assert list(b2.positions) == [p.id]
    assert b2.positions[p.id].qty == pytest.approx(p.qty)
    b2.close_position(p.id, 101.0, 6, "exit signal")
    assert db.query_one("SELECT status FROM positions WHERE id=?", (p.id,))["status"] == "closed"
    assert db.query_one("SELECT COUNT(*) n FROM trades")["n"] == 2


def test_metrics():
    assert max_drawdown([100, 120, 90, 130, 117]) == (pytest.approx(25.0), pytest.approx(30.0))
    trades = [{"realized_pnl": 10, "return_pct": 1, "r_multiple": 1, "exit_time": 1},
              {"realized_pnl": -5, "return_pct": -0.5, "r_multiple": -0.5, "exit_time": 2},
              {"realized_pnl": -5, "return_pct": -0.5, "r_multiple": -0.5, "exit_time": 3}]
    s = trade_stats(trades)
    assert s["trades"] == 3 and s["win_rate"] == pytest.approx(100 / 3)
    assert s["profit_factor"] == pytest.approx(1.0)
    assert s["reward_risk"] == pytest.approx(2.0)
    assert s["current_consecutive_losses"] == 2 and s["max_consecutive_losses"] == 2
    assert trade_stats([])["win_rate"] is None
