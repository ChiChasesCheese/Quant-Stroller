"""qs-d847 — realized-beta gate: causal rolling market beta report + market-neutral WARN.

v0.4's headline lesson: an equal-**dollar** long/short book is NOT thereby beta-neutral —
qs-jms's three candidates (PR #375) carried -0.27..-0.49 realized beta to the EW market
purely from construction (long low-beta / short high-beta, unhedged), and their negative
Sharpes were 100% that unhedged short-beta bleed (qs-5cu / PR #401 retraction). Until this
ticket the check was a researcher-run diagnostic (research/scout_gate_beta_neutral.py's
``book_diagnostics``); this test reproduces the qs-jms short-beta signature with a
hermetic synthetic panel (no fornax) and pins that ``run_experiment`` now surfaces +
warns on it automatically, while a causally-hedged construction of the SAME ranking
(qs-5cu's Frazzini-Pedersen-style rolling hedge) does not.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.market_structure import TradeMode
from quant.experiment.gates import realized_beta_gate
from quant.experiment.harness import run_experiment
from quant.portfolio.factor_risk import rolling_beta

_N = 1200
_N_LOW, _N_HIGH = 20, 20
_BETA_LOW, _BETA_HIGH = 0.6, 1.3


def _beta_panel(seed: int = 11) -> tuple[pd.DataFrame, pd.Series]:
    """Two-bucket beta DGP: low-beta names (b=0.6) and high-beta names (b=1.3), all driven
    by one common EW-market factor plus idiosyncratic noise. Returns (close, true_beta)."""
    idx = pd.date_range("2015-01-01", periods=_N, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    mkt = rng.normal(0.0004, 0.01, _N)
    cols = [f"LO{i}" for i in range(_N_LOW)] + [f"HI{i}" for i in range(_N_HIGH)]
    betas = pd.Series([_BETA_LOW] * _N_LOW + [_BETA_HIGH] * _N_HIGH, index=cols)
    eps = rng.normal(0.0, 0.006, (_N, len(cols)))
    rets = pd.DataFrame(eps, index=idx, columns=cols) + np.outer(mkt, betas.to_numpy())
    close = 100 * (1 + rets).cumprod()
    return close, betas


def _month_start(idx: pd.DatetimeIndex) -> np.ndarray:
    months = idx.to_series().dt.month
    return (months != months.shift(1)).to_numpy()


def _unhedged_book(close: pd.DataFrame, betas: pd.Series) -> pd.DataFrame:
    """qs-jms's plain construction: dollar-neutral quantile row, long the LOW true-beta
    bucket / short the HIGH true-beta bucket — no beta adjustment anywhere. Net beta is
    ~avg(low) - avg(high) = 0.6 - 1.3 = -0.7 scaled by the 0.5/0.5 gross split -> ~-0.35,
    landing in the qs-jms -0.27..-0.49 band by construction."""
    idx = close.index
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    lo = betas[betas < 1.0].index
    hi = betas[betas >= 1.0].index
    for i in np.flatnonzero(_month_start(idx)):
        row = pd.Series(0.0, index=close.columns)
        row[lo] = 0.5 / len(lo)
        row[hi] = -0.5 / len(hi)
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def _hedged_book(close: pd.DataFrame) -> pd.DataFrame:
    """qs-5cu's fix applied to the SAME ranking direction: each leg is scaled by 1/its own
    CAUSAL trailing beta ESTIMATE (Frazzini-Pedersen), not the oracle true beta — so net
    beta is ~0 by construction using only information knowable at each rebalance."""
    rets = close.pct_change(fill_method=None)
    mkt = rets.mean(axis=1)
    cov = rets.rolling(126, min_periods=63).cov(mkt)
    var = mkt.rolling(126, min_periods=63).var()
    beta_est = cov.div(var.replace(0.0, np.nan), axis=0).shift(1)  # causal, <= t-1 only
    idx = close.index
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    for i in np.flatnonzero(_month_start(idx)):
        t = idx[i]
        b = beta_est.loc[t].dropna()
        b = b[b > 0.05]  # a non-positive estimate would invert the leg — exclude
        if len(b) < 10:
            continue
        lo = b.nsmallest(len(b) // 2).index
        hi = b.nlargest(len(b) // 2).index
        row = pd.Series(0.0, index=close.columns)
        row[lo] = (1.0 / b[lo]) / len(lo)
        row[hi] = -(1.0 / b[hi]) / len(hi)
        gross = float(row.abs().sum())
        w.iloc[i] = row / gross if gross > 0 else row
    return w.ffill().fillna(0.0)


def _long_only_book(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    return pd.DataFrame(1.0 / close.shape[1], index=close.index, columns=close.columns)


def _run(signal_fn, tmp_path, close, *, family, exp_id, **kw):  # type: ignore[no-untyped-def]
    kw.setdefault("lookback", 126)
    return run_experiment(
        signal_fn,
        {"close": close},
        family=family,
        holding=21,
        n_trials=1,
        ledger_root=tmp_path,
        fee_bps=0.0,
        exp_id=exp_id,
        use_ledger_trials=False,
        **kw,
    )


def test_unhedged_ls_book_shows_short_beta_signature_and_warns(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close, betas = _beta_panel()

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _unhedged_book(bundle["close"], betas)

    res = _run(
        signal,
        tmp_path,
        close,
        family="betagate_unhedged",
        exp_id="betagate_unhedged",
        declared_mode=TradeMode.LONG_SHORT,
    )
    gate = next(g for g in res.gates if g.name == "realized_beta")
    beta = gate.detail["realized_beta"]
    # qs-jms's own band was -0.27..-0.49; this fixture's construction targets ~-0.35.
    assert -0.6 < beta < -0.15, beta
    assert gate.severity.value == "warn"
    row = pd.read_parquet(tmp_path / "betagate_unhedged.parquet").iloc[0]
    assert abs(float(row["realized_beta"]) - beta) < 1e-9
    assert bool(row["realized_beta_eligible"])
    assert row["gate_realized_beta"] == "warn"
    # a WARN-only advisory must never flip the blocking verdict machinery on its own
    assert not any(g.severity.value == "fail" and g.name == "realized_beta" for g in res.gates)


def test_hedged_ls_book_does_not_warn(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close, _ = _beta_panel()

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _hedged_book(bundle["close"])

    res = _run(
        signal,
        tmp_path,
        close,
        family="betagate_hedged",
        exp_id="betagate_hedged",
        declared_mode=TradeMode.LONG_SHORT,
    )
    gate = next(g for g in res.gates if g.name == "realized_beta")
    assert abs(gate.detail["realized_beta"]) < 0.15, gate.detail["realized_beta"]
    assert gate.severity.value == "ok"


def test_not_declared_neutral_reports_but_does_not_warn(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Item 1 (report) is unconditional; item 2 (WARN) requires a market-neutral claim."""
    close, betas = _beta_panel()

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _unhedged_book(bundle["close"], betas)

    res = _run(signal, tmp_path, close, family="betagate_undeclared", exp_id="betagate_undeclared")
    gate = next(g for g in res.gates if g.name == "realized_beta")
    assert gate.detail["realized_beta"] < -0.15  # still reported
    assert gate.severity.value == "ok"  # but not flagged: no market-neutral declaration


