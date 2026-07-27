from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.overfitting import _col_sharpe, cpcv_pbo
from quant.experiment.overfitting import probability_of_backtest_overfitting as pbo


def _matrix(cols: dict[str, np.ndarray]) -> pd.DataFrame:
    n = len(next(iter(cols.values())))
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(cols, index=idx)


def _losers_plus_cash(seed: int = 7, n: int = 800) -> pd.DataFrame:
    """Four genuinely loss-making configs plus one inert "cash" column (all-zero pnl).

    The cash column has zero variance, so its Sharpe is undefined: it is not a config that
    beat the others, it is the *absence* of a config. Any sweep whose grid contains a cell
    that degenerates to a flat book (no names pass the filter, weights collapse to zero)
    produces exactly this column."""
    rng = np.random.default_rng(seed)
    cols = {f"live{i}": rng.normal(-0.0030, 0.01, n) for i in range(4)}
    cols["cash"] = np.zeros(n)
    return _matrix(cols)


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


def test_zero_variance_column_scores_minus_inf_not_zero() -> None:
    # A column with no variance has an UNDEFINED Sharpe. Scoring it 0.0 silently promotes it
    # above every loss-making config, so the IS-argmax picks "hold cash" and PBO then measures
    # the rank stability of cash instead of the sweep. -inf keeps it out of the argmax.
    block = pd.DataFrame({"live": [-0.02, -0.01, -0.03, -0.02], "cash": [0.0] * 4})
    scores = _col_sharpe(block)
    assert scores["cash"] == float("-inf")
    assert scores.idxmax() == "live"


def test_inert_cash_column_does_not_zero_out_pbo() -> None:
    # Reproduction of the audit finding: 4 all-negative configs + 1 constant-zero column ->
    # pbo == 0.0, because the cash column is the IS-best on every split AND the OOS-best.
    # Ground truth: adding a column that does not trade cannot make a sweep of losers
    # LESS overfit, so the reported PBO must match the same sweep without that column.
    m = _losers_plus_cash()
    with_cash = float(pbo(m, n_splits=8)["pbo"])
    without_cash = float(pbo(m.drop(columns=["cash"]), n_splits=8)["pbo"])
    assert without_cash > 0.25  # selecting the best of 4 losers is largely luck
    assert with_cash == pytest.approx(without_cash, abs=0.1)
    # the CPCV estimator shares the same scorer and had the same collapse (pbo == 0.0)
    assert float(cpcv_pbo(m)["pbo"]) == pytest.approx(
        float(cpcv_pbo(m.drop(columns=["cash"]))["pbo"]), abs=0.1
    )


def test_pbo_reports_shape() -> None:
    rng = np.random.default_rng(2)
    m = _matrix({f"c{i}": rng.normal(0, 0.01, 1000) for i in range(6)})
    res = pbo(m, n_splits=6)
    assert set(res) >= {"pbo", "n_splits", "n_configs"}
    assert res["n_configs"] == 6 and 0.0 <= res["pbo"] <= 1.0


def test_tiny_grids_are_flagged_as_below_rank_resolution() -> None:
    # PBO is a statement about the OOS RANK of the IS-best among n configs, so its whole
    # resolution is 1/(n+1). On a 4-cell grid every lambda is one of 4 values and the reported
    # PBO is a 5-step staircase — it was presented as a clean "tools agree" number. The report
    # must carry that limitation, not leave the reader to infer it from n_configs.
    rng = np.random.default_rng(3)
    tiny = _matrix({f"c{i}": rng.normal(0, 0.01, 800) for i in range(4)})
    res = pbo(tiny, n_splits=8)
    assert res["pbo_rank_resolution"] == pytest.approx(1 / 5)
    assert res["pbo_interpretable"] is False

    big = _matrix({f"c{i}": rng.normal(0, 0.01, 800) for i in range(10)})
    assert pbo(big, n_splits=8)["pbo_interpretable"] is True
    assert cpcv_pbo(tiny)["pbo_interpretable"] is False
    assert cpcv_pbo(big)["pbo_interpretable"] is True
