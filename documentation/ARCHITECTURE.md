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

Schema v2 (Phase 1) is **strictly additive**: only `CREATE TABLE` / `CREATE INDEX`, no `ALTER`,
no `AUTOINCREMENT` (so `sqlite_sequence` never changes). v1 tables are untouched.

| Table (v2) | Contents | Key |
|---|---|---|
| `instruments` | catalog mirror (spec JSON) | PK id |
| `market_bars` | multi-market bars with provider, symbol, timeframe, currency, latency, delay, quality flags, received_at | PK (instrument_id, provider, timeframe, open_time) |
| `market_quotes` | latest quote per instrument and provider | PK (instrument_id, provider) |
| `market_data_gaps` | classified gaps (EXPECTED_CLOSED / EXPECTED_HOLIDAY / MISSING / PARTIAL) | PK (instrument_id, provider, timeframe, gap_start) |
| `fx_reference_rates` | ECB reference rates; the last valid value is always kept | PK (base, quote, rate_date, source) |
| `fx_fetch_log` | every ECB request, recorded as `pending` before it is sent | PK (cycle_id, attempt) |

**Migration safety.** Before migrating an existing database (user_version >= 1) ORBITAL writes
`backups/<db>-v<N>-<UTC timestamp>.db` next to the database (`DATA_DIR/backups` for the default
database) with the SQLite online-backup API, then verifies the copy independently:
`integrity_check`, `user_version`, and a deterministic SHA-256 of the full content and SQL of every
table (rows encoded with type tags and sorted, so NULL, 0, 0.0 and '' all differ). A manifest
(`.manifest.json`, `status: verified`) records the file SHA-256 and every table hash. The copy is
written as `*.db.partial`, renamed after verification, and the manifest is renamed into place
last, so a backup without a manifest is never valid (`verify_backup` rejects it). A failed attempt
deletes only the files it created; existing backups are never touched. If any step fails,
`MigrationBackupError` is raised, nothing is migrated and the application does not start. Every
migration event is appended to `orbital-migration.log` (log directory, fallback next to the
database), which does not depend on the engine's logger.
Inside the migration transaction the pre-existing tables are fingerprinted again; any change rolls
the migration back (`MigrationVerificationError`).

**Restore.** Close ORBITAL; check the backup with `verify_backup`; move `orbital.db`, `orbital.db-wal` and `orbital.db-shm` aside; copy the
backup file to `orbital.db`; check its SHA-256 against the manifest. The restored file is schema v1.

Recovery: on startup the account and open positions are restored from SQLite. Signal
de-duplication means a bar is never traded twice across restarts.

## Multi-market layer (Phase 1)

Informational only; the v1 crypto engine, broker, risk, strategies and backtest are unchanged.

* `app/instruments/` — `models.py` (asset class × underlying, provider listings, data quality,
  licence status), `catalog.py` (static catalog + evidence), `availability.py` (availability
  rules and read-only view of the v1 engine), `registry.py`, `sessions.py` (DST-aware session
  calendars, gap classification), `holidays.py` (official NYSE 2026-2027 table).
* `app/market_data/bars.py` — `MarketBar`/`MarketQuote` with full provenance, `validate_bar`,
  flat-bar detection, `range_metrics_allowed`, `detect_gaps`.
* `app/fx/` — ECB client/parser, converter (never fabricates a rate), `FxService`.

`FxService` runs as a background task started in the FastAPI lifespan; it never blocks start-up
or the engine. Its request limits are derived only from `fx_fetch_log`, so they survive restarts:
3 attempts per cycle (waits 5 s, 30 s; 10 s timeout), 12 requests per UTC day, a 6 h pause after a
failed cycle, and no request when the latest ECB business-day rate is already stored. If the limit
state cannot be determined it enters safe mode and sends nothing. `fx.auto_refresh=false` (or
`ORBITAL_FX_AUTOREFRESH=0`, used by the tests) disables it. Requires `tzdata` (pinned) on Windows.
