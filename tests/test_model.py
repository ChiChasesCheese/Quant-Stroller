from __future__ import annotations

import numpy as np
import pandas as pd

from quant.model import equal_weight, rank_ic


def _panel(rows: list[list[float]], cols: list[str]) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=len(rows), freq="B", tz="UTC")
    return pd.DataFrame(rows, index=idx, columns=cols)


def test_equal_weight_is_mean_of_zscored_panels() -> None:
    cols = ["X", "Y", "Z"]
    a = _panel([[1.0, 2.0, 3.0], [2.0, 4.0, 6.0]], cols)
    b = _panel([[3.0, 2.0, 1.0], [6.0, 4.0, 2.0]], cols)  # reverse-ranked

    # one panel -> its own cross-sectional z-score (ddof=0)
    one = equal_weight({"a": a})
    assert np.allclose(one.to_numpy(), [[-np.sqrt(1.5), 0.0, np.sqrt(1.5)]] * 2)

    # opposite-ranked panels cancel to zero
    both = equal_weight({"a": a, "b": b})
    assert np.allclose(both.to_numpy(), 0.0)

    # order of the feature dict does not matter
    flipped = equal_weight({"b": b, "a": a})
    assert np.allclose(both.to_numpy(), flipped.to_numpy())


def _rng_panel(n: int, cols: list[str], seed: int) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.normal(size=(n, len(cols))), index=idx, columns=cols)


def test_rank_ic_perfect_and_inverse_and_noise() -> None:
    cols = [f"S{i}" for i in range(8)]
    feat = _rng_panel(40, cols, seed=1)

    # forward return that is a monotone increasing function of the feature -> rank-IC == +1
    same = feat * 2.0 + 1.0
    assert np.allclose(rank_ic(feat, same).to_numpy(), 1.0)

    # a sign-flipped feature -> rank-IC == -1 every date
    assert np.allclose(rank_ic(feat, -feat).to_numpy(), -1.0)

    # an independent panel -> rank-IC averages near zero
    noise = _rng_panel(40, cols, seed=99)
    assert abs(float(rank_ic(feat, noise).mean())) < 0.25


def test_ic_weights_upweights_predictive_downweights_noise() -> None:
    cols = [f"S{i}" for i in range(10)]
    fwd = _rng_panel(200, cols, seed=3)
    good = fwd.copy()  # equals the forward return -> rank-IC == +1 each date (used causally)
    noise = _rng_panel(200, cols, seed=7)

    from quant.model import ic_weights

    w = ic_weights({"good": good, "noise": noise}, fwd, window=60)
    tail = w.dropna()
    assert (tail["good"] > 0).all()  # consistently positive weight on the real signal
    assert tail["good"].mean() > 0.5
    assert tail["noise"].abs().mean() < 0.2  # noise auto-down-weighted toward zero


def test_ic_weight_score_is_predictive() -> None:
    from quant.model import ic_weight

    cols = [f"S{i}" for i in range(12)]
    base = _rng_panel(300, cols, seed=5)
    fwd = base + _rng_panel(300, cols, seed=6) * 0.5  # base predicts next-period return
    noise = _rng_panel(300, cols, seed=7)

    score = ic_weight({"base": base, "noise": noise}, fwd, window=60)
    ic = rank_ic(score, fwd).dropna()
    assert ic.mean() > 0.2  # the combined score predicts forward returns out-of-sample


def test_ic_weight_truncation_invariant() -> None:
    from quant.model import ic_weight

    cols = [f"S{i}" for i in range(10)]
    fwd = _rng_panel(150, cols, seed=3)
    feats = {"a": _rng_panel(150, cols, seed=1), "b": _rng_panel(150, cols, seed=2)}

    full = ic_weight(feats, fwd, window=40)
    cut = full.index[120]
    feats_tr = {k: v.loc[:cut] for k, v in feats.items()}
    trunc = ic_weight(feats_tr, fwd.loc[:cut], window=40)

    # deleting every row after t leaves the score at every date <= t bit-identical
    pd.testing.assert_frame_equal(full.loc[:cut], trunc.loc[:cut])


def test_ic_weight_ignores_future_forward_returns() -> None:
    from quant.model import ic_weight

    cols = [f"S{i}" for i in range(10)]
    fwd = _rng_panel(150, cols, seed=3)
    feats = {"a": _rng_panel(150, cols, seed=1), "b": _rng_panel(150, cols, seed=2)}

    full = ic_weight(feats, fwd, window=40)
    cut = full.index[120]
    fwd2 = fwd.copy()
    fwd2.iloc[120:] = fwd2.iloc[120:] * -7.0 + 3.0  # scramble row t and everything after
    corrupted = ic_weight(feats, fwd2, window=40)

    # the forward return at row t (only observable at t+1) must not touch the score at t
    pd.testing.assert_frame_equal(full.loc[:cut], corrupted.loc[:cut])


