"""Spec for the tsfresh FactorSpec source (quant.alpha.library.load_tsfresh).

tsfresh (Blue Yonder, MIT) ships hundreds of windowed statistical feature
calculators. ``load_tsfresh`` enumerates the *simple* (scalar-returning)
calculators — including their ComprehensiveFCParameters parameter grid — as
FactorSpecs whose ``fn`` is a real rolling-window transform (close -> factor
series), so every spec is computable through compute_ta's per-column path.
Combiner calculators (multi-output) are excluded by construction.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("tsfresh", reason="alphas extra not installed")

from quant.alpha.library import compute_ta, load_tsfresh


def test_load_tsfresh_enumerates_param_grid_with_provenance() -> None:
    specs = load_tsfresh()

    # simple calculators x param grids (excluding the multi-output combiner family)
    assert len(specs) > 150
    assert all(s.family == "tsfresh" for s in specs.values())
    assert all(s.license == "MIT" for s in specs.values())
    assert all(s.inputs == ("close",) for s in specs.values())
    # parameterless calculator present, formula names calculator + window
    kurt = specs["tsfresh_kurtosis"]
    assert "kurtosis" in kurt.formula and "rolling(126)" in kurt.formula
    # parameterized calculators are enumerated per param combo with distinct ids
    autocorr = [n for n in specs if n.startswith("tsfresh_autocorrelation__")]
    assert len(autocorr) >= 2


def test_tsfresh_specs_compute_via_rolling_window() -> None:
    specs = load_tsfresh()
    idx = pd.date_range("2024-01-01", periods=200, freq="D", tz="UTC")
    rng = np.random.default_rng(3)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, size=(200, 2)), axis=0)),
        index=idx,
        columns=["AAA", "BBB"],
    )
    bundle = {"close": close}

    subset = {k: specs[k] for k in ["tsfresh_kurtosis", "tsfresh_mean_abs_change"]}
    feats, skipped = compute_ta(subset, bundle)

    assert skipped == {}
    out = feats["tsfresh_kurtosis"]
    assert out.shape == close.shape
    assert out.iloc[-1].notna().all()  # has values after warmup
    assert out.iloc[:100].isna().all().all()  # all NaN before the 126 window (causal)
