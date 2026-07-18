"""Spec for the Alpha-Jungle operator DSL (quant.alpha.alpha_jungle).

The evaluator is the reusable half of the AAAI2026 Alpha-Jungle paper (arXiv:2505.11122):
it turns an LLM-emitted formula STRING into a factor panel. These tests pin (a) operator
semantics against hand-computed values, (b) the safety/causality gate that refuses anything
off the allowlist, and (c) that all six paper-seed alphas evaluate to a well-formed panel.
Synthetic panels only — zero network, deterministic.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.jungle import (
    ALPHA_JUNGLE_SEEDS,
    AlphaJungleError,
    evaluate,
    seed_factor,
    with_vwap,
)


def _panels(n_days: int = 80, n_names: int = 6, seed: int = 0) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n_days, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (n_days, n_names)), axis=0), index=idx, columns=cols
    )
    high = close + rng.uniform(0, 2, (n_days, n_names))
    low = close - rng.uniform(0, 2, (n_days, n_names))
    open_ = close.shift(1).fillna(close.iloc[0])
    volume = pd.DataFrame(rng.uniform(1e6, 5e6, (n_days, n_names)), index=idx, columns=cols)
    return {"open": open_, "high": high, "low": low, "close": close, "volume": volume}


# ------------------------------------------------------------------- operators
def test_ma_matches_rolling_mean() -> None:
    p = _panels()
    got = evaluate("Ma(close, 5)", p)
    expected = p["close"].rolling(5).mean()
    pd.testing.assert_frame_equal(got, expected)


def test_pct_is_percent_change_over_window() -> None:
    p = _panels()
    got = evaluate("Pct(close, 20)", p)
    expected = p["close"].pct_change(20, fill_method=None)
    pd.testing.assert_frame_equal(got, expected)


def test_zscore_is_rolling_standardized() -> None:
    p = _panels()
    got = evaluate("Zscore(close, 30)", p)
    mean = p["close"].rolling(30).mean()
    std = p["close"].rolling(30).std()
    pd.testing.assert_frame_equal(got, (p["close"] - mean) / std)


def test_arithmetic_and_field_difference() -> None:
    p = with_vwap(_panels())
    got = evaluate("close - vwap", p)
    pd.testing.assert_frame_equal(got, p["close"] - p["vwap"])


def test_rank_is_cross_sectional_and_bounded() -> None:
    p = _panels()
    r = evaluate("Rank(close)", p)
    # last row is fully populated -> ranks are the 0..1 percentile within that date
    row = r.iloc[-1]
    assert row.min() > 0 and row.max() <= 1.0
    assert row.is_monotonic_increasing == p["close"].iloc[-1].rank(pct=True).is_monotonic_increasing


# --------------------------------------------------------------- causality gate
def test_time_series_op_is_causal_truncation_invariant() -> None:
    """A value at date t must not change when future rows are appended/removed."""
    p = _panels(n_days=120)
    full = evaluate("Std(close - vwap, 25) / Std(vwap, 40)", with_vwap(p))
    cut = 90
    truncated = {k: v.iloc[:cut] for k, v in p.items()}
    partial = evaluate("Std(close - vwap, 25) / Std(vwap, 40)", with_vwap(truncated))
    pd.testing.assert_frame_equal(full.iloc[:cut], partial, check_freq=False)


# ------------------------------------------------------------------ safety gate
def test_rejects_unknown_operator() -> None:
    with pytest.raises(AlphaJungleError, match="unknown operator"):
        evaluate("Frobnicate(close, 5)", _panels())


def test_rejects_unknown_field() -> None:
    with pytest.raises(AlphaJungleError, match="unknown name"):
        evaluate("Ma(pe_ratio, 5)", _panels())


def test_rejects_attribute_access() -> None:
    # a method call like ``close.rolling(5)`` is refused (its func is not an allowlisted op)
    with pytest.raises(AlphaJungleError, match=r"attribute|operator"):
        evaluate("close.rolling(5)", _panels())


def test_rejects_statements_and_calls_to_builtins() -> None:
    with pytest.raises(AlphaJungleError):
        evaluate("__import__('os')", _panels())


def test_rejects_compare_and_ifexp() -> None:
    """Catch-all: ternary / comparisons are not in the jungle grammar."""
    with pytest.raises(AlphaJungleError, match="unsupported syntax"):
        evaluate("close if volume > 0 else volume", _panels())
    with pytest.raises(AlphaJungleError, match="unsupported syntax"):
        evaluate("close > volume", _panels())


def test_scalar_result_is_rejected() -> None:
    with pytest.raises(AlphaJungleError, match="scalar"):
        evaluate("3 + 4", _panels())


# ------------------------------------------------ dynamic field allowlist (qs-sr1)
# The allowlist a formula validates against is the bundle's own keys (see dsl.evaluate),
# not the module-level DATA_FIELDS tuple — an OHLCV bundle behaves exactly as before, a
# cross-modal bundle additionally admits its fundamental / short / macro panels by name.
def test_extra_bundle_field_resolves_as_formula_field() -> None:
    """A non-OHLCV panel present in the bundle (e.g. a fundamental ``pe``) is a valid
    formula field. This is the keystone that lets the miner reach past price/volume:
    the allowlist is the bundle's own keys, not a hardcoded OHLCV tuple."""
    p = _panels()
    p["pe"] = p["close"] / 5.0  # any (dates x names) panel keyed by a new name
    # bare field reference resolves to the panel -> the dynamic allowlist admits it
    pd.testing.assert_frame_equal(evaluate("pe", p), p["pe"])
    # and it composes with operators / other fields
    pd.testing.assert_frame_equal(evaluate("close - pe", p), p["close"] - p["pe"])


def test_cross_modal_field_is_gated_on_bundle_presence() -> None:
    """``pe`` is only a valid name when the bundle actually carries it — an absent
    field still fails loud (no silent NaN, no lookahead into data we don't have)."""
    with pytest.raises(AlphaJungleError, match="unknown name"):
        evaluate("Rank(pe)", _panels())  # OHLCV-only bundle: no `pe`


def test_ohlcv_only_bundle_behaviour_is_unchanged() -> None:
    """Back-compat: with an OHLCV bundle the allowed set is exactly the old DATA_FIELDS
    (+ derived vwap/open_), so a stray non-bundle name is refused as before."""
    with pytest.raises(AlphaJungleError, match="unknown name"):
        evaluate("Ma(turnover, 5)", _panels())


# ---------------------------------------------------------------- vwap proxy
def test_with_vwap_typical_price_proxy() -> None:
    p = _panels()
    out = with_vwap(p)
    expected = (p["high"] + p["low"] + p["close"]) / 3.0
    pd.testing.assert_frame_equal(out["vwap"], expected)


def test_with_vwap_prefers_amount_over_proxy() -> None:
    p = _panels()
    p["amount"] = p["close"] * p["volume"]
    out = with_vwap(p)
    pd.testing.assert_frame_equal(out["vwap"], p["amount"] / p["volume"])


# ---------------------------------------------------------------- seed alphas
@pytest.mark.parametrize("name", sorted(ALPHA_JUNGLE_SEEDS))
def test_every_seed_alpha_evaluates_to_a_panel(name: str) -> None:
    p = _panels(n_days=120)
    fac = seed_factor(name, p)
    assert isinstance(fac, pd.DataFrame)
    assert fac.shape == p["close"].shape
    # a real factor must produce some finite values once its longest window warms up
    assert np.isfinite(fac.to_numpy()).any()


def test_seed_factor_unknown_name() -> None:
    with pytest.raises(KeyError):
        seed_factor("not_a_seed", _panels())
