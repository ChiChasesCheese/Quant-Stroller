"""``cadence:`` in the market yaml schema (qs-lve.12) — validation + resolved dumps."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from quant.config import resolve_market_config, resolved_market_config_path
from quant.config_markets import resolve_market_config as resolve_raw
from quant.config_markets import validate_market_config


def _payload(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "market": "test.market",
        "data": {"source": "raw"},
        "calendar": "24x7",
        "session": {"timezone": "UTC"},
        "trading": {},
        "fees": {},
    }
    base.update(extra)
    return base


class TestSchema:
    def test_cadence_is_optional(self) -> None:
        model = validate_market_config("test.market", _payload())
        assert model.cadence is None  # absent == daily, materialized on resolve

    @pytest.mark.parametrize("value", ["daily", "minute", "second", "tick"])
    def test_every_ladder_rung_validates(self, value: str) -> None:
        assert validate_market_config("test.market", _payload(cadence=value)).cadence == value

    def test_alias_is_normalized_to_the_canonical_name(self) -> None:
        assert validate_market_config("test.market", _payload(cadence="1min")).cadence == "minute"

    @pytest.mark.parametrize("bad", ["hourly", "1m", "", "DAILY-ish", "5min"])
    def test_nonsense_cadence_fails_schema_validation(self, bad: str) -> None:
        with pytest.raises(ValidationError, match="cadence"):
            validate_market_config("test.market", _payload(cadence=bad))

    def test_cadence_must_be_a_string_not_a_number(self) -> None:
        with pytest.raises(ValidationError):
            validate_market_config("test.market", _payload(cadence=60))


class TestResolvedDump:
    def test_absent_cadence_materializes_as_daily(self) -> None:
        resolved = resolve_raw("test.market", _payload())
        assert resolved["cadence"] == "daily"

    def test_declared_cadence_is_carried_through(self) -> None:
        assert resolve_raw("test.market", _payload(cadence="second"))["cadence"] == "second"

    def test_cadence_sits_next_to_calendar_in_the_dump(self) -> None:
        # The two are read together (calendar derives the factor, cadence picks the
        # tier) — keeping them adjacent makes a review diff legible.
        keys = list(resolve_raw("test.market", _payload()))
        assert keys[keys.index("calendar") + 1] == "cadence"

    @pytest.mark.parametrize(
        "market", ["us.stock", "cn.stock", "crypto.spot", "crypto.perp", "fx.spot"]
    )
    def test_shipped_markets_resolve_and_are_committed_as_daily(self, market: str) -> None:
        assert resolve_market_config(market)["cadence"] == "daily"
        committed = yaml.safe_load(resolved_market_config_path(market).read_text(encoding="utf-8"))
        assert committed["cadence"] == "daily"
