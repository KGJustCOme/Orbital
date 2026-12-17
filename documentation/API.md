# ORBITAL API

Base URL `http://127.0.0.1:8765`. Interactive OpenAPI docs: `/docs`. Timestamps are UTC epoch ms.

**Errors** are always JSON `{"detail": ...}`: `400` bad input, `404` unknown resource, `409` business
rule rejected (e.g. a simulated order), `422` schema validation (`detail` is a list of `{loc, msg}`),
`502/503` market data unavailable. An unexpected error returns `500 {"detail", "error_id"}` without
any traceback; the traceback is written to `logs/orbital.log` under that `error_id`.

**Browser protection (source/dev server).** The `Host` header must be a loopback name (`421` otherwise,
anti DNS-rebinding). `POST/PUT/PATCH/DELETE` and WebSockets whose `Origin` is not loopback, or whose
`Sec-Fetch-Site` is `cross-site`, get `403`: a web page open in the browser cannot drive ORBITAL. Local
programs that send neither header (curl, scripts) are unaffected. The desktop build uses a stricter
per-session cookie instead (see DESKTOP.md).

## Engine
| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | `ok`, `version`, engine `state`, SQLite `integrity_check`, `schema_version`/`schema_expected`, market connection, FX service, `frontend_built`, `simulation_only`. No paths or settings |
| GET | `/api/status` | Engine state, counters, market/provider status, risk summary |
| POST | `/api/engine/{start\|stop\|pause\|resume\|restart}` | Lifecycle control |

## Market
| GET | `/api/market/scanner` | Per asset: live ticker (with source and ts), data age, indicator snapshot, trend, block reason |
|---|---|---|
| GET | `/api/market/candles?symbol&timeframe&limit` | OHLCV (the last bar may be `closed:false`) plus aligned indicator series and S/R levels |
| GET | `/api/market/history-stats` | Stored candle counts per symbol/timeframe |

## Strategies & signals
| GET | `/api/strategies` | Definitions, config, live simulated stats, latest evaluations |
|---|---|---|
| PUT | `/api/strategies/{id}` | `{enabled?, trade?, params?}` (unknown params → 400) |
| POST | `/api/strategies/{id}/enable-trading` | Lift a risk-engine degradation block |
| GET | `/api/signals?limit&symbol&strategy&classification&before_id` | Signal history (newest first, paginated) |

## Paper trading
| GET | `/api/paper/account` | Cash, equity, P&L, fees, drawdown, exposure (`simulated: true`) |
|---|---|---|
| GET | `/api/paper/positions` | Open simulated positions |
| GET | `/api/paper/closed?limit` | Last `limit` closed positions (exit time DESC, id DESC), `total`, and `stats` computed over **all** closed positions of the account (independent of `limit`) |
| GET | `/api/paper/trades?limit&before_id&symbol` | Simulated fills, newest first (id DESC). Next page: `before_id` = smallest id received |
| POST | `/api/paper/orders` | Manual **simulated** order, see below |
| GET | `/api/paper/orders?limit&before_id` | Manual orders (filled and rejected, with the reason), newest first |
| POST | `/api/paper/reset` | `{confirm: true, initial_balance?}`; closes open positions at the last price and keeps history |

### Manual simulated orders — `POST /api/paper/orders`

```json
{"client_order_id": "ui-3f2a...", "symbol": "BTC/USDT", "side": "BUY", "notional": 250,
 "stop_price": 40000, "take_profit": 52000}
{"client_order_id": "ui-91c0...", "symbol": "BTC/USDT", "side": "SELL", "position_id": 12}
{"client_order_id": "ui-7d11...", "symbol": "BTC/USDT", "side": "SELL", "position_id": 12, "percent": 25}
{"client_order_id": "ui-8e02...", "symbol": "BTC/USDT", "side": "SELL", "position_id": 12, "qty": 0.0105}
```

* `client_order_id` (8–64 chars `[A-Za-z0-9_-]`) is the idempotency key: resending it never executes
  twice; the stored outcome is returned with `duplicate: true` (`200` if it was filled, `409` if rejected).
* `BUY` opens a `manual` long position of `notional` USDT (fee on top). Optional `stop_price` <
  fill < `take_profit`. The same risk pre-trade checks as the strategies apply (pause, exposure,
  concentration, open-position limit, volatility).
* `SELL` sells the open position `position_id` (any strategy) — `notional`/stop/target are refused.
  Without `qty`/`percent` it closes the whole position. With `percent` (0 < p ≤ 100) or `qty`
  (> 0, finite, ≤ open quantity; never both) it sells **part** of it: the sold part becomes a new
  closed position (its share of the entry fee and risk, its own exit fee and realized P&L) and the
  open position keeps the rest at the same entry price. A quantity within 1e-9 (relative) of the
  whole is a full close. Rejected (`409`, recorded): more than the open quantity, a sale or a
  remainder worth less than `simulation.min_order_value` ("sell 100% instead").
  A filled SELL response adds `partial` (bool), `closed_position_id` and `remaining_qty`.
  `BUY` refuses `position_id`, `qty` and `percent` (`422`).
