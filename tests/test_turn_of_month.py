"""Unit tests for TurnOfMonth.

The tests cover:

  - Construction validation (negative / zero arms, missing trend window).
  - Shape and dtype of the signals on a one-bar and many-bar frame.
  - Handling of NaN closes (under trend filter and without).
  - Mathematical correctness of the window mask on a hand-computed
    multi-month calendar — the canonical test for any TOM definition.
  - No-look-ahead under right-truncation (the only causality-relevant
    property given that the signal is calendar-driven, not price-driven).
  - Empty / single-row input degenerate cases.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------


def _business_bars(start: str, end: str, price_path: str = "flat") -> pd.DataFrame:
    """Build a deterministic bars DataFrame on US business days.

    Price paths:
      - ``flat``     : close = 100.0 always.
      - ``trending`` : close rises +0.05% per bar (drift up, no noise).
      - ``crashing`` : close falls -0.10% per bar (sustained downtrend).
    """
    idx = pd.bdate_range(start=start, end=end, tz="UTC")
    n = len(idx)
    if price_path == "flat":
        close = np.full(n, 100.0)
    elif price_path == "trending":
        close = 100.0 * np.cumprod(np.full(n, 1.0005))
    elif price_path == "crashing":
        close = 100.0 * np.cumprod(np.full(n, 0.999))
    else:  # pragma: no cover — guarded by callers
        raise ValueError(f"unknown price_path: {price_path}")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.zeros(n),
        }
    )


# ---------------------------------------------------------------------------
# Construction.
# ---------------------------------------------------------------------------


def test_default_construction() -> None:
    s = TurnOfMonth()
    assert s.days_before_eom == 4
    assert s.days_after_bom == 3
    assert s.use_trend_filter is False
    assert s.name == "tom_e4_s3"


def test_name_changes_with_filter() -> None:
    s = TurnOfMonth(use_trend_filter=True, trend_window=150)
    assert s.name == "tom_e4_s3_t150"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"days_before_eom": -1},
        {"days_after_bom": -2},
        {"days_before_eom": 0, "days_after_bom": 0},
        {"trend_window": 1},
    ],
)
def test_rejects_bad_kwargs(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(**kwargs)


# ---------------------------------------------------------------------------
# Window mask: hand-verified against the calendar.
#
# For April 2024 the NYSE business days are 1..30 minus weekends:
#   Mon 04/01, Tue 04/02, Wed 04/03, Thu 04/04, Fri 04/05,
#   Mon 04/08, ..., Tue 04/30.
# With days_before_eom=4, the EOM arm = {04/25, 04/26, 04/29, 04/30}.
# With days_after_bom=3, the BOM arm = {04/01, 04/02, 04/03}.
# (Note 04/29 is Monday, 04/30 is Tuesday — calendar-checked.)
# ---------------------------------------------------------------------------


def test_window_mask_matches_calendar_april_2024() -> None:
    bars = _business_bars("2024-04-01", "2024-04-30")
    mask = TurnOfMonth(days_before_eom=4, days_after_bom=3).window_mask(bars)
    in_dates = bars.loc[mask.values, "ts"].dt.date.tolist()
    expected = [
        pd.Timestamp("2024-04-01").date(),
        pd.Timestamp("2024-04-02").date(),
        pd.Timestamp("2024-04-03").date(),
        pd.Timestamp("2024-04-25").date(),
        pd.Timestamp("2024-04-26").date(),
        pd.Timestamp("2024-04-29").date(),
        pd.Timestamp("2024-04-30").date(),
    ]
    assert in_dates == expected


def test_window_mask_pure_eom_arm() -> None:
    bars = _business_bars("2024-03-01", "2024-03-31")
    mask = TurnOfMonth(days_before_eom=2, days_after_bom=0).window_mask(bars)
    in_dates = bars.loc[mask.values, "ts"].dt.date.tolist()
    # March 2024 last two trading days are 03/28 (Thu, since 03/29 was Good
    # Friday and 03/29 is *not* in bdate_range), then 03/29 if we used a
    # vanilla business-day index. _business_bars uses bdate_range which does
    # NOT exclude holidays, so the last two B-days of March are 03/28 and
    # 03/29. Confirm against bdate_range output explicitly.
    bdays = pd.bdate_range("2024-03-01", "2024-03-31", tz="UTC")
    expected = [bdays[-2].date(), bdays[-1].date()]
    assert in_dates == expected


def test_window_mask_pure_bom_arm() -> None:
    bars = _business_bars("2024-05-01", "2024-05-31")
    mask = TurnOfMonth(days_before_eom=0, days_after_bom=2).window_mask(bars)
    in_dates = bars.loc[mask.values, "ts"].dt.date.tolist()
    bdays = pd.bdate_range("2024-05-01", "2024-05-31", tz="UTC")
    expected = [bdays[0].date(), bdays[1].date()]
    assert in_dates == expected


# ---------------------------------------------------------------------------
# Signal shape, dtype, alignment.
# ---------------------------------------------------------------------------


def test_signals_aligned_and_boolean() -> None:
    bars = _business_bars("2023-01-01", "2024-12-31")
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    # No bar can be simultaneously an entry and an exit.
    assert not (sig.long_entries & sig.long_exits).any()


def test_signals_has_entries_and_exits() -> None:
    # Over two years there should be at least 20 entries and 20 exits.
    bars = _business_bars("2023-01-01", "2024-12-31")
    sig = TurnOfMonth().signals(bars)
    assert sig.long_entries.sum() >= 20
    assert sig.long_exits.sum() >= 20


def test_single_bar_signal_well_formed() -> None:
    # A one-bar input is a degenerate case. The window mask, computed from
    # the bars present, treats the lone bar as both first and last of its
    # month — so it is in-window and the state at t=0 is 1. Our event
    # convention emits an entry on the 0→1 transition from the synthetic
    # "prev = 0" fill. We don't assert the *value* — only that no NaN or
    # length mismatch leaks out.
    bars = _business_bars("2024-04-15", "2024-04-15")
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 1
    assert len(sig.long_exits) == 1
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


# ---------------------------------------------------------------------------
# NaN tolerance.
# ---------------------------------------------------------------------------


def test_handles_nan_closes_without_filter() -> None:
    bars = _business_bars("2024-01-01", "2024-06-30")
    bars.loc[10:20, "close"] = np.nan
    sig = TurnOfMonth(use_trend_filter=False).signals(bars)
    # Window membership is independent of close, so signals must still be
    # well-defined (no exceptions, no NaN booleans).
    assert sig.long_entries.dtype == bool
    assert not sig.long_entries.isna().any()


def test_handles_nan_closes_with_filter() -> None:
    bars = _business_bars("2024-01-01", "2024-12-31", price_path="trending")
    bars.loc[5:15, "close"] = np.nan
    sig = TurnOfMonth(use_trend_filter=True, trend_window=20).signals(bars)
    # NaN close → trend test False → state False → no entries on NaN bars.
    assert sig.long_entries.dtype == bool
    nan_bars_idx = bars.index[bars["close"].isna()]
    assert not sig.long_entries.loc[nan_bars_idx].any()


# ---------------------------------------------------------------------------
# Trend filter behaviour.
# ---------------------------------------------------------------------------


def test_trend_filter_suppresses_signals_in_downtrend() -> None:
    bars = _business_bars("2023-01-01", "2024-12-31", price_path="crashing")
    unfiltered = TurnOfMonth(use_trend_filter=False).signals(bars)
    filtered = TurnOfMonth(use_trend_filter=True, trend_window=50).signals(bars)
    # Crashing market: the filtered version must enter strictly fewer times.
    # We allow equality only at zero, which is unrealistic over 500 bars.
    assert filtered.long_entries.sum() < unfiltered.long_entries.sum()


def test_trend_filter_passes_signals_in_uptrend() -> None:
    bars = _business_bars("2023-01-01", "2024-12-31", price_path="trending")
    unfiltered = TurnOfMonth(use_trend_filter=False).signals(bars)
    filtered = TurnOfMonth(use_trend_filter=True, trend_window=50).signals(bars)
    # Uptrend: after the initial trend_window bars, filtered should match
    # unfiltered very closely. We require >=70% agreement on entries to
    # leave room for the burn-in period.
    overlap = (unfiltered.long_entries & filtered.long_entries).sum()
    assert overlap >= 0.7 * unfiltered.long_entries.sum()


# ---------------------------------------------------------------------------
# Look-ahead test.
#
# A calendar strategy that uses ``tdfeom`` (trading-days-from-end-of-month)
# is, strictly read, dependent on bars that arrive *after* the current bar.
# We require that signals at index t computed on the full panel agree with
# signals at index t computed on the right-truncated panel, except in the
# zone within ``days_before_eom`` of the truncation point — which is the
# unavoidable EOM-arm boundary.
# ---------------------------------------------------------------------------


def test_no_lookahead_under_truncation() -> None:
    bars = _business_bars("2023-01-01", "2024-06-30")
    strat = TurnOfMonth(days_before_eom=4, days_after_bom=3)
    full_sig = strat.signals(bars)

    # Truncate at a point mid-month so the EOM arm of the truncated panel
    # is well-defined.
    n_trunc = 200
    sub_bars = bars.iloc[:n_trunc].reset_index(drop=True)
    sub_sig = strat.signals(sub_bars)
    safe_zone = n_trunc - strat.days_before_eom
    assert (
        full_sig.long_entries.iloc[:safe_zone]
        .reset_index(drop=True)
        .equals(sub_sig.long_entries.iloc[:safe_zone].reset_index(drop=True))
    )
    assert (
        full_sig.long_exits.iloc[:safe_zone]
        .reset_index(drop=True)
        .equals(sub_sig.long_exits.iloc[:safe_zone].reset_index(drop=True))
    )


# ---------------------------------------------------------------------------
# Window mask coverage statistics. The whole reason this strategy is
# interesting is that the active fraction is well below 1 — it sits out of
# the market most of the time. A bug that accidentally makes it always-on
# would show up as coverage near 1.0.
# ---------------------------------------------------------------------------


def test_active_fraction_is_in_expected_band() -> None:
    bars = _business_bars("2020-01-01", "2024-12-31")
    mask = TurnOfMonth(days_before_eom=4, days_after_bom=3).window_mask(bars)
    frac = float(mask.mean())
    # 7 active days out of ~21 trading days per month ⇒ ~0.33. Allow a
    # band [0.28, 0.40] for month-length variation.
    assert 0.28 <= frac <= 0.40, f"active fraction {frac:.3f} outside expected band"


def test_missing_ts_column_rejected() -> None:
    bars = pd.DataFrame({"close": [1.0, 2.0, 3.0]})
    with pytest.raises(ValueError, match="ts"):
        TurnOfMonth().signals(bars)
    with pytest.raises(ValueError, match="ts"):
        TurnOfMonth().window_mask(bars)


# ---------------------------------------------------------------------------
# Sanity: the entry/exit booleans, ffilled into a state, recover the
# window mask exactly (up to the first-bar entry boundary handling).
# ---------------------------------------------------------------------------


def test_state_reconstructs_shifted_window_mask() -> None:
    # The strategy's *state* is the window mask shifted back by one bar
    # (be long today iff tomorrow is in window), so the engine's same-bar
    # fill convention earns the first-window-day's close-to-close return.
    bars = _business_bars("2023-06-01", "2023-12-31")
    strat = TurnOfMonth(days_before_eom=2, days_after_bom=2)
    mask = strat.window_mask(bars).to_numpy().astype(int)
    sig = strat.signals(bars)
    state = np.zeros(len(bars), dtype=int)
    cur = 0
    entries = sig.long_entries.to_numpy()
    exits = sig.long_exits.to_numpy()
    for i in range(len(bars)):
        if entries[i]:
            cur = 1
        elif exits[i]:
            cur = 0
        state[i] = cur
    # Expected state at i = window_mask at i+1 (shifted back by 1).
    expected = np.concatenate([mask[1:], [0]])
    first_exit = int(np.argmax(exits)) if exits.any() else len(bars)
    assert (state[first_exit:] == expected[first_exit:]).all()
