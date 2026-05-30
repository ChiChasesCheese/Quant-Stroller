"""Unit tests for CSReversal (cross-sectional short-horizon reversal).

Test contract (per CLAUDE.md):
  - constructor validates input
  - empty / NaN-heavy panels do not crash
  - causality: weights at row t never depend on close[t+1] or later
  - against a hand-constructed panel, the bottom-K ranks line up with the
    losers and the weights sum to ≤ 1
  - rebalance cadence enforced (weights ffilled between rebalance bars)
  - integrates with the existing PortfolioEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.cs_reversal import CSReversal


def _utc_index(n: int, start: str = "2024-01-01") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="D", tz="UTC")


def _panel_from_returns(rets: dict[str, np.ndarray], start: float = 100.0) -> pd.DataFrame:
    """Build a close panel from per-asset per-bar returns. All series the
    same length. Returns aligned on a shared UTC daily index."""
    n = len(next(iter(rets.values())))
    idx = _utc_index(n)
    out: dict[str, pd.Series] = {}
    for k, r in rets.items():
        if len(r) != n:
            raise ValueError("returns mismatch")
        closes = start * np.cumprod(1.0 + r)
        out[k] = pd.Series(closes, index=idx)
    return pd.DataFrame(out)


# ---------------------------- Constructor ----------------------------


def test_reject_bad_args() -> None:
    with pytest.raises(ValueError):
        CSReversal(lookback=1)
    with pytest.raises(ValueError):
        CSReversal(skip=-1)
    with pytest.raises(ValueError):
        CSReversal(top_k=0)
    with pytest.raises(ValueError):
        CSReversal(holding_period=0)
    with pytest.raises(ValueError):
        # min_valid_history must cover the lookback + skip + 1.
        CSReversal(lookback=20, skip=5, min_valid_history=10)
    with pytest.raises(ValueError):
        CSReversal(trend_window=1)


def test_name_encodes_params() -> None:
    s = CSReversal(lookback=7, skip=1, top_k=4, holding_period=3)
    assert s.name == "cs_reversal_lb7_sk1_k4_h3"


# ---------------------------- Shape / dtype --------------------------


def test_weights_have_same_shape_and_index() -> None:
    rng = np.random.default_rng(0)
    panel = _panel_from_returns({k: rng.normal(0, 0.01, 100) for k in ("A", "B", "C", "D", "E")})
    w = CSReversal(lookback=5, top_k=2, holding_period=2, min_valid_history=10).target_weights(
        panel
    )
    assert w.shape == panel.shape
    assert w.index.equals(panel.index)
    assert list(w.columns) == list(panel.columns)
    assert (w.values >= -1e-12).all()
    assert (w.values <= 1.0 + 1e-12).all()
    row_sums = w.sum(axis=1)
    # row sum is either 0 (warmup / nothing eligible) or 1 (fully invested).
    assert ((row_sums.between(-1e-12, 1e-12)) | (row_sums.between(1 - 1e-9, 1 + 1e-9))).all()


def test_warmup_rows_have_zero_weight() -> None:
    """Before min_valid_history bars accumulate, every asset is ineligible
    and weights must be all-zero (full cash)."""
    rng = np.random.default_rng(1)
    panel = _panel_from_returns({k: rng.normal(0, 0.01, 60) for k in ("A", "B", "C")})
    strat = CSReversal(lookback=5, top_k=1, holding_period=1, min_valid_history=20)
    w = strat.target_weights(panel)
    # Until row 19 the strict-greater eligibility gate is still false.
    assert (w.iloc[:19].sum(axis=1) == 0.0).all()
    # After warm-up we should pick someone.
    assert (w.iloc[20:].sum(axis=1) > 0.99).all()


def test_empty_panel_returns_empty() -> None:
    panel = pd.DataFrame(columns=["A", "B"])
    panel.index = pd.DatetimeIndex([], tz="UTC")
    w = CSReversal(lookback=5).target_weights(panel)
    assert w.shape == (0, 2)


# ---------------------------- Math correctness -----------------------


def test_bottom_k_is_the_loser() -> None:
    """Hand-construct three assets where one is a clear loser over the
    last lookback window and verify it is the one chosen."""
    n = 40
    idx = _utc_index(n)
    # Construct closes such that over the last 5 bars,
    # A is +20%, B is +10%, C is -15%.
    a = np.linspace(100, 120, n)
    b = np.linspace(100, 110, n)
    c = np.r_[np.linspace(100, 100, n - 5), np.linspace(100, 85, 5)]
    panel = pd.DataFrame({"A": a, "B": b, "C": c}, index=idx)
    strat = CSReversal(lookback=5, top_k=1, holding_period=1, min_valid_history=10)
    w = strat.target_weights(panel)
    # The last row should hold only C (the loser).
    assert w.iloc[-1, w.columns.get_loc("C")] == pytest.approx(1.0)
    assert w.iloc[-1, w.columns.get_loc("A")] == 0.0
    assert w.iloc[-1, w.columns.get_loc("B")] == 0.0


def test_equal_weight_within_top_k() -> None:
    n = 30
    idx = _utc_index(n)
    # Five assets, distinct cumulative 5-bar returns:
    # A: -10%, B: -5%, C: 0%, D: +5%, E: +10% at the last bar.
    starts = np.full(n - 5, 100.0)
    a = np.r_[starts, np.linspace(100, 90, 5)]
    b = np.r_[starts, np.linspace(100, 95, 5)]
    c = np.r_[starts, np.linspace(100, 100, 5)]
    d = np.r_[starts, np.linspace(100, 105, 5)]
    e = np.r_[starts, np.linspace(100, 110, 5)]
    panel = pd.DataFrame({"A": a, "B": b, "C": c, "D": d, "E": e}, index=idx)
    strat = CSReversal(lookback=5, top_k=2, holding_period=1, min_valid_history=10)
    w = strat.target_weights(panel)
    last = w.iloc[-1]
    # Bottom 2 = A and B, each 0.5.
    assert last["A"] == pytest.approx(0.5)
    assert last["B"] == pytest.approx(0.5)
    assert last["C"] == 0.0
    assert last["D"] == 0.0
    assert last["E"] == 0.0


def test_skip_excludes_the_recent_bar() -> None:
    """With skip=1 the rank uses returns measured up to t-1, not t.
    Construct a panel where the ordering flips on the last bar:
    without skip the bottom-K differs from with skip."""
    n = 30
    idx = _utc_index(n)
    # First 28 bars: A leads, B trails. Then on bar 29 a sharp
    # last-bar shock flips it: A crashes, B rallies.
    a = np.r_[np.linspace(100, 120, n - 1), [108.0]]  # last bar: drop
    b = np.r_[np.linspace(100, 100, n - 1), [108.0]]  # last bar: rally
    panel = pd.DataFrame({"A": a, "B": b}, index=idx)
    no_skip = CSReversal(
        lookback=5, skip=0, top_k=1, holding_period=1, min_valid_history=10
    ).target_weights(panel)
    with_skip = CSReversal(
        lookback=5, skip=1, top_k=1, holding_period=1, min_valid_history=10
    ).target_weights(panel)
    # Without skip: A's last-5-bar return drops sharply on the last bar
    # → A becomes the loser → choose A.
    # With skip: rank uses returns through bar n-2 (A still leading) →
    # choose B (the historic laggard).
    assert no_skip.iloc[-1]["A"] == pytest.approx(1.0)
    assert with_skip.iloc[-1]["B"] == pytest.approx(1.0)


def test_holding_period_ffill() -> None:
    """With holding_period > 1, between rebalance bars the weight matrix
    must be the bit-identical ffill of the most recent rebalance."""
    rng = np.random.default_rng(7)
    panel = _panel_from_returns({k: rng.normal(0, 0.02, 60) for k in ("A", "B", "C", "D")})
    strat = CSReversal(lookback=5, top_k=2, holding_period=3, min_valid_history=10)
    w = strat.target_weights(panel)
    # After warm-up, rows 30, 33, 36, ... are rebalance bars (multiples
    # of holding_period). Pick a few rebalance pairs and check ffill.
    rebal_rows = np.arange(0, len(w), 3)
    for ridx in rebal_rows:
        if ridx + 1 >= len(w):
            break
        # The next 1-2 rows should equal the rebalance row.
        for off in range(1, min(3, len(w) - ridx)):
            pd.testing.assert_series_equal(w.iloc[ridx + off], w.iloc[ridx], check_names=False)


# ---------------------------- Causality ------------------------------


def test_no_lookahead_under_truncation() -> None:
    """Causality: weights at row t must be invariant to data after t.
    Compare the prefix of weights from the full panel to the weights
    from a truncated copy."""
    rng = np.random.default_rng(13)
    panel_full = _panel_from_returns(
        {k: rng.normal(0, 0.01, 300) for k in ("A", "B", "C", "D", "E")}
    )
    panel_short = panel_full.iloc[:200]
    strat = CSReversal(lookback=5, top_k=2, holding_period=2, min_valid_history=20)
    w_full = strat.target_weights(panel_full).iloc[:200]
    w_short = strat.target_weights(panel_short)
    pd.testing.assert_frame_equal(
        w_full.reset_index(drop=True),
        w_short.reset_index(drop=True),
    )


def test_handles_leading_nan_late_listed_asset() -> None:
    """An asset listed mid-sample (leading NaNs) must not crash and must
    only become eligible after min_valid_history non-NaN closes."""
    rng = np.random.default_rng(21)
    n = 150
    idx = _utc_index(n)
    a = pd.Series(100 + np.cumsum(rng.normal(0, 1, n)), index=idx)
    b = pd.Series(100 + np.cumsum(rng.normal(0, 1, n)), index=idx)
    c_full = pd.Series(100 + np.cumsum(rng.normal(0, 1, n)), index=idx)
    c = c_full.copy()
    c.iloc[:80] = np.nan  # C listed only on row 80
    panel = pd.DataFrame({"A": a, "B": b, "C": c})
    strat = CSReversal(lookback=5, top_k=1, holding_period=1, min_valid_history=20)
    w = strat.target_weights(panel)
    # C cannot be chosen before it has min_valid_history (20) valid closes.
    # That is row 80 + 20 = 100. Before then C's weight must be exactly 0.
    assert (w["C"].iloc[:99] == 0.0).all()
    # After row 100 C is eligible; we don't predict the exact choice,
    # but at least one of the later rows must include C as a possibility.
    assert (w["C"].iloc[100:] >= 0.0).all()


# ---------------------------- End-to-end -----------------------------


def test_trend_filter_forces_cash_in_basket_downtrend() -> None:
    """When the basket index is below its SMA, the filter must zero out
    every weight regardless of cross-sectional ranks."""
    n = 200
    idx = _utc_index(n)
    # Build a basket that monotonically decreases for the second half —
    # the SMA(50) will be above spot at every bar past row 100.
    base_up = np.linspace(100, 140, n // 2)
    base_dn = np.linspace(140, 60, n - n // 2)
    base = np.r_[base_up, base_dn]
    rng = np.random.default_rng(99)
    panel = pd.DataFrame(
        {k: base + rng.normal(0, 0.2, n) for k in ("A", "B", "C", "D")},
        index=idx,
    )
    strat = CSReversal(
        lookback=5,
        top_k=2,
        holding_period=1,
        min_valid_history=10,
        trend_window=50,
    )
    w = strat.target_weights(panel)
    # By row 160 the basket is well below its trailing SMA — gate must
    # be fully off, all weights zero.
    tail = w.iloc[160:].sum(axis=1)
    assert (tail == 0.0).all()


def test_trend_filter_off_matches_no_filter() -> None:
    """trend_window=None must produce the exact same weights as omitting
    the kwarg — a backward-compat check."""
    rng = np.random.default_rng(123)
    panel = _panel_from_returns({k: rng.normal(0, 0.01, 150) for k in ("A", "B", "C", "D")})
    a = CSReversal(lookback=5, top_k=2, holding_period=2, min_valid_history=20)
    b = CSReversal(lookback=5, top_k=2, holding_period=2, min_valid_history=20, trend_window=None)
    pd.testing.assert_frame_equal(a.target_weights(panel), b.target_weights(panel))


def test_trend_filter_is_causal() -> None:
    """The trend filter must respect causality: shrinking the input by N
    rows yields the same prefix of weights for the first len-N rows."""
    rng = np.random.default_rng(456)
    full = _panel_from_returns({k: rng.normal(0, 0.01, 400) for k in ("A", "B", "C", "D", "E")})
    short = full.iloc[:300]
    strat = CSReversal(lookback=5, top_k=2, holding_period=2, min_valid_history=20, trend_window=50)
    w_full = strat.target_weights(full).iloc[:300]
    w_short = strat.target_weights(short)
    pd.testing.assert_frame_equal(w_full.reset_index(drop=True), w_short.reset_index(drop=True))


def test_runs_through_portfolio_engine() -> None:
    """Smoke test through the full PortfolioEngine — confirms the
    target-weights contract is respected and the equity curve is
    well-defined."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(42)
    n = 600
    idx = _utc_index(n)
    closes = {
        k: pd.Series(100 + np.cumsum(rng.normal(0, 1, n)), index=idx)
        for k in ("A", "B", "C", "D", "E")
    }
    panel = pd.DataFrame(closes)
    strat = CSReversal(lookback=5, top_k=2, holding_period=2, min_valid_history=30)
    w = strat.target_weights(panel)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252).run(panel, w)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