def test_rolling_ridge_betas_load_positively_on_signal() -> None:
    from quant.model import rolling_ridge_betas

    cols = [f"S{i}" for i in range(15)]
    a = _rng_panel(300, cols, seed=11)
    b = _rng_panel(300, cols, seed=12)  # irrelevant feature
    fwd = 2.0 * a + _rng_panel(300, cols, seed=13) * 0.5  # return = 2*A + noise

    betas = rolling_ridge_betas({"A": a, "B": b}, fwd, train=60, refit=20, alpha=1.0)
    oos = betas.dropna()
    assert (oos["A"] > 0).all()  # learns A's sign out-of-sample
    assert oos["A"].mean() > 3.0 * oos["B"].abs().mean()  # and ignores the irrelevant feature


def test_rolling_ridge_score_is_predictive() -> None:
    from quant.model import rolling_ridge

    cols = [f"S{i}" for i in range(15)]
    a = _rng_panel(300, cols, seed=11)
    b = _rng_panel(300, cols, seed=12)
    fwd = 2.0 * a + _rng_panel(300, cols, seed=13) * 0.5

    score = rolling_ridge({"A": a, "B": b}, fwd, train=60, refit=20, alpha=1.0)
    ic = rank_ic(score, fwd).dropna()
    assert ic.mean() > 0.3  # out-of-sample score predicts forward returns


def test_rolling_ridge_truncation_invariant() -> None:
    from quant.model import rolling_ridge

    cols = [f"S{i}" for i in range(12)]
    fwd = _rng_panel(220, cols, seed=21)
    feats = {"A": _rng_panel(220, cols, seed=22), "B": _rng_panel(220, cols, seed=23)}

    full = rolling_ridge(feats, fwd, train=60, refit=20, alpha=1.0)
    cut = full.index[160]
    feats_tr = {k: v.loc[:cut] for k, v in feats.items()}
    trunc = rolling_ridge(feats_tr, fwd.loc[:cut], train=60, refit=20, alpha=1.0)

    # a fit at date t does not use t+ data: truncating after t leaves score.loc[:t] identical
    pd.testing.assert_frame_equal(full.loc[:cut], trunc.loc[:cut])


def test_rolling_ridge_ignores_future_forward_returns() -> None:
    from quant.model import rolling_ridge

    cols = [f"S{i}" for i in range(12)]
    fwd = _rng_panel(220, cols, seed=21)
    feats = {"A": _rng_panel(220, cols, seed=22), "B": _rng_panel(220, cols, seed=23)}

    full = rolling_ridge(feats, fwd, train=60, refit=20, alpha=1.0)
    cut = full.index[100]  # a refit boundary (train=60, refit=20)
    fwd2 = fwd.copy()
    fwd2.iloc[100:] = fwd2.iloc[100:] * -5.0 + 2.0  # scramble row t and the future
    corrupted = rolling_ridge(feats, fwd2, train=60, refit=20, alpha=1.0)

    # the forward return at row t (observable only at t+1) must not enter the fit used at t
    pd.testing.assert_frame_equal(full.loc[:cut], corrupted.loc[:cut])


def test_rolling_ridge_embargo_excludes_unrealized_targets() -> None:
    """With an h-day forward target, the last h-1 pre-fit rows' targets are unrealized at the
    fit date; embargo=h-1 must exclude them (scrambling those targets changes nothing)."""
    from quant.model import rolling_ridge_betas

    cols = [f"S{i}" for i in range(12)]
    fwd = _rng_panel(220, cols, seed=31)
    feats = {"A": _rng_panel(220, cols, seed=32), "B": _rng_panel(220, cols, seed=33)}
    h = 5

    base = rolling_ridge_betas(feats, fwd, train=60, refit=20, alpha=1.0, embargo=h - 1)
    fwd2 = fwd.copy()
    # scramble ONLY the embargoed band before a refit boundary t=100: rows 96..99
    fwd2.iloc[100 - (h - 1) : 100] = fwd2.iloc[100 - (h - 1) : 100] * -9.0 + 5.0
    scrambled = rolling_ridge_betas(feats, fwd2, train=60, refit=20, alpha=1.0, embargo=h - 1)
    cut = base.index[119]  # betas from the t=100 fit, before the next refit at 120
    pd.testing.assert_frame_equal(base.loc[:cut], scrambled.loc[:cut])

    # sanity: WITHOUT the embargo the same scramble does leak into the t=100 fit
    leaky = rolling_ridge_betas(feats, fwd2, train=60, refit=20, alpha=1.0, embargo=0)
    clean = rolling_ridge_betas(feats, fwd, train=60, refit=20, alpha=1.0, embargo=0)
    assert not leaky.loc[:cut].equals(clean.loc[:cut])
