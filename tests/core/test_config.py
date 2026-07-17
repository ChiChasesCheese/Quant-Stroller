from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from quant import config
from quant.config import (
    ResolvedMarketConfigStaleError,
    load_yaml,
    market_config,
    market_ids,
    resolve_market_config,
    settings,
    write_resolved_market_configs,
)


def _valid_market(source: str = "raw") -> dict[str, Any]:
    return {
        "market": "test.market",
        "data": {"source": source},
        "calendar": "24x7",
        "session": {"timezone": "UTC"},
        "trading": {},
        "fees": {},
    }


def _write_temp_config(tmp_path: Path, payload: dict[str, Any]) -> Path:
    config_dir = tmp_path / "config"
    markets_dir = config_dir / "markets"
    markets_dir.mkdir(parents=True)
    (config_dir / "base.yaml").write_text("cost:\n  default_scenario: central\n", encoding="utf-8")
    (markets_dir / "test_market.yaml").write_text(
        yaml.safe_dump(payload, sort_keys=False),
        encoding="utf-8",
    )
    return config_dir


def _load_temp_market(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, payload: dict[str, Any]
) -> None:
    config_dir = _write_temp_config(tmp_path, payload)
    monkeypatch.setattr(config, "CONFIG_DIR", config_dir)
    market_config.cache_clear()
    try:
        market_config("test.market")
    finally:
        market_config.cache_clear()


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


def test_all_market_configs_validate_and_resolved_dumps_are_current() -> None:
    for market in market_ids():
        assert market_config(market)["market"] == market
    write_resolved_market_configs(check=True)


def test_market_config_rejects_illegal_key_on_load(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    payload = _valid_market()
    payload["unexpected"] = True
    with pytest.raises(ValidationError, match="unexpected"):
        _load_temp_market(monkeypatch, tmp_path, payload)


def test_market_config_rejects_illegal_type_on_load(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    payload = _valid_market()
    payload["trading"]["allow_short"] = "yes"
    with pytest.raises(ValidationError, match="allow_short"):
        _load_temp_market(monkeypatch, tmp_path, payload)


def test_market_config_rejects_unknown_data_source_on_load(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    payload = _valid_market(source="mystery_vendor")
    with pytest.raises(ValidationError, match=r"unknown data\.source"):
        _load_temp_market(monkeypatch, tmp_path, payload)


def test_resolve_market_config_materializes_accessor_defaults(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = _write_temp_config(tmp_path, _valid_market())
    monkeypatch.setattr(config, "CONFIG_DIR", config_dir)
    market_config.cache_clear()
    try:
        resolved = resolve_market_config("test.market")
    finally:
        market_config.cache_clear()

    assert resolved["data"]["adjusted"] is True
    assert resolved["trading"] == {
        "same_day_resell": True,
        "allow_short": True,
        "price_limit_pct": None,
        "lot_size": 1.0,
        "tick_size": 0.01,
    }
    assert resolved["fees"]["taker_bps"] == 0.0
    assert resolved["fees"]["maker_bps"] == 0.0
    assert resolved["fees"]["slippage_bps"] == 0.0
    assert resolved["fees"]["min_fee"] == 0.0
    assert resolved["cost"]["default_scenario"] == "central"
    assert resolved["risk"]["mom_lookback"] == 252
    assert resolved["risk"]["market_intercept"] is False
    assert resolved["risk"]["min_names"] == 20


def test_resolved_market_config_check_detects_stale_dump_and_ignores_resolved_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_dir = _write_temp_config(tmp_path, _valid_market())
    resolved_dir = config_dir / "markets" / "resolved"
    resolved_dir.mkdir()
    (resolved_dir / "ignored_market.yaml").write_text("market: ignored.market\n", encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", config_dir)
    market_config.cache_clear()

    try:
        assert market_ids() == ["test.market"]
        paths = write_resolved_market_configs()
        assert len(paths) == 1
        paths[0].write_text("stale: true\n", encoding="utf-8")
        with pytest.raises(ResolvedMarketConfigStaleError, match="stale"):
            write_resolved_market_configs(check=True)
    finally:
        market_config.cache_clear()


def test_settings_defaults() -> None:
    s = settings()
    # Paper-first default
    assert "paper" in s.alpaca_base_url
    assert str(s.quant_duckdb_path).endswith(".duckdb")