* The price is the **latest live ticker** only; if the feed is down or older than
  `market.stale_after_seconds` the order is rejected (`409`) — no price is ever invented.
* Responses: `201` filled, `409` rejected (`{"detail": reason, "order": {...}}`), `400` symbol not
  monitored, `422` invalid body. Filled and rejected orders are stored in `paper_orders` (schema v3);
  partial-sell links in `position_splits` (schema v4). `GET /api/paper/closed` rows carry
  `partial_of` (the open/parent position a part was sold from, else `null`).
* Fill + order record commit in one SQLite transaction; nothing is ever sent to an exchange.

## Risk & analytics
| GET | `/api/risk` | Limits, pause state (`manual_pause`, `automatic_pause`, `acknowledgements`), blocks, warnings, metrics, event history |
|---|---|---|
| POST | `/api/risk/pause` | `{reason}` (1–300 chars). Sets the **manual** pause. Idempotent: returns the risk state + `changed` |
| POST | `/api/risk/resume` | `{scope: "manual" \| "automatic"}` (default `manual`). Lifts only that layer; returns the risk state + `changed` |

Two independent pause layers, both persisted in `risk_state` (schema v4) and restored at startup
without ever re-enabling trading: the **manual** pause (only the user sets/lifts it) and the
**automatic** pause (drawdown or loss-streak rule). Lifting the manual pause never lifts an automatic
one. Acknowledging an automatic pause stores an acknowledgement, so the periodic rules do not pause
again immediately: the loss-streak rule re-arms on a *longer* streak (or once the streak clears),
the drawdown rule on a drawdown ≥ 1 percentage point deeper (or once it clears). Re-enabling a
degraded strategy is acknowledged the same way until it closes new trades. If the state cannot be
saved the API returns an error and nothing is reported as done; an automatic pause stays active in
memory (fail closed) and saving is retried.
| GET | `/api/analytics/portfolio?hours` | Portfolio snapshots + windowed drawdown |
| GET | `/api/analytics/strategies` | Cumulative realized P&L per strategy |
| GET | `/api/logs?limit&level&category&before_id` | Activity log |
| GET / PUT | `/api/settings` | Full validated settings (422 with field errors) |
| POST | `/api/backtests` | `{symbol, timeframe, strategy, bars, oos_fraction, params?}` |
| GET | `/api/backtests`, `/api/backtests/{id}` | Backtest history / full result |

## Instruments, sessions and FX (Phase 1, read-only, informational)
These endpoints never change engine, broker or account state. See `INSTRUMENTS.md`.

| Method | Path | Description |
|---|---|---|
| GET | `/api/instruments` | Full catalog, never filtered. Per instrument: `available`, `unavailable_reasons`; per listing: `provider`, `provider_symbol`, `license_status`, `implemented`, `verified`, `registered`, `available`, `unavailable_reasons[]` (all failing conditions), `quality{latency, delay_seconds, official, proxy_for, range_unreliable_timeframes}`, `in_use_by_v1_engine` (`true`/`false`/`null` = unknown) and `data_now{has_data, source, as_of, age_s, fresh, reason}` |
| GET | `/api/sessions/status?at` | `open` (`true`/`false`, or `null` when the schedule is unknown, e.g. CME on US holidays), reason, next open/close (epoch ms; `next_close` is `null` when it falls in an unknown period), `schedule_unknown_from`, for `CRYPTO_24_7`, `FX_24_5`, `CME_GLOBEX`, `US_EQUITY_RTH`; `at` defaults to now |
| GET | `/api/fx/rates` | Latest stored ECB reference rates (EUR base), attribution and refresh-service status (requests today, UTC day, pauses, safe mode) |
| GET | `/api/fx/convert?amount&from&to` | Informational conversion (direct, inverse or cross via EUR) with legs, rate dates and assumptions (`1 USDT = 1 USD` is always flagged). 404 when no rate exists: nothing is fabricated |

Availability rule: `implemented AND verified AND registered AND license_status == "permitted"`.
In Phase 1 no listing meets it, so every instrument reports `available: false` with its reasons.

## WebSocket `/ws`
On connect the server sends `{type:"hello", data:{status, account, tickers}}`, then pushes
`{type, ts, data}` messages:

| type | data |
|---|---|
| `status` | engine status (every 3 s and on change) |
| `account` | simulated account summary |
| `tickers` | batch of tickers (at most once per second) |
| `analysis` | indicator snapshot for a symbol after each closed candle |
| `signal` | a newly recorded signal with its processing status |
| `position` | an opened or closed simulated position |
| `portfolio` | portfolio snapshot (every 60 s) |
| `risk_event` | risk warning, pause, resume or block |
| `log` | activity log entry |
