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

## Manual simulated orders

Besides the strategies, the Portfolio page can place manual **simulated** orders
(`POST /api/paper/orders`). They use the same model: reference = latest live price, fill = reference ±
slippage, fee on the notional, one open position per (symbol, `manual`). A manual position without a
stop counts its whole value as `risk_amount`, so its "R multiple" equals its return on value. Manual
positions are subject to the same pre-trade risk checks and count in every statistic.

**Partial sells.** A SELL may sell a percentage or a quantity of any open position. The sold part is
split off as a new *closed* position row (same entry price; its pro-rata share of the entry fee and
`risk_amount`; its own exit fee and realized P&L) linked to the open one in `position_splits`; the open
row keeps the remaining quantity, entry fee and risk. Each fee is charged once; existing rows are never
rewritten, so the history stays auditable. Selling a position in several parts at one price gives
exactly the same totals as one full sale (tested). Quantities use the asset's own float precision —
no fixed number of decimals is assumed. In the statistics each sold part counts as one closed trade
(win rate, profit factor…); the **risk rules** (loss streak, strategy degradation) instead merge the
parts per position, so selling one losing position in five pieces is one loss, not five.

## Accounting identities and metric definitions

* `equity = cash + Σ qty × last_price` (open positions).
* `realized_pnl` of a position = exit value − exit fee − (entry value + entry fee). Slippage is inside
  the fill prices; `slippage_cost` on each fill is informational and is **not** deducted a second time.
* `unrealized_pnl` = market value − (entry value + entry fee).
* Always: `equity = initial_balance + realized_pnl + unrealized_pnl` (tested).
* `total_return_pct = (equity / initial_balance − 1) × 100`; per-trade `return_pct` is on the cost basis.
* **Win rate** = winning **closed** positions ÷ closed positions. Open positions are excluded; a
  break-even trade (P&L ≤ 0 after fees) is not a win. Statistics always cover every closed position of
  the current account, never just the page displayed.
* Profit factor = gross profit ÷ gross loss (`inf` with no losses); reward/risk = average win ÷ average
  loss; expectancy = total realized P&L ÷ closed trades.
* After a restart, open positions are valued at their entry price until the first live price arrives;
  they are flagged `price_stale` (and `stale_positions` on the account) so the UI shows the value as
  provisional.
* Every fill (position row + trade row + account row) is one SQLite transaction; if it fails, the
  database and the in-memory account are both left exactly as before.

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
