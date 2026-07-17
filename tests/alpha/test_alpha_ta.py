"""Spec for the ta-library FactorSpec source (quant.alpha.library.load_ta / compute_ta).

The community ``ta`` package (bukosabino, MIT — pure pandas, numpy2-safe) supplies
~40 classic indicators. ``load_ta`` enumerates its momentum/trend/volatility/volume
function APIs programmatically (no hand transcription) into tagged FactorSpecs;
``compute_ta`` runs them column-by-column over our wide OHLCV bundle, reporting
failures per spec instead of raising.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("ta", reason="alphas extra not installed")

from quant.alpha.library import FactorSpec, compute_ta, load_ta


def _bundle(n: int = 160, cols: tuple[str, ...] = ("AAA", "BBB")) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(7)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, size=(n, len(cols))), axis=0)),
        index=idx,
        columns=list(cols),
    )
    high = close * 1.01
    low = close * 0.99
    open_ = close.shift(1).fillna(close)
    volume = pd.DataFrame(
        rng.integers(1_000, 5_000, size=(n, len(cols))).astype(float),
        index=idx,
        columns=list(cols),
    )
    return {"open": open_, "high": high, "low": low, "close": close, "volume": volume}


def test_load_ta_enumerates_specs_with_provenance() -> None:
    specs = load_ta()

    assert len(specs) > 30
    rsi = specs["ta_momentum_rsi"]
    assert rsi.family == "ta_momentum"
    assert rsi.license == "MIT"
    assert "bukosabino" in rsi.source
    assert rsi.inputs == ("close",)
    # OHLC(V) multi-input indicators survive the required-params filter
    assert "ta_volatility_average_true_range" in specs
    assert set(specs["ta_volatility_average_true_range"].inputs) == {"high", "low", "close"}
    # every spec's required inputs are only raw panels we can supply
    for spec in specs.values():
        assert set(spec.inputs) <= {"open", "high", "low", "close", "volume"}


def test_compute_ta_runs_wide_and_keeps_shape() -> None:
    specs = load_ta()
    subset = {k: specs[k] for k in ["ta_momentum_rsi", "ta_volatility_average_true_range"]}
    bundle = _bundle()

    feats, skipped = compute_ta(subset, bundle)

    assert skipped == {}
    rsi = feats["ta_momentum_rsi"]
    assert rsi.shape == bundle["close"].shape
    assert list(rsi.columns) == ["AAA", "BBB"]
    tail = rsi.iloc[30:]
    assert ((tail >= 0) & (tail <= 100)).all().all()


def test_compute_ta_reports_failures_per_spec() -> None:
    def boom(close: pd.Series) -> pd.Series:
        raise ValueError("synthetic failure")

    bad = FactorSpec(
        name="ta_bad",
        fn=boom,
        inputs=("close",),
        family="ta_momentum",
        source="test",
        license="MIT",
        formula="",
    )

    feats, skipped = compute_ta({"ta_bad": bad}, _bundle())

    assert feats == {}
    assert "synthetic failure" in skipped["ta_bad"]
