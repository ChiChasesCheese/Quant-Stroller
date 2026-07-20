"""quant.risk.market — the yaml ``risk:`` block -> per-market F1 exposures bridge."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.risk.exposures import style_exposures
from quant.risk.market import market_exposures


def _close(n: int = 500, cols: int = 8, seed: int = 0, freq: str = "D") -> pd.DataFrame:
    idx = pd.date_range("2022-01-01", periods=n, freq=freq, tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def test_crypto_gets_365_based_windows() -> None:
    # crypto trades 365d/yr: its "12-1 momentum" must be 365/30 bars, not 252/21
    close = _close()
    got = market_exposures("crypto.spot", close)
    expected = style_exposures(
        close,
        mom_lookback=365,
        mom_gap=30,
        reversal_window=30,
        vol_window=90,
        beta_window=365,
        liquidity_window=90,
        market_intercept=True,
    )
    pd.testing.assert_frame_equal(got["momentum"], expected["momentum"])
    pd.testing.assert_frame_equal(got["volatility"], expected["volatility"])
    # ... and differs from the US 252/21 defaults
    us_style = style_exposures(close, market_intercept=True)
    assert not got["momentum"].equals(us_style["momentum"])


def test_us_gets_252_based_windows() -> None:
    close = _close()
    got = market_exposures("us.stock", close)
    expected = style_exposures(
        close,
        mom_lookback=252,
        mom_gap=21,
        reversal_window=21,
        vol_window=60,
        beta_window=252,
        liquidity_window=60,
        market_intercept=True,
    )
    for name in ("momentum", "short_reversal", "volatility", "beta"):
        pd.testing.assert_frame_equal(got[name], expected[name])


def test_market_intercept_honored_from_yaml() -> None:
    # all four committed market yamls turn the intercept on: a constant-1.0 "market" column
    got = market_exposures("crypto.spot", _close(n=100))
    assert "market" in got
    assert (got["market"] == 1.0).all().all()


def test_missing_risk_block_falls_back_to_defaults(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # a market yaml without a risk: block -> the historical style_exposures defaults,
    # byte-for-byte (backward compatible; also covers `risk:` present but empty -> None)
    import quant.risk.market as mkt

    monkeypatch.setattr(mkt, "market_config", lambda market: {"market": market, "risk": None})
    close = _close()
    got = market_exposures("no.block", close)
    expected = style_exposures(close)  # current defaults, no intercept
    assert set(got) == set(expected)
    for name in expected:
        pd.testing.assert_frame_equal(got[name], expected[name])


def test_volume_enables_liquidity_factor() -> None:
    close = _close()
    volume = close * 0.0 + 1_000.0
    got = market_exposures("us.stock", close, volume=volume)
    assert "liquidity" in got
    assert "liquidity" not in market_exposures("us.stock", close)


def test_style_factors_list_filters_output(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import quant.risk.market as mkt

    monkeypatch.setattr(
        mkt,
        "market_config",
        lambda market: {"risk": {"style_factors": ["momentum"], "market_intercept": True}},
    )
    got = market_exposures("xx.yy", _close(n=100))
    assert set(got) == {"momentum", "market"}  # intercept rides along, spreads filtered


def test_unknown_market_raises_like_market_config() -> None:
    import pytest

    from quant.config import market_config
    from quant.risk.market import risk_config

    with pytest.raises(FileNotFoundError):
        market_config("nope.nope")
    with pytest.raises(FileNotFoundError):
        risk_config("nope.nope")
    with pytest.raises(FileNotFoundError):
        market_exposures("nope.nope", _close(n=50))


def test_risk_config_exposes_min_names() -> None:
    from quant.risk.market import risk_config

    for market in ("us.stock", "cn.stock", "crypto.spot", "fx.spot"):
        assert int(risk_config(market)["min_names"]) == 20


def test_shares_outstanding_adds_size_factor() -> None:
    close = _close()
    shares = pd.Series({c: 1e9 * (i + 1) for i, c in enumerate(close.columns)})
    got = market_exposures("us.stock", close, shares_outstanding=shares)
    assert "size" in got
    assert "size" not in market_exposures("us.stock", close)  # off without shares


def test_shares_outstanding_also_adds_nonlinear_size() -> None:
    # size's Barra companion rides in whenever size does, and survives the style_factors whitelist
    close = _close()
    shares = pd.Series({c: 1e9 * (i + 1) for i, c in enumerate(close.columns)})
    got = market_exposures("us.stock", close, shares_outstanding=shares)
    assert "nonlinear_size" in got
    assert "nonlinear_size" not in market_exposures("us.stock", close)


def test_sector_map_adds_industry_dummies() -> None:
    close = _close()
    sector_map = {c: ("Tech" if i % 2 == 0 else "Energy") for i, c in enumerate(close.columns)}
    got = market_exposures("us.stock", close, sector_map=sector_map)
    assert {"sector_Tech", "sector_Energy"} <= set(got)
    assert not any(k.startswith("sector_") for k in market_exposures("us.stock", close))


def test_size_and_sector_survive_style_factors_filter() -> None:
    # us.stock yaml has an explicit style_factors whitelist; size/sector are additive and must
    # NOT be filtered out by it (only style spreads are whitelisted)
    close = _close()
    shares = pd.Series({c: 1e9 * (i + 1) for i, c in enumerate(close.columns)})
    sector_map = {c: ("Tech" if i % 2 == 0 else "Energy") for i, c in enumerate(close.columns)}
    got = market_exposures("us.stock", close, shares_outstanding=shares, sector_map=sector_map)
    assert "size" in got and "market" in got
    assert {"sector_Tech", "sector_Energy"} <= set(got)


def test_no_shares_no_sector_is_byte_identical() -> None:
    # backward compatibility: without the new args, output is exactly as before
    close = _close()
    before = market_exposures("us.stock", close)
    after = market_exposures("us.stock", close, shares_outstanding=None, sector_map=None)
    assert set(before) == set(after)
    for name in before:
        pd.testing.assert_frame_equal(before[name], after[name])


def test_size_decile_kwarg_adds_dummies_and_survives_whitelist() -> None:
    close = _close(n=100, cols=20)
    shares = pd.Series({c: 1e9 * (i + 1) for i, c in enumerate(close.columns)})
    got = market_exposures("us.stock", close, shares_outstanding=shares, size_decile=True)
    assert {f"size_decile_{i}" for i in range(10)} <= set(got)
    # default off keeps prior size+NLS path
    assert not any(
        k.startswith("size_decile_")
        for k in market_exposures("us.stock", close, shares_outstanding=shares)
    )


def test_size_decile_yaml_flag(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import quant.risk.market as mkt

    monkeypatch.setattr(
        mkt,
        "market_config",
        lambda market: {
            "risk": {
                "style_factors": ["momentum"],
                "market_intercept": True,
                "size_decile": True,
                "n_size_deciles": 5,
            }
        },
    )
    close = _close(n=80, cols=20)
    shares = pd.Series({c: 1e8 * (i + 1) for i, c in enumerate(close.columns)})
    got = market_exposures("xx.yy", close, shares_outstanding=shares)
    assert {f"size_decile_{i}" for i in range(5)} <= set(got)
    assert "size" in got and "nonlinear_size" in got and "market" in got