def test_hedge_cols_alone_declares_neutral_and_warns(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """PR #245's pattern: an explicit index-hedge leg IS a market-neutral declaration, even
    without declared_mode=LONG_SHORT."""
    close, betas = _beta_panel()

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _unhedged_book(bundle["close"], betas)

    res = _run(
        signal,
        tmp_path,
        close,
        family="betagate_hedgecol",
        exp_id="betagate_hedgecol",
        hedge_cols=("HI0",),
    )
    gate = next(g for g in res.gates if g.name == "realized_beta")
    assert gate.severity.value == "warn"


def test_long_only_book_skips_beta_even_if_declared_long_short(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Eligibility is about the ACTUALLY-TRADED book, not the declared intent — a book that
    never shorts anything has no cross-sectional beta claim to check."""
    close, _ = _beta_panel()

    res = _run(
        _long_only_book,
        tmp_path,
        close,
        family="betagate_longonly",
        exp_id="betagate_longonly",
        declared_mode=TradeMode.LONG_SHORT,
    )
    gate = next(g for g in res.gates if g.name == "realized_beta")
    assert gate.severity.value == "ok"
    assert np.isnan(gate.detail["realized_beta"])
    row = pd.read_parquet(tmp_path / "betagate_longonly.parquet").iloc[0]
    assert np.isnan(row["realized_beta"])
    assert not bool(row["realized_beta_eligible"])


def test_beta_threshold_is_configurable(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close, betas = _beta_panel()

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _unhedged_book(bundle["close"], betas)

    res = _run(
        signal,
        tmp_path,
        close,
        family="betagate_thresh",
        exp_id="betagate_thresh",
        declared_mode=TradeMode.LONG_SHORT,
        beta_threshold=0.9,  # looser than the ~-0.35 signature
    )
    gate = next(g for g in res.gates if g.name == "realized_beta")
    assert gate.severity.value == "ok"
    assert gate.detail["threshold"] == 0.9


def test_default_off_is_byte_identical_when_not_cross_sectional() -> None:
    """Sanity: realized_beta_gate itself, called directly, degrades gracefully off-scope."""
    idx = pd.date_range("2020-01-01", periods=50, freq="B", tz="UTC")
    single = pd.DataFrame({"ONLY": [1.0] * 50}, index=idx)
    rets = pd.Series(0.0, index=idx)
    mkt = pd.Series(0.0, index=idx)
    gate = realized_beta_gate(rets, mkt, single)
    assert gate.severity.value == "ok"
    assert gate.detail["eligible"] is False
    assert np.isnan(gate.detail["realized_beta"])


def test_causal_rolling_beta_is_truncation_invariant() -> None:
    """The exact axis the v0.4 audit scrutinized: a future-truncated series must not
    change an earlier causal beta estimate (rolling_beta is shift(1) — beta dated t only
    ever uses data through t-1)."""
    close, betas = _beta_panel()
    w = _unhedged_book(close, betas)
    rets = close.pct_change(fill_method=None)
    mkt = rets.mean(axis=1)
    book = (w.shift(1) * rets).sum(axis=1).dropna()
    mkt = mkt.reindex(book.index)
    full_beta = rolling_beta(book, mkt, window=126)

    cut = book.index[:-50]
    trunc_beta = rolling_beta(book.loc[cut], mkt.loc[cut], window=126)

    shared = full_beta.loc[cut].dropna()
    aligned_trunc = trunc_beta.reindex(shared.index)
    pd.testing.assert_series_equal(shared, aligned_trunc, check_names=False)
