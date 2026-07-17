from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.overfitting import probability_of_backtest_overfitting as pbo


def _matrix(cols: dict[str, np.ndarray]) -> pd.DataFrame:
    n = len(next(iter(cols.values())))
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(cols, index=idx)


def test_pbo_low_when_one_config_has_genuine_skill() -> None:
    rng = np.random.default_rng(0)
    n = 2000
    cols = {"skill": rng.normal(0.0012, 0.01, n)}  # persistent edge (Sharpe ~1.9)
    cols.update({f"noise{i}": rng.normal(0.0, 0.01, n) for i in range(9)})
    res = pbo(_matrix(cols), n_splits=8)
    assert res["pbo"] < 0.2  # the IS-best stays good OOS -> low overfit probability


def test_pbo_high_when_selecting_among_skill_less_configs() -> None:
    # all configs are pure noise: picking the IS-best is pure overfitting, and on a fixed
    # realized series the IS-best's high IS mean forces a low OOS mean (IS+OOS sum to ~0) ->
    # it reverses OOS -> PBO near 1. This is exactly what PBO is meant to flag.
    rng = np.random.default_rng(1)
    n = 2000
    cols = {f"c{i}": rng.normal(0.0, 0.01, n) for i in range(10)}
    res = pbo(_matrix(cols), n_splits=8)
    assert res["pbo"] > 0.8  # selecting the best of noise -> high overfit probability


def test_pbo_reports_shape() -> None:
    rng = np.random.default_rng(2)
    m = _matrix({f"c{i}": rng.normal(0, 0.01, 1000) for i in range(6)})
    res = pbo(m, n_splits=6)
    assert set(res) >= {"pbo", "n_splits", "n_configs"}
    assert res["n_configs"] == 6 and 0.0 <= res["pbo"] <= 1.0
