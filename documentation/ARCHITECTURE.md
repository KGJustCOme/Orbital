# ORBITAL Architecture

## Overview

```
 Binance (WS + REST) ─┐                          ┌──────────── Browser UI (React/TS)
 OKX (REST, failover) ┼─► MarketDataService ──►  │  REST /api/*      WebSocket /ws
                      │   validate · gap-repair  │       ▲                 ▲
                      │   rate-limit · reconnect │       │                 │
                      ▼                          │   FastAPI routes    EventBus (fan-out)
                   SQLite ◄──────────── OrbitalCore ─────┴─────────────────┘
                (data/orbital.db)        │  on closed candle:
                                         │   indicators → RiskEngine.evaluate_market
                                         │   → each Strategy.run → Signal (dedup, stored)
                                         │   → RiskEngine.pre_trade → PaperBroker (simulated fill)
                                         │   → RiskEngine.evaluate_portfolio (may pause)
                                         │  on ticker: mark-to-market + stop/target checks
                                         └  loops: snapshots (60s), status/tickers broadcast (1–3s)
```

| Module | Responsibility |
|---|---|
| `app/config.py` | Paths; validated `Settings` model (market, strategies, simulation, risk, interface) |
| `app/market_data/providers.py` | Read-only public provider clients (Binance, OKX), token-bucket rate limiting, payload parsing |
| `app/market_data/models.py` | `Candle` / `Ticker` records (source and timestamp on every value) and validation |
| `app/market_data/service.py` | Provider failover, WebSocket supervisor with backoff, REST fallback polling, gap repair, history download |
| `app/indicators/technical.py` | Causal indicator maths (pure Python) |
| `app/indicators/analysis.py` | Indicator frame, trend classification, JSON snapshot |
| `app/strategies/base.py` | Strategy interface, `Signal`, registry and auto-discovery, risk observations |
| `app/strategies/library.py` | The five initial strategies |
| `app/paper_trading/broker.py` | Simulated execution and accounting |
| `app/paper_trading/metrics.py` | Drawdown and trade statistics |
| `app/risk/engine.py` | Pre-trade gates, portfolio/market monitoring, pause and resume |
| `app/backtest/engine.py` | Walk-forward simulation, in-sample / out-of-sample split |
| `app/core/engine.py` | ORBITAL CORE lifecycle and orchestration |
| `app/core/events.py` | Event bus and activity log (DB + rotating file + WebSocket) |
| `app/database/db.py` | SQLite connection, WAL, versioned migrations |
| `app/database/repository.py` | All SQL |
| `app/api/routes.py` | REST + WebSocket endpoints |
| `app/main.py` | App factory, lifespan (autostart / safe shutdown), static UI serving |

## Engine lifecycle

`stopped → starting → running ⇄ paused → stopping → stopped`

* **start**: build the market service, verify symbols with the provider, load and validate history, then start the stream. If every provider fails, the engine logs the error and retries with exponential backoff (5 s up to 120 s).
* **pause**: strategies stop being evaluated and no new simulated entries open. Market data, mark-to-market and protective stops stay active.
* **stop**: cancels tasks, closes connections, and persists the account and a final portfolio snapshot.
* **restart**: stop, then start.
* **Risk pause** is separate from engine pause. The engine keeps analysing and recording signals, but entries are rejected with the recorded reason until a user resumes trading.

## Live data path and recovery

* One combined Binance stream carries `miniTicker` (prices) and `kline_<tf>` (candles) for every asset.
* If the stream drops, it reconnects with exponential backoff plus jitter. REST polling runs during the outage.
* While the stream is up, a watchdog poller acts only if candle events stop arriving.
* When a closed candle arrives after a gap, the missing bars are downloaded and validated (**gap repair**).
* Invalid records are rejected and counted, never repaired or interpolated.
* A ticker older than `stale_after_seconds` blocks new simulated entries for that asset.

## Storage

SQLite (`data/orbital.db`) in WAL mode, with a versioned migration list (`PRAGMA user_version`).
Each migration is applied atomically.

| Table | Contents | Duplicate protection |
|---|---|---|
| `candles` | closed OHLCV bars with source | PK (symbol, timeframe, open_time), upsert |
| `tickers` | latest price per symbol | PK symbol |
| `indicator_snapshots` | indicator JSON per closed bar | PK (symbol, timeframe, ts) |
| `signals` | every actionable signal and its processing status | UNIQUE (symbol, timeframe, strategy, ts) |
| `positions`, `trades` | simulated positions and fills | autoincrement ids |
| `account` | the single simulated account row | CHECK id = 1 |
| `portfolio_snapshots` | equity history (every 60 s) | PK ts |
| `risk_events` | warnings, pauses, resumes | |
| `logs` | activity log (retention 50k rows) | |
| `backtests` | backtest results | |
| `settings` | validated settings JSON | PK key |

Recovery: on startup the account and open positions are restored from SQLite. Signal
de-duplication means a bar is never traded twice across restarts.
