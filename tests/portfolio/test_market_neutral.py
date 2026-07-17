"""Spec for the market-neutral overlay helpers + the hedge-leg exemption from cn no-short.

These pin the behaviors the deployable guidance-PEAD hedge depends on, with synthetic data
(zero network, zero mocks):

* ``beta_decompose`` recovers a known market beta and reports the beta-stripped residual Sharpe.
* ``dollar_neutral_overlay`` (the pre-registered hedge) zeroes a pure-beta book and keeps a
  pure-alpha book untouched — the whole discriminant in one function.
* ``rolling_beta_overlay`` is strictly causal (a later observation never changes an earlier
  hedged value).
* ``run_experiment(market="cn.stock", hedge_cols=(...))`` EXEMPTS the hedge column from the
  no-short enforce — the negative index-futures leg survives instead of being clipped to zero
  (the historical bug: hedge_cols exempted the gate but the construct clip still killed the leg).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment
from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book
from quant.experiment.market_neutral import (
    ann_sharpe,
    beta_decompose,
    dollar_neutral_overlay,
    rolling_beta_overlay,
)


def _mkt(n: int = 600, seed: int = 0) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(rng.normal(0.0004, 0.011, n), index=idx, name="mkt")


def test_beta_decompose_recovers_known_beta() -> None:
    mkt = _mkt()
    rng = np.random.default_rng(1)
    idio = pd.Series(rng.normal(0.0, 0.004, len(mkt)), index=mkt.index)
    book = 1.30 * mkt + idio
    out = beta_decompose(book, mkt)
    assert abs(out["beta"] - 1.30) < 0.05
    assert out["r2"] > 0.8  # mostly market
    assert 0.9 < out["corr"] < 1.0


def test_beta_decompose_reports_stripped_residual_sharpe() -> None:
    mkt = _mkt()
    # a positive-drift alpha stream orthogonal to the market -> survives beta strip
    rng = np.random.default_rng(2)
    alpha = pd.Series(rng.normal(0.0006, 0.003, len(mkt)), index=mkt.index)
    book = 0.8 * mkt + alpha
    out = beta_decompose(book, mkt)
    assert abs(out["beta"] - 0.8) < 0.05
    # residual Sharpe = the beta-stripped (book - beta*mkt) stream's annualized Sharpe ~= alpha's
    assert abs(out["resid_sharpe"] - ann_sharpe(alpha)) < 0.3
    assert out["resid_sharpe"] > 0.5


def test_dollar_neutral_overlay_zeroes_pure_beta() -> None:
    mkt = _mkt()
    hedged = dollar_neutral_overlay(mkt, mkt)  # book IS the index -> short cancels it
    assert float(hedged.abs().max()) < 1e-12


def test_dollar_neutral_overlay_keeps_pure_alpha() -> None:
    mkt = _mkt()
    rng = np.random.default_rng(3)
    alpha = pd.Series(rng.normal(0.0006, 0.003, len(mkt)), index=mkt.index)
    book = mkt + alpha  # unit-beta book
    hedged = dollar_neutral_overlay(book, mkt)  # short 1x index
    pd.testing.assert_series_equal(hedged, alpha, check_names=False)


def test_rolling_beta_overlay_is_causal() -> None:
    mkt = _mkt(n=400)
    rng = np.random.default_rng(4)
    book = 1.1 * mkt + pd.Series(rng.normal(0, 0.003, len(mkt)), index=mkt.index)
    full = rolling_beta_overlay(book, mkt, window=60, min_periods=30)
    # truncating the future must not change any already-emitted hedged value
    k = 250
    trunc = rolling_beta_overlay(book.iloc[:k], mkt.iloc[:k], window=60, min_periods=30)
    common = full.index.intersection(trunc.index)
    pd.testing.assert_series_equal(full.loc[common], trunc.loc[common], check_names=False)


def _beta_bundle(n: int = 520, seed: int = 7) -> tuple[dict[str, pd.DataFrame], pd.Series]:
    """4 heavily market-beta stocks + a synthetic equal-weight index column to short."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    mkt_ret = pd.Series(rng.normal(0.0003, 0.012, n), index=idx)
    codes = ["000001.XSHE", "000002.XSHE", "600000.XSHG", "600004.XSHG"]
    rets = {c: 1.0 * mkt_ret + pd.Series(rng.normal(0, 0.004, n), index=idx) for c in codes}
    close = pd.DataFrame({c: (1 + r).cumprod() * 10.0 for c, r in rets.items()})
    close[MARKET_HEDGE_COL] = (1 + mkt_ret).cumprod() * 100.0
    return {"close": close}, mkt_ret


def test_hedge_cols_exempts_cn_no_short_enforce(tmp_path: Path) -> None:
    """The negative index-futures leg must SURVIVE the cn.stock no-short enforce when declared a
    hedge_col; without the declaration the same leg is clipped to zero (bug regression)."""
    bundle, mkt_ret = _beta_bundle()
    codes = [c for c in bundle["close"].columns if c != MARKET_HEDGE_COL]

    def signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        # long all names equally, dollar-neutral short of the synthetic index leg
        w = pd.DataFrame(0.0, index=b["close"].index, columns=b["close"].columns)
        w[codes] = 1.0 / len(codes)
        return hedge_book(w[codes]).reindex(columns=b["close"].columns).fillna(0.0)

    common = dict(
        family="mn_hedge_exempt",
        lookback=5,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        market="cn.stock",
        use_ledger_trials=False,
    )
    unhedged = run_experiment(signal, bundle, exp_id="unhedged", **common)  # leg clipped to 0
    hedged = run_experiment(
        signal, bundle, exp_id="hedged", hedge_cols=(MARKET_HEDGE_COL,), **common
    )

    b_un = beta_decompose(unhedged.detail["oos_returns"], mkt_ret)["beta"]
    b_hd = beta_decompose(hedged.detail["oos_returns"], mkt_ret)["beta"]
    # unhedged carries the full long market beta; the surviving short leg strips most of it
    assert b_un > 0.5
    assert abs(b_hd) < 0.5 * b_un
    # and the streams genuinely differ (the leg was not silently clipped in the hedged run)
    a, c = unhedged.detail["oos_returns"].align(hedged.detail["oos_returns"], join="inner")
    assert float((a - c).abs().sum()) > 1e-6
