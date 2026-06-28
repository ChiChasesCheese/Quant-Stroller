from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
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

    quant_data_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "data")
    quant_log_level: str = "INFO"
    quant_duckdb_path: Path = Field(default_factory=lambda: PROJECT_ROOT / "data" / "quant.duckdb")


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings()


def load_yaml(name: str) -> dict[str, Any]:
    """Load a yaml file from the config/ directory. name = 'base' | 'markets/us_stock'."""
    path = CONFIG_DIR / f"{name}.yaml"
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=16)
def market_config(market: str) -> dict[str, Any]:
    """Load market-specific yaml. market = 'us.stock' -> config/markets/us_stock.yaml."""
    fname = market.replace(".", "_")
    return load_yaml(f"markets/{fname}")
