"""ORBITAL configuration.

Static paths are resolved relative to the project root by default and can be
overridden with ORBITAL_* environment variables (see below).
Runtime-editable settings are validated by :class:`Settings` and persisted in the
SQLite ``settings`` table; ``config/default_settings.json`` supplies the defaults.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

PROJECT_ROOT = Path(os.environ.get("ORBITAL_ROOT", Path(__file__).resolve().parents[2]))
# Every location can be overridden through the environment. The desktop launcher
# (desktop/orbital_desktop.py) uses this to keep read-only resources inside the bundle
# and user data in a per-user folder, never at a fixed absolute path.
DATA_DIR = Path(os.environ.get("ORBITAL_DATA_DIR", PROJECT_ROOT / "data"))
LOG_DIR = Path(os.environ.get("ORBITAL_LOG_DIR", PROJECT_ROOT / "logs"))
CONFIG_DIR = Path(os.environ.get("ORBITAL_CONFIG_DIR", PROJECT_ROOT / "config"))
FRONTEND_DIST = Path(os.environ.get("ORBITAL_FRONTEND_DIST", PROJECT_ROOT / "frontend" / "dist"))
ART_DIR = Path(os.environ.get("ORBITAL_ART_DIR", PROJECT_ROOT / "art"))  # user artwork shown in the UI
DEFAULT_DB_PATH = DATA_DIR / "orbital.db"
DEFAULT_SETTINGS_FILE = CONFIG_DIR / "default_settings.json"

VALID_TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m", "1h", "4h", "1d"]
TIMEFRAME_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
    "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000,
}


class MarketSettings(BaseModel):
    symbols: list[str] = Field(default_factory=lambda: [
        "BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT", "ADA/USDT", "DOGE/USDT"])
    primary_timeframe: str = "5m"
    analysis_timeframes: list[str] = Field(default_factory=lambda: ["1m", "5m", "15m", "1h", "4h", "1d"])
    providers: list[str] = Field(default_factory=lambda: ["binance", "okx"])
    history_bars: int = Field(500, ge=100, le=1000)
    ticker_refresh_seconds: float = Field(15, ge=2, le=300)
    rest_poll_seconds: float = Field(20, ge=5, le=300)
    use_websocket: bool = True
    stale_after_seconds: float = Field(120, ge=10, le=3600)

    @field_validator("symbols")
    @classmethod
    def _symbols(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for s in v:
            s = s.strip().upper()
            if "/" not in s:
                raise ValueError(f"symbol '{s}' must be BASE/QUOTE, e.g. BTC/USDT")
            base, quote = s.split("/", 1)
            if not base.isalnum() or not quote.isalnum():
                raise ValueError(f"invalid symbol '{s}'")
            if s not in out:
                out.append(s)
        if not out:
            raise ValueError("at least one symbol is required")
        return out

    @field_validator("primary_timeframe")
    @classmethod
    def _tf(cls, v: str) -> str:
        if v not in VALID_TIMEFRAMES:
            raise ValueError(f"timeframe must be one of {VALID_TIMEFRAMES}")
        return v

    @field_validator("analysis_timeframes")
    @classmethod
    def _tfs(cls, v: list[str]) -> list[str]:
        for t in v:
            if t not in VALID_TIMEFRAMES:
                raise ValueError(f"timeframe must be one of {VALID_TIMEFRAMES}")
        return v

    @field_validator("providers")
    @classmethod
    def _providers(cls, v: list[str]) -> list[str]:
        known = {"binance", "okx"}
        v = [p.lower() for p in v]
        for p in v:
            if p not in known:
                raise ValueError(f"unknown provider '{p}' (known: {sorted(known)})")
        if not v:
            raise ValueError("at least one provider is required")
        return v


class StrategyConfig(BaseModel):
    enabled: bool = True
    trade: bool = True  # whether signals of this strategy feed the paper-trading engine
    params: dict[str, float | int | bool | str] = Field(default_factory=dict)


class SimulationSettings(BaseModel):
    initial_balance: float = Field(10_000.0, gt=0)
    fee_rate: float = Field(0.001, ge=0, le=0.05)          # 0.10 % taker fee per side
    slippage_bps: float = Field(5.0, ge=0, le=500)          # adverse slippage per fill
    risk_per_trade_pct: float = Field(1.0, gt=0, le=10)     # equity risked between entry and stop
    stop_atr_multiple: float = Field(2.0, gt=0, le=20)
    take_profit_atr_multiple: float = Field(3.0, gt=0, le=50)
    min_signal_score: float = Field(55.0, ge=0, le=100)
    min_order_value: float = Field(10.0, ge=0)
    # Phase 1: the simulated account currency is fixed to USDT. Only "USDT" validates, so the balance
    # can never be converted or reinterpreted through settings.
    account_currency: Literal["USDT"] = "USDT"


class RiskSettings(BaseModel):
    max_total_exposure_pct: float = Field(60.0, gt=0, le=100)
    max_position_pct: float = Field(20.0, gt=0, le=100)
    max_asset_exposure_pct: float = Field(30.0, gt=0, le=100)
    max_open_positions: int = Field(8, ge=1, le=100)
    max_drawdown_pct: float = Field(15.0, gt=0, le=100)
    max_consecutive_losses: int = Field(5, ge=1, le=100)
    max_volatility_pct: float = Field(8.0, gt=0, le=100)     # ATR% of price above which entries are blocked
    abnormal_move_pct: float = Field(5.0, gt=0, le=100)      # single-bar move that flags an abnormal market
    degradation_min_trades: int = Field(10, ge=3, le=500)
    degradation_min_win_rate: float = Field(25.0, ge=0, le=100)
    pause_on_limit: bool = True


class InterfaceSettings(BaseModel):
    compact_tables: bool = False
    price_flash: bool = True
    default_chart_timeframe: str = "5m"


class FxSettings(BaseModel):
    """ECB reference-rate refresh (informational conversions only).

    Hard limits (not configurable): 3 attempts per cycle, 12 requests per UTC day,
    6 h pause after a failed cycle; see app/fx/service.py.
    """
    auto_refresh: bool = True
    timeout_s: float = Field(10.0, ge=1, le=10)


class Settings(BaseModel):
    market: MarketSettings = Field(default_factory=MarketSettings)
    strategies: dict[str, StrategyConfig] = Field(default_factory=dict)
    simulation: SimulationSettings = Field(default_factory=SimulationSettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    interface: InterfaceSettings = Field(default_factory=InterfaceSettings)
    fx: FxSettings = Field(default_factory=FxSettings)
    autostart: bool = True


def load_default_settings() -> Settings:
    if DEFAULT_SETTINGS_FILE.exists():
        return Settings.model_validate(json.loads(DEFAULT_SETTINGS_FILE.read_text(encoding="utf-8")))
    return Settings()
