# ORBITAL Instruments, Sessions and Data Quality (Phase 1)

ORBITAL is an analysis and **simulation-only** tool: no real orders, no broker accounts.
Phase 1 adds an informational multi-market layer. It does not change how the v1 crypto engine
operates, and the simulated account stays in **USDT** (`simulation.account_currency` only
accepts `"USDT"`).

## Instrument model

Every instrument has two independent axes:

| Field | Meaning | Values |
|---|---|---|
| `asset_class` | what is traded | `FOREX`, `INDEX_CASH`, `FUTURE`, `METAL_SPOT`, `CRYPTO_SPOT`, `CRYPTO_DERIVATIVE` |
| `underlying` | what it tracks | e.g. `EURUSD`, `XAU`, `NDX`, `SPX`, `BTC` |

So spot gold (`MTL:XAUUSD`), COMEX gold futures (`FUT:GC`) and the Binance gold perpetual
(`CDER:XAUUSDT`) share the underlying `XAU` but are never confused.

Each instrument has zero or more **provider listings**. A listing records the provider, the
provider's symbol, the licence status, whether it is implemented and verified, the evidence, and
its **data quality**: `latency` (`REALTIME`, `DELAYED`, `END_OF_DAY`, `UNKNOWN`), `delay_seconds`,
`official`, `proxy_for` and `range_unreliable_timeframes`.

## Catalog (evidence: Phase 0 probe, 2026-12-16 08:12 UTC)

| Instrument | Class | Listing | Latency | Licence | Notes |
|---|---|---|---|---|---|
| FX:EURUSD, GBPUSD, AUDUSD, NZDUSD | FOREX | yahoo `XXXYYY=X` | DELAYED (<= 1-2 min) | restricted | **all 1m bars flat** (high == low): range metrics disabled at 1m |
| FX:USDJPY, EURGBP, USDCHF, USDCAD | FOREX | yahoo | DELAYED (<= 1-2 min) | restricted | volume 0 (indicative) |
| MTL:XAUUSD | METAL_SPOT | — | — | — | no verified free source (Yahoo `XAUUSD=X` 404) |
| FUT:GC | FUTURE | yahoo `GC=F` | DELAYED 600 s | restricted | futures price includes basis |
| CDER:XAUUSDT | CRYPTO_DERIVATIVE | binance_futures `XAUUSDT` | REALTIME | unclear_public_api | TradFi perpetual, USDT, proxy for XAU; not implemented |
| IDX:NDX, IDX:SPX | INDEX_CASH | yahoo `^NDX`, `^GSPC` | UNKNOWN | restricted | delay not measured (market closed) |
| FUT:NQ, FUT:ES | FUTURE | yahoo `NQ=F`, `ES=F` | DELAYED 600 s | restricted | |
| CRY:BTCUSDT … DOGEUSDT (+ any configured BASE/QUOTE) | CRYPTO_SPOT | binance, okx | REALTIME | unclear_public_api | used by the v1 engine. `verified`: Binance only for the 7 original v1 pairs (data stored by the v1 engine), OKX only for BTC-USDT (checked live); dynamically added pairs are unverified on both |

Yahoo futures are **never** treated as real time.

## Availability

A listing is **available** only if all four hold:

1. `implemented` — ORBITAL has working code for the provider;
2. `verified` — the source was checked live;
3. `registered` — the provider is registered/configured at runtime;
4. `license_status == "permitted"`.

`unclear_public_api` is **not** an authorisation; `restricted` and `unknown` are not either.
Every failing condition is reported in `unavailable_reasons`. **In Phase 1 no listing is
available**, including Binance/OKX crypto, whose licence is unconfirmed. The catalog is still
returned complete, with each instrument's reasons.

Because the v1 engine keeps operating unchanged, each listing also reports, read-only:

* `in_use_by_v1_engine` — `true`/`false`, or `null` when it cannot be determined safely
  (engine starting/stopping, read error);
* `data_now` — `has_data`, `source`, `as_of`, `age_s`, `fresh` or a `reason`
  (e.g. "engine data comes from binance" for the OKX listing).

### Licence decisions (owner)

* **Yahoo:** on hold, `restricted`. Its terms prohibit accessing or collecting data by automated
  means. Not used anywhere; not to be added in Phase 2 without a new review.
* **Binance, OKX:** public APIs without an explicit clause: `unclear_public_api`.
* **ECB:** free reuse with attribution: `permitted` (used only for informational conversion).
* No Forex Factory; no Twelve Data / Alpha Vantage accounts; no broker connections.

