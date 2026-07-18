import copy
import json

import pytest

from quant.config import (
    CONFIG_DIR,
    MarketConfigError,
    load_yaml,
    market_config,
    market_ids,
    resolved_market_config,
    resolved_markets,
    settings,
    validate_market_config,
)


def test_load_yaml_base() -> None:
    cfg = load_yaml("base")
    assert "runtime" in cfg
    assert "risk" in cfg
    assert cfg["risk"]["max_position_pct"] > 0


def test_market_config_us_stock() -> None:
    cfg = market_config("us.stock")
    assert cfg["calendar"] == "XNYS"
    assert cfg["session"]["regular_open"] == "09:30"


def test_market_config_crypto_24x7() -> None:
    cfg = market_config("crypto.spot")
    assert cfg["calendar"] == "24x7"


def test_settings_defaults() -> None:
    s = settings()
    # Paper-first default
    assert "paper" in s.alpaca_base_url
    assert str(s.quant_duckdb_path).endswith(".duckdb")


def test_every_committed_market_yaml_validates() -> None:
    for market in market_ids():
        market_config(market)  # raises MarketConfigError on an illegal yaml


class TestMarketConfigValidation:
    def _valid(self) -> dict:
        return copy.deepcopy(dict(market_config("us.stock")))

    def test_missing_required_key_fails(self) -> None:
        cfg = self._valid()
        del cfg["fees"]
        with pytest.raises(MarketConfigError, match="missing required"):
            validate_market_config("us.stock", cfg)

    def test_unknown_top_level_key_fails(self) -> None:
        cfg = self._valid()
        cfg["fee"] = {"taker_bps": 1}  # the typo the gate exists for
        with pytest.raises(MarketConfigError, match="unknown top-level"):
            validate_market_config("us.stock", cfg)

    def test_market_field_mismatch_fails(self) -> None:
        cfg = self._valid()
        with pytest.raises(MarketConfigError, match="'market' field"):
            validate_market_config("cn.stock", cfg)

    def test_non_numeric_fee_fails(self) -> None:
        cfg = self._valid()
        cfg["fees"]["taker_bps"] = "1bp"
        with pytest.raises(MarketConfigError, match=r"fees\.taker_bps"):
            validate_market_config("us.stock", cfg)

    def test_missing_data_source_fails(self) -> None:
        cfg = self._valid()
        cfg["data"].pop("source")
        with pytest.raises(MarketConfigError, match=r"data\.source"):
            validate_market_config("us.stock", cfg)

    def test_bool_trading_flag_type_enforced(self) -> None:
        cfg = self._valid()
        cfg["trading"]["allow_short"] = "yes"
        with pytest.raises(MarketConfigError, match="allow_short"):
            validate_market_config("us.stock", cfg)


def test_resolved_market_config_fills_consumer_defaults() -> None:
    us = resolved_market_config("us.stock")
    # explicit yaml values pass through untouched
    assert us["trading"]["lot_size"] == 1
    assert us["fees"]["maker_bps"] == 0
    assert us["cost"]["default_scenario"] == "central"
    perp = resolved_market_config("crypto.perp")
    # crypto_perp.yaml has no risk block and relies on no defaults being invented for it
    assert "risk" not in perp
    assert perp["trading"]["price_limit_pct"] is None


def test_resolved_artifact_matches_committed() -> None:
    # config/markets/_resolved.json is a committed artifact; regenerate with
    # scripts/gen_resolved_markets.py after touching market yaml or default chains.
    committed = json.loads((CONFIG_DIR / "markets" / "_resolved.json").read_text())
    regenerated = json.loads(json.dumps(resolved_markets()))
    assert committed["markets"] == regenerated, (
        "resolved-config drift: run `uv run python scripts/gen_resolved_markets.py`"
    )
