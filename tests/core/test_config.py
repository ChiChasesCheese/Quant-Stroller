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
    # Extended-hours window is declared but opt-in at the clock seam (default RTH).
    assert cfg["session"]["extended_open"] == "04:00"
    assert cfg["session"]["extended_close"] == "20:00"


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
        # derivative structure defaults: a market that says nothing is linear, 1:1, unmargined
        "instrument_kind": "linear",
        "contract_size": 1.0,
        "short_margin_pct": None,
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


def test_resolved_market_configs_cross_check_the_real_accessors() -> None:
    """Anti-drift guard: ``config_markets._resolve_data/_resolve_trading/_resolve_fees``
    hand-materialize the same defaults the runtime accessors apply. Compare both sides
    field by field for every committed market yaml so silent drift turns red here."""
    from quant.backtest.execution import FeeSpec
    from quant.core.cost_model import market_min_fee
    from quant.core.instruments import instrument_spec
    from quant.core.market_structure import MarketStructure
    from quant.data import ingest

    for market in market_ids():
        resolved = resolve_market_config(market)

        spec = instrument_spec(market)
        assert resolved["trading"]["tick_size"] == spec.tick_size, market
        assert resolved["trading"]["lot_size"] == spec.lot_size, market

        fees = FeeSpec.from_market(market)
        assert resolved["fees"]["taker_bps"] == fees.taker_bps == spec.fee_bps, market
        assert resolved["fees"]["maker_bps"] == fees.maker_bps == spec.maker_bps, market
        assert resolved["fees"]["slippage_bps"] == fees.slippage_bps, market
        assert resolved["fees"]["min_fee"] == market_min_fee(market), market

        structure = MarketStructure.from_market(market)
        assert resolved["trading"]["allow_short"] == structure.allow_short, market
        assert resolved["trading"]["price_limit_pct"] == structure.price_limit_pct, market
        assert resolved["trading"]["same_day_resell"] == structure.same_day_resell, market
        assert resolved["trading"]["instrument_kind"] == structure.instrument_kind.value, market
        assert resolved["trading"]["contract_size"] == structure.contract_size, market
        assert resolved["trading"]["short_margin_pct"] == structure.short_margin_pct, market

        data = resolved["data"]
        raw_data = dict(market_config(market)["data"])
        built = ingest._SOURCE_BUILDERS[data["source"]](raw_data)
        if data["source"] == "raw":
            assert data["adjusted"] == (built.basis == "adjusted"), market  # type: ignore[attr-defined]
        elif data["source"] == "eodhd":
            assert data["adjusted"] == built.adjusted, market  # type: ignore[attr-defined]
        elif data["source"] == "ccxt":
            assert data["exchange"] == built.exchange, market  # type: ignore[attr-defined]
        else:
            # builders for jqdata/polymarket take no config -> resolver adds no defaults
            assert data == raw_data, market


def test_settings_defaults() -> None:
    s = settings()
    # Paper-first default
    assert "paper" in s.alpaca_base_url
    assert str(s.quant_duckdb_path).endswith(".duckdb")


class TestRedactSecrets:
    """A credential must not survive a round trip through an error message (qs-wm55)."""

    def test_the_api_token_value_is_replaced(self) -> None:
        from quant.config import redact_secrets

        url = "https://eodhd.com/api/eod/AAPL.US?api_token=abc123.def456&fmt=json&period=d"

        out = redact_secrets(f"401 Client Error: Unauthorized for url: {url}")

        assert "abc123.def456" not in out
        assert "api_token=***&fmt=json" in out  # the rest of the URL survives — it's diagnostic

    def test_the_other_credential_spellings_are_covered(self) -> None:
        from quant.config import redact_secrets

        out = redact_secrets("?api_key=k1&apikey=k2&access_token=k3&token=k4")

        assert "k1" not in out and "k2" not in out and "k3" not in out and "k4" not in out

    def test_a_prefixed_identifier_is_covered(self) -> None:
        """``EODHD_API_KEY=…`` — the unquoted, upper-case spelling of an **env dump**.

        A word boundary cannot reach it — ``_`` is a word character, so ``\\b`` never matches
        inside ``EODHD_API_KEY`` — which is exactly how this spelling slipped through the
        first cut of the filter.

        This case is *only* the env-dump shape (``env | grep``, a shell echo, a CI log line).
        It used to claim it also covered "a config repr", and it did not: pydantic's real
        ``repr`` emits the lower-case field name **in quotes** (``eodhd_api_key='…'``), a
        shape the value class excluded and this hand-written approximation never produced —
        so the claim was untested and, as it turned out, false (qs-e1nu.18 N3). The repr
        shape is pinned below and, against the genuine ``repr(Settings(...))`` output where
        it cannot drift from pydantic, in ``tests/probes/test_qs_e1nu_18.py``.
        """
        from quant.config import redact_secrets

        out = redact_secrets("Settings(EODHD_API_KEY=s3cr3t-live, tracking_backend=null)")

        assert "s3cr3t-live" not in out
        assert "EODHD_API_KEY=***" in out

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("eodhd_api_key='s3cr3t-live'", "eodhd_api_key='***'"),  # pydantic repr
            ('{"eodhd_api_key": "s3cr3t-live"}', '{"eodhd_api_key": "***"}'),  # JSON
            ("{'api_token': 's3cr3t-live'}", "{'api_token': '***'}"),  # dict repr
            ('api_token="s3cr3t-live"', 'api_token="***"'),  # quoted query param
        ],
    )
    def test_quoted_and_mapping_shapes_are_covered(self, text: str, expected: str) -> None:
        """A credential in quotes, or behind a ``:``, is still a credential.

        The delimiters have to survive so the redacted line stays readable as the JSON /
        repr it was — hence the full expected string here, not just an absence check.
        """
        from quant.config import redact_secrets

        assert redact_secrets(text) == expected

    def test_an_empty_value_is_not_dressed_up_as_a_secret(self) -> None:
        """``eodhd_api_key=''`` stays verbatim: "unset" is a diagnosis worth keeping.

        Redacting it to ``'***'`` would make an *unconfigured* key read as a configured one
        — turning the most common misconfiguration into an invisible one.
        """
        from quant.config import redact_secrets

        assert redact_secrets("Settings(eodhd_api_key='', tracking_backend='null')") == (
            "Settings(eodhd_api_key='', tracking_backend='null')"
        )

    def test_text_without_a_credential_is_returned_verbatim(self) -> None:
        # a filter that rewrites innocent text would corrupt every message it touches
        from quant.config import redact_secrets

        msg = "500 Server Error: for url: https://eodhd.com/api/eod/AAPL.US?fmt=json"

        assert redact_secrets(msg) == msg
