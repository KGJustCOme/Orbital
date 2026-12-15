# Strategies and indicators

## Indicators (`app/indicators/technical.py`)

| Indicator | Definition |
|---|---|
| SMA / EMA | Simple / exponential moving average (EMA seeded with the SMA of the first *n* values) |
| RSI(14) | Wilder smoothing; checked against the StockCharts reference example |
| MACD(12,26,9) | EMA12 − EMA26, signal = EMA9 of MACD, histogram = MACD − signal |
| Bollinger(20,2) | SMA ± 2 population standard deviations; %B and bandwidth |
| ATR(14) | Wilder-smoothed true range; also reported as % of price |
| ADX(14), +DI, −DI | Wilder directional movement, used for trend strength |
| ROC(10) | Momentum: % change over 10 bars |
| Volatility(20) | Std. dev. of log returns, % per bar |
| Relative volume | Volume ÷ mean of the previous 20 bars |
| Trend | Score from price vs EMA21/50/200, EMA50 slope and DI balance; ADX ≥ 20 separates trend from weak trend |
| Support / resistance | Confirmed swing pivots (3 bars each side) clustered within 0.4 % |

All indicator values at bar *i* depend only on bars 0..*i*.

## Signal output

Every evaluation produces a structured `Signal`:
`symbol, timeframe, strategy, ts (bar close), price, source, classification
(STRONG_BUY | BUY | NEUTRAL | SELL | STRONG_SELL), score, conditions[{name, met, weight, detail}],
indicators{…}, explanation, risk_notes[…]`.

**Evidence score** = 100 × (weight of satisfied conditions ÷ total weight). It shows how much
of the strategy's own checklist agrees with the signal. It is **not** a probability of profit.
A signal at or above 80 (85 for Multi-Confirmation) is classified STRONG.

Only non-neutral signals are stored. Their processing status is one of `executed`,
`rejected_risk`, `rejected`, `below_threshold`, `ignored` (position already open),
`no_position` (sell without a position) or `observed` (strategy set to observe-only).

## Initial strategies (`app/strategies/library.py`)

| Strategy | Trigger | Confirmations |
|---|---|---|
| Moving Average Crossover | EMA9 crosses EMA21 | price vs EMA200, ADX ≥ 20, MACD histogram sign, relative volume ≥ 1 |
| RSI Momentum | RSI crosses 50, or falls back below 70 (exit) | ROC sign, price vs EMA50, not overbought, volume |
| MACD Trend Analysis | MACD crosses its signal line | zero-line side, EMA200 trend, histogram expanding, ADX ≥ 18 |
| Bollinger Band Analysis | Close re-enters the bands (mean reversion) | RSI ≤ 40 / ≥ 60, no strong opposing trend, candle direction |
| Multi-indicator Confirmation | Weighted vote ≥ 70 with a ≥ 30-point margin | EMA alignment, EMA200, DI, RSI regime, MACD sign and slope, ROC, %B, volume |

Parameters for each strategy can be edited on the Strategies page. Each strategy can be
switched off, or set to *observe-only* so it records signals without paper-trading them.

## Adding a strategy

Create a module in `backend/app/strategies/`, for example `my_breakout.py`:

```python
from ..indicators.analysis import IndicatorFrame
from .base import Evaluation, SignalType, Strategy, classify, cond, register, score_conditions

@register
class DonchianBreakout(Strategy):
    id = "donchian_breakout"
    name = "Donchian Breakout"
    description = "Close above the highest high of the previous N bars."
    default_params = {"lookback": 20}

    def evaluate(self, f: IndicatorFrame) -> Evaluation:
        n = int(self.params["lookback"])
        prior_high = max(f.high[-n - 1:-1])           # only past bars: never index beyond -1
        breakout = f.close[-1] > prior_high
        if not breakout:
            return Evaluation(SignalType.NEUTRAL, 0, [], {"prior_high": prior_high}, "No breakout.")
        conds = [cond("Breakout", True, 3, f"close > {prior_high:.6g}"),
                 cond("Volume", (f.v("volume_ratio") or 0) > 1.2, 1, "relative volume > 1.2")]
        s = score_conditions(conds)
        return Evaluation(classify(1, s), s, conds, {"prior_high": prior_high}, "Range breakout.")
```

Restart ORBITAL. The module is discovered automatically, appears in the UI, gets a settings
entry, and is evaluated and paper-traded like the built-in strategies. Add a test in
`backend/tests/` that runs it through `test_no_lookahead_prefix_equivalence`.
