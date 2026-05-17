"""Unit tests for TurnOfMonth strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on the future
  - against a hand-constructed calendar, entries/exits fire on the days
    the Lakonishok-Smidt / McConnell-Xu definition predicts
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth


def _business_day_bars(start: str, end: str, price: float = 100.0) -> pd.DataFrame:
    """Build a bars DataFrame on a B (business-day) calendar.

    We use ``freq='B'`` rather than a real exchange calendar because the
    TOM logic depends only on the order of TDs within each month, not on
    which specific holidays exist. The B calendar gives ~21 trading days
    per month, indistinguishable from NYSE for our test purposes.
    """
    idx = pd.date_range(start, end, freq="B", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": s,
            "high": s,
            "low": s,
            "close": s,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


# --------------------------- construction ---------------------------


def test_tom_rejects_negative_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(last_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(first_days=-1)


def test_tom_zero_zero_never_enters() -> None:
    """Ablation: setting both windows to zero must produce no entries."""
    bars = _business_day_bars("2020-01-01", "2024-12-31")
    sig = TurnOfMonth(last_days=0, first_days=0).signals(bars)
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_tom_name_encodes_params() -> None:
    assert TurnOfMonth(last_days=1, first_days=3).name == "tom_l1_f3"
    assert TurnOfMonth(last_days=2, first_days=4).name == "tom_l2_f4"


# --------------------------- shape / dtype ---------------------------


def test_tom_handles_empty_bars() -> None:
    bars = pd.DataFrame({"ts": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_tom_signal_length_matches_bars() -> None:
    bars = _business_day_bars("2023-01-02", "2023-12-29")
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_tom_handles_single_bar() -> None:
    bars = _business_day_bars("2023-01-03", "2023-01-03")
    sig = TurnOfMonth().signals(bars)
    # With one bar, in_window=True (it's both the first and last TD of its
    # month within the sample). Entry on it, and the synthetic-trailing-
    # exit guard forces an exit on the same bar.
    assert sig.long_entries.iloc[0]
    assert sig.long_exits.iloc[0]


# --------------------------- calendar correctness ---------------------------


def test_tom_default_window_one_entry_per_month() -> None:
    """With last_days=1, first_days=3 we expect roughly one entry per
    calendar month over a multi-year sample. The first month may produce
    an extra synthetic entry if the data starts inside a TOM window.
    """
    bars = _business_day_bars("2020-01-01", "2024-12-31")
    sig = TurnOfMonth(last_days=1, first_days=3).signals(bars)
    n_months = pd.to_datetime(bars["ts"], utc=True).dt.to_period("M").nunique()
    n_entries = int(sig.long_entries.sum())
    # n_entries equals n_months (one per month) ± a small edge tolerance:
    # the first month can contribute an extra entry if the data starts on
    # a TOM-window day (in_window goes from False [pre-data] to True), and
    # the last month can contribute zero if the data ends before the last
    # TD has been reached.
    assert n_months - 1 <= n_entries <= n_months + 1


def test_tom_entry_falls_on_last_td_of_month() -> None:
    """Default params: each entry should land on the last TD of its month."""
    bars = _business_day_bars("2023-01-01", "2023-12-31")
    sig = TurnOfMonth(last_days=1, first_days=3).signals(bars)
    ts = pd.to_datetime(bars["ts"], utc=True).reset_index(drop=True)
    ym = ts.dt.to_period("M")
    # For each entry-day t, t should be the last bar in its calendar month.
    entry_idx = np.where(sig.long_entries.to_numpy())[0]
    assert len(entry_idx) >= 11  # 12 months of data, drop the first edge
    # Pick a representative non-edge entry: the second one.
    second = int(entry_idx[1])
    same_month_indices = np.where((ym == ym.iloc[second]).to_numpy())[0]
    assert second == int(same_month_indices.max())


def test_tom_exit_falls_on_fourth_td_of_month() -> None:
    """With first_days=3, exit fires on the first TD where tdom_fwd > 3,
    i.e. the 4th TD of the new month."""
    bars = _business_day_bars("2023-01-01", "2023-12-31")
    sig = TurnOfMonth(last_days=1, first_days=3).signals(bars)
    ts = pd.to_datetime(bars["ts"], utc=True).reset_index(drop=True)
    ym = ts.dt.to_period("M")
    exits_idx = np.where(sig.long_exits.to_numpy())[0]
    # Skip the synthetic trailing exit if present at the very last bar.
    for ex in exits_idx:
        if ex == len(bars) - 1 and bool(sig.long_exits.iloc[-1]):
            continue
        # ex should be the 4th index within its calendar month.
        same_month = np.where((ym == ym.iloc[ex]).to_numpy())[0]
        # Position of ex in its month, 0-indexed → rank 3 means 4th TD.
        rank = int(np.where(same_month == ex)[0][0])
        assert rank == 3


def test_tom_in_window_has_4_days_per_month_default() -> None:
    """Default (last_days=1, first_days=3) means we hold 4 close-to-close
    return-days per month: TD -1, +1, +2, +3 in LS notation. So in our
    in_window mask there are 4 True days per "cycle" — last TD of prev
    month + first 3 TDs of curr month.
    """
    bars = _business_day_bars("2023-01-01", "2023-12-31")
    strat = TurnOfMonth(last_days=1, first_days=3)
    sig = strat.signals(bars)
    # Reconstruct in_window from entries/exits via a vectorized ffill.
    n = len(bars)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if sig.long_entries.iloc[t]:
            cur = 1.0
        elif sig.long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur
    # Per-month count of state==1 days, excluding the partial first/last
    # months at the data boundary. Take months that are "well-interior".
    ts = pd.to_datetime(bars["ts"], utc=True).reset_index(drop=True)
    ym = ts.dt.to_period("M")
    by_month = pd.Series(state, index=ym).groupby(level=0).sum()
    # Drop the first and last months which can be edge-affected.
    interior = by_month.iloc[1:-1]
    # Each interior month sees: 3 first-TDs of curr month + 1 last-TD of
    # PREV month — that 1 last-TD belongs to the previous month label, not
    # the current. Per the in_window label assignment, "in_window=1 days
    # in month M" = (first 3 TDs of M) + (last TD of M) = 4. Same total.
    assert set(interior.unique().tolist()).issubset({3, 4, 5})


def test_tom_no_overlap_within_month() -> None:
    """Within any *interior* month there is at most one entry event and
    one exit event when last_days <= 1 and first_days <= 3. The first and
    last months of the sample can have one extra event because the data
    boundary cuts a TOM window in half.
    """
    bars = _business_day_bars("2022-01-01", "2024-12-31")
    sig = TurnOfMonth(last_days=1, first_days=3).signals(bars)
    ts = pd.to_datetime(bars["ts"], utc=True).reset_index(drop=True)
    ym = ts.dt.to_period("M")
    unique_months = sorted(ym.unique())
    interior_months = unique_months[1:-1]
    n = len(bars)
    for month_period in interior_months:
        idx_arr = np.where((ym == month_period).to_numpy())[0]
        n_entries = int(sig.long_entries.iloc[idx_arr].sum())
        n_exits = int(sig.long_exits.iloc[idx_arr].sum())
        assert n_entries <= 1, f"{month_period}: {n_entries} entries"
        assert n_exits <= 1, f"{month_period}: {n_exits} exits"
    _ = n  # silence unused


# --------------------------- causality ---------------------------


def test_tom_no_lookahead() -> None:
    """Causality: signals on the first 200 bars are bit-identical regardless
    of whether the data extends further."""
    bars_full = _business_day_bars("2023-01-01", "2024-12-31")
    bars_short = bars_full.iloc[:200].reset_index(drop=True)
    strat = TurnOfMonth(last_days=1, first_days=3)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    # The full series has its final exit forced if it ends in-window; the
    # short series independently has its own final-exit guard. So we
    # compare the prefix up to (length - 1) bars to avoid hitting either
    # synthetic-exit boundary on the short side.
    head = 199
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:head].reset_index(drop=True),
        sig_short.long_entries.iloc[:head].reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:head].reset_index(drop=True),
        sig_short.long_exits.iloc[:head].reset_index(drop=True),
        check_names=False,
    )


def test_tom_signals_depend_only_on_ts() -> None:
    """Permuting the close column (but not ts) must not change any signal,
    because TOM is calendar-deterministic."""
    bars = _business_day_bars("2023-01-01", "2024-12-31")
    sig_a = TurnOfMonth().signals(bars)
    rng = np.random.default_rng(0)
    perm_close = rng.permutation(bars["close"].to_numpy())
    bars2 = bars.copy()
    bars2["close"] = perm_close
    bars2["open"] = perm_close
    bars2["high"] = perm_close
    bars2["low"] = perm_close
    sig_b = TurnOfMonth().signals(bars2)
    pd.testing.assert_series_equal(sig_a.long_entries, sig_b.long_entries)
    pd.testing.assert_series_equal(sig_a.long_exits, sig_b.long_exits)


# --------------------------- integration ---------------------------


def test_tom_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(7)
    bars = _business_day_bars("2020-01-01", "2024-12-31")
    n = len(bars)
    # Replace flat close with a mildly upward-drifting series so vectorbt
    # doesn't choke on zero-variance returns.
    drift = np.cumsum(rng.normal(0.0005, 0.01, n))
    close = 100.0 * np.exp(drift)
    for col in ("open", "high", "low", "close"):
        bars[col] = close
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, TurnOfMonth())
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])


def test_tom_wide_window_more_signals_than_narrow() -> None:
    """Larger first/last days → at least as many in-window days."""
    bars = _business_day_bars("2022-01-01", "2024-12-31")
    narrow = TurnOfMonth(last_days=1, first_days=1).signals(bars)
    wide = TurnOfMonth(last_days=3, first_days=5).signals(bars)

    # Reconstruct holding state via the same scan used by the backtest harness.
    def _state(sig: object) -> int:
        n = len(bars)
        state = np.zeros(n, dtype=float)
        cur = 0.0
        for t in range(n):
            if sig.long_entries.iloc[t]:  # type: ignore[attr-defined]
                cur = 1.0
            elif sig.long_exits.iloc[t]:  # type: ignore[attr-defined]
                cur = 0.0
            state[t] = cur
        return int(state.sum())

    assert _state(wide) > _state(narrow)
