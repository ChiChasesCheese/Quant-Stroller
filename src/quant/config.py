from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _resolve_project_root(package_file: Path, cwd: Path) -> Path:
    """Repo root for committed-data paths (``market_data/``, ``config/``, ledgers).

    In a source checkout ``src/quant/config.py`` sits two parents below the repo root. When
    the package is *pip-installed* (e.g. Streamlit Community Cloud installing ``.[app]``),
    ``parents[2]`` lands in ``site-packages/../..`` where no repo markers exist — then fall
    back to the process cwd, which on such hosts is the mounted repo checkout.
    """
    candidate = package_file.resolve().parents[2]
    if (candidate / "pyproject.toml").is_file() or (candidate / "market_data").is_dir():
        return candidate
    return cwd


PROJECT_ROOT = _resolve_project_root(Path(__file__), Path.cwd())
CONFIG_DIR = PROJECT_ROOT / "config"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_prefix="",
    )

    alpaca_api_key: str = ""
    alpaca_api_secret: str = ""
    alpaca_base_url: str = "https://paper-api.alpaca.markets"

    binance_api_key: str = ""
    binance_api_secret: str = ""
    binance_testnet: bool = True

    okx_api_key: str = ""
    okx_api_secret: str = ""
    okx_passphrase: str = ""

    polygon_api_key: str = ""
    tushare_token: str = ""
    eodhd_api_key: str = ""
    pmdata_api_key: str = ""  # PMData(pmdata.dev) 试用 key,Polymarket tick 级对账第二源

    quant_data_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "data")
    quant_log_level: str = "INFO"
    quant_duckdb_path: Path = Field(default_factory=lambda: PROJECT_ROOT / "data" / "quant.duckdb")
    # Root of the research-artifact vault (quant.vault): factors/strategies/books.
    # On fornax point QUANT_ARTIFACTS_DIR at ~/workspace/zc/quant/artifacts.
    quant_artifacts_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "artifacts")
    # Root of the local bars-baseline cache (quant.data.provision): filled from the
    # remote source of truth (EODHD, key above) over config/baseline_universe.yaml.
    # Bars are NOT committed to git (2026-07-11 migration); macro / reference /
    # sentiment stay committed under market_data/.
    quant_data_cache: Path = Field(default_factory=lambda: PROJECT_ROOT / ".baseline_cache")


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings()


def load_yaml(name: str) -> dict[str, Any]:
    """Load a yaml file from the config/ directory. name = 'base' | 'markets/us_stock'."""
    path = CONFIG_DIR / f"{name}.yaml"
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class MarketConfigError(ValueError):
    """A market yaml violates the schema — fail at load, not deep inside a backtest."""


# Top-level schema of config/markets/*.yaml. Consumers spread across quant.core /
# quant.backtest / quant.data all .get() into these blocks with permissive defaults,
# so a typo'd key or wrong type would silently fall back — validate loudly here instead.
_MARKET_REQUIRED_KEYS = ("market", "data", "calendar", "session", "trading", "fees", "cost")
_MARKET_OPTIONAL_KEYS = ("risk",)


def _require_number(cfg: dict[str, Any], block: str, key: str, market: str) -> None:
    val = cfg.get(key)
    if val is not None and (isinstance(val, bool) or not isinstance(val, int | float)):
        raise MarketConfigError(f"{market}: {block}.{key} must be a number, got {val!r}")


