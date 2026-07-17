from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.features import cs_rank, cs_zscore, lag, neutralize, winsorize


def _panel(n: int = 8, cols: int = 5, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        rng.normal(0, 1, (n, cols)),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def test_cs_zscore_rows_mean_zero() -> None:
    z = cs_zscore(_panel())
    # each cross-section (row) is centered: mean ~ 0
    assert np.allclose(z.mean(axis=1).to_numpy(), 0.0, atol=1e-9)


def test_cs_zscore_robust_to_outlier() -> None:
    # one wild outlier column should not blow up the scale (rank-based => bounded)
    p = _panel(cols=6)
    p.iloc[:, 0] = 1e9  # extreme outlier in one name
    z = cs_zscore(p)
    # rank-based z-score is bounded regardless of the outlier magnitude
    assert z.abs().max().max() < 5.0
    assert np.isfinite(z.to_numpy()).all()


def test_cs_rank_in_unit_interval_and_preserves_order() -> None:
    p = pd.DataFrame(
        [[10.0, 30.0, 20.0, 40.0]],
        index=pd.date_range("2020-01-01", periods=1, tz="UTC"),
        columns=list("ABCD"),
    )
    r = cs_rank(p)
    # ranks live in [0, 1]
    assert (r.to_numpy() >= 0).all() and (r.to_numpy() <= 1).all()
    # smallest value gets the lowest rank, largest the highest
    row = r.iloc[0]
    assert row["A"] < row["C"] < row["B"] < row["D"]
    assert row["D"] == 1.0 and row["A"] == 0.0


def test_cs_rank_ignores_nan() -> None:
    p = pd.DataFrame(
        [[1.0, np.nan, 3.0]],
        index=pd.date_range("2020-01-01", periods=1, tz="UTC"),
        columns=list("ABC"),
    )
    r = cs_rank(p)
    assert np.isnan(r.iloc[0]["B"])  # missing name stays missing
    assert r.iloc[0]["A"] == 0.0 and r.iloc[0]["C"] == 1.0


def test_neutralize_self_residual_zero() -> None:
    # regressing a factor on itself leaves nothing: residual ~ 0 everywhere
    x = _panel(n=10, cols=8, seed=1)
    resid = neutralize(x, by=x)
    assert np.allclose(resid.to_numpy(), 0.0, atol=1e-9)


def test_neutralize_removes_by_exposure() -> None:
    # y is driven by x (y = 2x + indep noise); after neutralizing, the residual
    # should be (cross-sectionally) decorrelated from x
    x = _panel(n=30, cols=40, seed=2)
    noise = _panel(n=30, cols=40, seed=3)
    y = 2.0 * x + noise
    resid = neutralize(y, by=x)
    # pool the cross-sections and check the by-exposure is gone
    corr = np.corrcoef(resid.to_numpy().ravel(), x.to_numpy().ravel())[0, 1]
    assert abs(corr) < 0.05


def test_neutralize_by_unrelated_barely_changes() -> None:
    # neutralizing by an independent factor only removes the (tiny) chance
    # overlap: the residual stays almost identical to the demeaned original
    y = _panel(n=30, cols=150, seed=4)
    unrelated = _panel(n=30, cols=150, seed=5)
    resid = neutralize(y, by=unrelated)
    demeaned = y.sub(y.mean(axis=1), axis=0)
    corr = np.corrcoef(resid.to_numpy().ravel(), demeaned.to_numpy().ravel())[0, 1]
    assert corr > 0.99


def test_winsorize_clips_extremes_keeps_middle() -> None:
    p = pd.DataFrame(
        [list(range(11))],  # 0,1,...,10
        index=pd.date_range("2020-01-01", periods=1, tz="UTC"),
        columns=[f"S{i}" for i in range(11)],
    )
    w = winsorize(p, p=0.1).iloc[0]
    # 10th/90th pctile of 0..10 are 1 and 9 -> extremes pulled in
    assert w["S0"] == 1.0  # min clipped up to the 10th pctile
    assert w["S10"] == 9.0  # max clipped down to the 90th pctile
    # the interior is left untouched
    assert list(w.iloc[1:-1].to_numpy()) == list(range(1, 10))


def test_winsorize_ignores_nan() -> None:
    p = pd.DataFrame(
        [[np.nan, *range(10)]],
        index=pd.date_range("2020-01-01", periods=1, tz="UTC"),
        columns=[f"S{i}" for i in range(11)],
    )
    w = winsorize(p, p=0.1).iloc[0]
    assert np.isnan(w["S0"])  # missing stays missing, not clipped to a bound


def test_lag_row_t_equals_old_row_t_minus_n() -> None:
    p = _panel(n=6, cols=3, seed=7)
    lagged = lag(p, n=2)
    # the first n rows have no past data yet -> NaN (causality enforced)
    assert lagged.iloc[:2].isna().all().all()
    # row t now carries the values that used to live at row t-2
    assert np.array_equal(lagged.iloc[5].to_numpy(), p.iloc[3].to_numpy())
    assert np.array_equal(lagged.iloc[2].to_numpy(), p.iloc[0].to_numpy())
    # index/columns are preserved (only the contents move down)
    assert lagged.index.equals(p.index)
    assert list(lagged.columns) == list(p.columns)


def test_lag_default_is_one() -> None:
    p = _panel(n=4, cols=2, seed=8)
    lagged = lag(p)
    assert np.array_equal(lagged.iloc[3].to_numpy(), p.iloc[2].to_numpy())


def test_transforms_compose_into_one_causal_pipeline() -> None:
    # Concentration check: the transforms that research/*.py used to hand-roll
    # per script (zscore / rank / neutralize / winsorize / lag) now compose
    # behind one narrow interface into a single causal feature pipeline.
    raw = _panel(n=40, cols=30, seed=9)
    beta = _panel(n=40, cols=30, seed=10)
    signal = lag(cs_zscore(neutralize(winsorize(raw, p=0.02), by=beta)), n=1)
    # causal: the first row carries no tradable info (lagged off the front)
    assert signal.iloc[0].isna().all()
    # the live cross-sections are centered (z-scored) and finite
    live = signal.iloc[1:]
    assert np.allclose(live.mean(axis=1).to_numpy(), 0.0, atol=1e-9)
    assert np.isfinite(live.to_numpy()).all()


def test_public_transforms_are_re_exported() -> None:
    # the narrow interface is reachable from the package root
    import quant.alpha as alpha

    for fn in ("cs_zscore", "cs_rank", "neutralize", "winsorize", "lag"):
        assert hasattr(alpha, fn)
