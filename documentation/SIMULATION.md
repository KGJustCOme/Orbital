# Simulation model, assumptions and limitations

ORBITAL never sends orders. This document describes exactly how simulated fills are
produced, so that results can be interpreted correctly.

## Execution assumptions (defaults are editable in Settings → Simulation)

| Item | Model | Default |
|---|---|---|
| Instrument | Spot, **long-only**, one position per (asset, strategy) | |
| Entry | Market order at the latest live price, or the signal bar's close if the price is stale; moved **adversely** by slippage | 5 bps |
| Fees | Taker fee on the notional of every fill, in USDT | 0.10 % |
| Position size | `equity × risk_per_trade ÷ (stop_atr_multiple × ATR)`, capped by risk allowance and cash (incl. fee) | 1 % risk, 2×ATR |
| Stop-loss | `entry − 2×ATR`; filled at the stop (or the bar open if price gapped through), with slippage | |
| Take-profit | `entry + 3×ATR`; modelled as a resting limit order, filled at the limit, no slippage | |
| Exit signal | SELL / STRONG_SELL closes that strategy's position at market | |
| Stop vs target in the same bar | **Stop assumed first** (conservative) | |
| Minimum order | Orders below this notional are rejected | 10 USDT |

Live mode checks stops and targets on every streamed price update. Backtests check them
against each bar's high and low.

## Backtests

* A signal is computed at the **close** of bar *t* using bars 0..*t* only. The fill happens at
  the **open** of bar *t+1*.
* Indicator series are causal, and the test-suite proves that slicing equals recomputation.
  Support/resistance is recomputed on each prefix.
* The data is split chronologically into **in-sample** and **out-of-sample** segments (default 70/30).
  Each is simulated from a fresh balance; the out-of-sample run only reads earlier bars to warm up indicators.
* A buy-and-hold return is shown for each segment as a benchmark.
* Strategy parameters are not optimised automatically. When you tune parameters, judge them on
  the out-of-sample segment and on several assets and timeframes, not on one historical period.

## Known limitations

* **No order book**: fills assume enough liquidity at the reference price plus a fixed slippage.
  Real slippage grows with order size and during volatile periods.
* **No latency or partial fills** and no rejected orders from an exchange.
* **Stale-price fallback**: if the live price is older than 30 s, the signal bar's close is used.
* **Bar-level stops in backtests**: the path inside a bar is unknown, so the stop-first assumption is pessimistic for winners.
* **Spot only**: no shorting, leverage, funding or borrowing costs.
* **Fees are flat**: no maker/taker tiers, BNB discounts or withdrawal costs.
* **Survivorship**: only currently listed assets can be fetched.
* **Evidence scores are not probabilities.** They are the weighted share of a strategy's
  conditions that are satisfied, and they are not calibrated against outcomes.
* Small samples: win rates and profit factors over few trades are statistically unreliable.

Simulated performance is not real financial profit and does not predict future results.
