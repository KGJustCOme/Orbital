# ORBITAL API

Base URL `http://127.0.0.1:8765`. Interactive OpenAPI docs: `/docs`. Timestamps are UTC epoch ms.

## Engine
| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Liveness + SQLite integrity check |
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
| GET | `/api/paper/closed?limit` | Closed positions + statistics |
| GET | `/api/paper/trades?limit` | Simulated fills |
| POST | `/api/paper/reset` | `{confirm: true, initial_balance?}`; closes open positions at the last price and keeps history |

## Risk & analytics
| GET | `/api/risk` | Limits, pause state, blocks, warnings, metrics, event history |
|---|---|---|
| POST | `/api/risk/pause` | `{reason}` |
| POST | `/api/risk/resume` | |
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