def validate_market_config(market: str, cfg: dict[str, Any]) -> None:
    """Schema check for a market yaml; raises :class:`MarketConfigError` on violation."""
    unknown = set(cfg) - set(_MARKET_REQUIRED_KEYS) - set(_MARKET_OPTIONAL_KEYS)
    if unknown:
        raise MarketConfigError(f"{market}: unknown top-level key(s) {sorted(unknown)}")
    missing = [k for k in _MARKET_REQUIRED_KEYS if k not in cfg]
    if missing:
        raise MarketConfigError(f"{market}: missing required key(s) {missing}")
    if cfg["market"] != market:
        raise MarketConfigError(f"{market}: 'market' field says {cfg['market']!r}")
    if not isinstance(cfg["calendar"], str) or not cfg["calendar"]:
        raise MarketConfigError(f"{market}: 'calendar' must be a non-empty string")
    for block in (
        "data",
        "session",
        "trading",
        "fees",
        "cost",
        *(k for k in _MARKET_OPTIONAL_KEYS if k in cfg),
    ):
        if not isinstance(cfg[block], dict):
            raise MarketConfigError(f"{market}: {block!r} must be a mapping")
    if not isinstance(cfg["data"].get("source"), str) or not cfg["data"]["source"]:
        raise MarketConfigError(f"{market}: data.source must be a non-empty string")
    if not isinstance(cfg["session"].get("timezone"), str) or not cfg["session"]["timezone"]:
        raise MarketConfigError(f"{market}: session.timezone must be a non-empty string")
    trading = cfg["trading"]
    for key in ("price_limit_pct", "lot_size", "tick_size"):
        _require_number(trading, "trading", key, market)
    for key in ("same_day_resell", "allow_short"):
        if key in trading and not isinstance(trading[key], bool):
            raise MarketConfigError(f"{market}: trading.{key} must be a bool")
    for key, val in cfg["fees"].items():
        if isinstance(val, dict):  # nested schedule, e.g. polymarket category_taker_bps
            for sub, sub_val in val.items():
                _require_number({sub: sub_val}, f"fees.{key}", str(sub), market)
        else:
            _require_number(cfg["fees"], "fees", str(key), market)
    scenario = cfg["cost"].get("default_scenario")
    if scenario is not None and not isinstance(scenario, str):
        raise MarketConfigError(f"{market}: cost.default_scenario must be a string")


@lru_cache(maxsize=16)
def market_config(market: str) -> dict[str, Any]:
    """Load market-specific yaml. market = 'us.stock' -> config/markets/us_stock.yaml.

    Validated on first load: an illegal yaml raises :class:`MarketConfigError` here
    rather than surfacing as a silent permissive default at some .get() call site."""
    fname = market.replace(".", "_")
    cfg = load_yaml(f"markets/{fname}")
    validate_market_config(market, cfg)
    return cfg


def resolved_market_config(market: str) -> dict[str, Any]:
    """The *effective* config for a market: yaml values plus the defaults consumers assume.

    Mirrors the fallback chains in quant.core.instruments / market_structure,
    quant.backtest.execution and quant.core.cost_model, so the resolved artifact
    (``config/markets/_resolved.json``) shows the values that actually bind."""
    cfg = market_config(market)
    trading = dict(cfg["trading"])
    trading.setdefault("same_day_resell", True)
    trading.setdefault("allow_short", True)
    trading.setdefault("price_limit_pct", None)
    trading.setdefault("lot_size", 1.0)
    trading.setdefault("tick_size", 0.01)
    fees = dict(cfg["fees"])
    fees["taker_bps"] = fees.get("taker_bps", fees.get("commission_bps", 0.0))
    fees["maker_bps"] = fees.get("maker_bps", fees["taker_bps"])
    fees.setdefault("slippage_bps", 0.0)
    cost = dict(cfg["cost"])
    if "default_scenario" not in cost:
        cost["default_scenario"] = (
            load_yaml("base").get("cost", {}).get("default_scenario", "central")
        )
    resolved = {
        "market": cfg["market"],
        "calendar": cfg["calendar"],
        "data": dict(cfg["data"]),
        "session": dict(cfg["session"]),
        "trading": trading,
        "fees": fees,
        "cost": cost,
    }
    if "risk" in cfg:
        resolved["risk"] = dict(cfg["risk"])
    return resolved


def resolved_markets() -> dict[str, dict[str, Any]]:
    """Resolved effective config for every configured market (artifact payload)."""
    return {m: resolved_market_config(m) for m in market_ids()}


def market_ids() -> list[str]:
    """Every configured market, derived from config/markets/*.yaml filenames.

    ``us_stock.yaml -> us.stock``. Adding a market = dropping a yaml here (no code change),
    mirroring the file-driven config principle; the source registry iterates this list."""
    return sorted(p.stem.replace("_", ".") for p in (CONFIG_DIR / "markets").glob("*.yaml"))