## Session calendars

| Id | Hours | Holidays |
|---|---|---|
| `CRYPTO_24_7` | always open | — |
| `FX_24_5` | Sun 17:00 – Fri 17:00 America/New_York | not modelled |
| `CME_GLOBEX` | Sun 18:00 – Fri 17:00 ET, daily 17:00–18:00 break (= CME's 17:00–16:00 CT) | **not modelled**: on NYSE holidays and early-close days the CME schedule is `UNKNOWN` (status `open: null`, gaps `UNKNOWN`); no closure is invented |
| `US_EQUITY_RTH` | 09:30 – 16:00 ET | official NYSE 2026–2027 holidays and 13:00 early closes |

Times are DST-aware (IANA data from the pinned `tzdata` package). Outside 2026–2027 the NYSE
holiday table is not known and `holiday_calendar_covered` is `false`.

NYSE source: "NYSE Group Announces 2026, 2027 and 2028 Holiday and Early Closings Calendar"
(23 Dec 2025).

## Gaps

A hole between received bars is classified with the instrument's calendar:

| Kind | Meaning |
|---|---|
| `EXPECTED_CLOSED` | every absent bar falls while the market was closed (night, weekend, break) |
| `EXPECTED_HOLIDAY` | as above, at least partly due to a holiday or early close |
| `MISSING` | every absent bar should have existed: a real reception gap |
| `PARTIAL` | mixed |
| `UNKNOWN` | at least one absent bar falls in a period whose schedule is not reliably known (CME on US holiday / early-close days): neither expected nor missing |

## Bars and data quality

`MarketBar` / `MarketQuote` always carry instrument, provider, provider symbol, timestamps,
timeframe, currency, volume kind (`traded`, `tick`, `none`), latency, delay and quality flags.
`validate_bar` rejects inconsistent OHLC, non-finite or non-positive prices, unknown timeframes or
currencies and missing provenance, and adds `FLAT` / `LATENCY_*` flags.
`range_metrics_allowed` refuses range-based metrics when the listing declares the timeframe
unreliable or when at least 50 % of the bars are flat.

## Currency conversion (informational)

Rates: ECB euro reference rates (official, daily; the ECB says they are "usually updated at
around 16:00 CET"). ORBITAL expects the day's rate from 16:00 Frankfurt local time (DST-aware:
15:00 UTC in winter, 14:00 UTC in summer). Conversions use direct, inverse or
cross-via-EUR rates and report legs, rate dates and assumptions. `USDT` is converted as USD only
under the explicit assumption `1 USDT = 1 USD`. A missing rate raises an error: nothing is
fabricated. Attribution: *Source: European Central Bank (ECB). ORBITAL derives inverse and cross
rates from the published data.*

### Refresh limits (persisted in `fx_fetch_log`, survive restarts)

* at most **3 attempts per cycle** (1 + 2 retries; waits 5 s and 30 s; 10 s timeout each);
* at most **12 requests per UTC day** (00:00:00.000 – 23:59:59.999 UTC);
* **6 h pause** after a failed cycle (an orphan `pending` from a crash counts as failed);
* one cycle at start-up, then every 24 h; no request if the latest business-day rate is stored;
* each attempt is written as `pending` **before** the request; if that write fails, nothing is sent;
* **safe mode**: if the limit state cannot be determined (table unreadable, unknown outcome,
  timestamps in the future), no requests are made; the state is re-read locally every hour;
* `fx.auto_refresh=false` disables all requests. Start-up and the engine never wait for the ECB.

## Database backup and restore (schema v2)

See `ARCHITECTURE.md` → *Storage*. Before migrating an existing database, a verified backup is
written to `backups/` next to it; a failure blocks the migration and the start-up.

**Only a `.db` with a `.manifest.json` whose `status` is `verified` and whose SHA-256 matches is a
valid backup.** Copies are written as `*.db.partial` and the manifest is put in place last; failed
attempts remove their own files. `app.database.db.verify_backup(path)` checks a backup
(manifest, SHA-256, integrity, every table hash) and rejects anything incomplete.

Every migration event (backup verified, migrated, backup failed, migration rolled back) is appended
to `orbital-migration.log` in the log directory (fallback: next to the database), independently of
the engine's logger.

To restore: close ORBITAL, check the backup with `verify_backup`, move `orbital.db`,
`orbital.db-wal` and `orbital.db-shm` aside, and copy `backups/orbital-v1-<timestamp>.db` to
`orbital.db`.
