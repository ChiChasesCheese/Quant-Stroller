"""Contract tests for :mod:`quant.alpha.overnight_execution` (hermetic, no network).

The load-bearing claims, in order of how much damage getting them wrong would do:

1. ``adjustment_audit`` catches a mixed-basis (raw open / adjusted close) panel. This is the
   fake-alpha gate — the EODHDEODSource bug turns a +3 bp/day anomaly into +2100 bp/day.
2. ``shape_book``'s turnover accounting matches hand-computed sides for all three shapes
   (2/day plain, 0 while carrying, 4/day short-intraday).
3. ``active.shift(1) * asset_returns == unit_net`` exactly — the identity ``run_experiment``
   relies on to charge exactly one cost number to exactly one leg.
4. ``hold_state`` is causal and its quantile knob genuinely reduces exposure.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight_execution import (
    SHAPES,
    AdjustmentAuditError,
    adjustment_audit,
    annualized_turnover,
    breakeven_one_way_bps,
    hold_state,
    session_returns,
    shape_book,
)

CODES = ["AAA", "BBB"]


def _panels(n: int = 400, seed: int = 3) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Basis-consistent (open, close) panels: a clean synthetic with an overnight drift."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    for code in CODES:
        on = rng.normal(0.0004, 0.006, n)
        intra = rng.normal(0.0000, 0.008, n)
        o = np.empty(n)
        c = np.empty(n)
        px = 100.0
        for t in range(n):
            o[t] = px * (1 + on[t])
            px = o[t] * (1 + intra[t])
            c[t] = px
        opens[code] = pd.Series(o, index=idx)
        closes[code] = pd.Series(c, index=idx)
    return pd.DataFrame(opens), pd.DataFrame(closes)


def _flat_panels(n: int = 60) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Deterministic panels: every overnight = +1%, every intraday = -0.5%."""
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    o = np.empty(n)
    c = np.empty(n)
    px = 100.0
    for t in range(n):
        o[t] = px * 1.01
        px = o[t] * 0.995
        c[t] = px
    frame = lambda arr: pd.DataFrame({code: arr for code in CODES}, index=idx)  # noqa: E731
    return frame(o), frame(c)


# ------------------------------------------------------------------ session decomposition ---
def test_session_returns_compose_to_total() -> None:
    o, c = _panels()
    sr = session_returns(o, c)
    composed = (1 + sr.overnight) * (1 + sr.intraday) - 1
    pd.testing.assert_frame_equal(
        composed.dropna(), sr.total.dropna(), check_exact=False, atol=1e-12
    )


def test_session_returns_uses_prior_close_for_overnight() -> None:
    o, c = _flat_panels()
    sr = session_returns(o, c)
    assert sr.overnight["AAA"].dropna().round(10).eq(0.01).all()
    assert sr.intraday["AAA"].dropna().round(10).eq(-0.005).all()


def test_session_returns_aligns_on_shared_index_and_columns() -> None:
    o, c = _panels(n=120)
    sr = session_returns(o.iloc[:100], c[["AAA"]])
    assert list(sr.overnight.columns) == ["AAA"]
    assert len(sr.overnight) == 100


# ------------------------------------------------------------------------ adjustment audit ---
def test_adjustment_audit_passes_a_basis_consistent_panel() -> None:
    o, c = _panels()
    report = adjustment_audit(o, c)
    assert report["ok"] is True
    assert report["failures"] == []
    assert report["n_codes_checked"] == len(CODES)


def test_adjustment_audit_flags_raw_open_against_adjusted_close() -> None:
    """The EODHDEODSource bug: close is adjusted, open is left as the raw print."""
    o, c = _panels()
    # cumulative adjustment factor rising 0.80 -> 1.00 (dividends), applied to close only
    factor = pd.Series(np.linspace(0.80, 1.0, len(c)), index=c.index)
    mixed_close = c.mul(factor, axis=0)
    report = adjustment_audit(o, mixed_close)
    assert report["ok"] is False
    assert any("mixed-basis" in f for f in report["failures"])


def test_adjustment_audit_flags_a_split_scale_break() -> None:
    """A 4:1 split left in the open but adjusted out of the close prints ~+300%/day."""
    o, c = _panels()
    o = o.copy()
    o.iloc[: len(o) // 2] *= 4.0
    report = adjustment_audit(o, c)
    assert report["ok"] is False


def test_adjustment_audit_raises_when_asked() -> None:
    o, c = _panels()
    o = o * 4.0
    with pytest.raises(AdjustmentAuditError):
        adjustment_audit(o, c, raise_on_fail=True)


def test_adjustment_audit_warn_band_is_advisory_not_fatal() -> None:
    o, c = _flat_panels(n=200)  # +1%/night is hot but far below the 5%/day abort threshold
    report = adjustment_audit(o, c, max_abs_mean_overnight=0.05, warn_abs_mean_overnight=0.001)
    assert report["ok"] is True
    assert report["warnings"]


# ------------------------------------------------------------------------------ hold state ---
def test_hold_state_is_causal_under_truncation() -> None:
    o, c = _panels()
    on = session_returns(o, c).overnight
    full = hold_state(on, window=20)
    truncated = hold_state(on.iloc[:300], window=20)
    pd.testing.assert_frame_equal(full.iloc[:300], truncated)


def test_hold_state_quantile_reduces_exposure() -> None:
    o, c = _panels()
    on = session_returns(o, c).overnight
    loose = hold_state(on, window=20, quantile=0.0)
    tight = hold_state(on, window=20, quantile=0.8)
    assert tight.to_numpy().sum() < loose.to_numpy().sum()
    assert ((tight == 0.0) | (tight == 1.0)).all().all()


def test_hold_state_rejects_out_of_range_quantile() -> None:
    o, c = _panels()
    on = session_returns(o, c).overnight
    with pytest.raises(ValueError, match="quantile"):
        hold_state(on, window=20, quantile=1.0)


# ---------------------------------------------------------------------------- shape / cost ---
def _always_on(index: pd.Index) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=index, columns=CODES)


def test_plain_shape_pays_two_sides_every_held_day() -> None:
    o, c = _flat_panels()
    sr = session_returns(o, c)
    state = _always_on(sr.overnight.index)
    book = shape_book(sr.overnight, sr.intraday, state, SHAPES["plain"], one_way_bps=10.0)
    steady = book.sides.iloc[3:-1]
    assert np.allclose(steady.to_numpy(), 2.0)
    # net = overnight - 2 * 10bps
    assert book.unit_net["AAA"].iloc[5] == pytest.approx(0.01 - 2 * 10e-4)


def test_carry_shape_stops_trading_while_the_hold_persists() -> None:
    o, c = _flat_panels()
    sr = session_returns(o, c)
    state = _always_on(sr.overnight.index)
    book = shape_book(sr.overnight, sr.intraday, state, SHAPES["carry"], one_way_bps=10.0)
    assert np.allclose(book.sides.iloc[3:-1].to_numpy(), 0.0)
    # and it earns BOTH sessions, since the position never leaves
    assert book.unit_net["AAA"].iloc[5] == pytest.approx((1.01 * 0.995) - 1.0)


def test_carry_shape_still_round_trips_on_a_gate_flip() -> None:
    o, c = _flat_panels()
    sr = session_returns(o, c)
    state = _always_on(sr.overnight.index)
    state.iloc[20] = 0.0  # one night off -> must exit and re-enter
    book = shape_book(sr.overnight, sr.intraday, state, SHAPES["carry"], one_way_bps=10.0)
    assert book.sides["AAA"].iloc[18:24].sum() == pytest.approx(2.0)


def test_short_intraday_shape_pays_four_sides_and_nets_the_sessions() -> None:
    o, c = _flat_panels()
    sr = session_returns(o, c)
    state = _always_on(sr.overnight.index)
    book = shape_book(sr.overnight, sr.intraday, state, SHAPES["short_intraday"], one_way_bps=10.0)
    assert np.allclose(book.sides.iloc[3:-1].to_numpy(), 4.0)
    assert book.gross_unit_net["AAA"].iloc[5] == pytest.approx(0.01 - (-0.005))


@pytest.mark.parametrize("shape_name", ["plain", "carry", "short_intraday"])
def test_asset_returns_reconstruct_unit_net_through_the_harness_identity(shape_name: str) -> None:
    """``active.shift(1) * asset_returns == unit_net`` — what makes fee_bps=0.0 honest.

    ``run_experiment`` computes ``weights.shift(1) * pct_change(close)``. If this identity
    ever broke, part of the transaction cost would silently vanish from the gated stream.
    """
    o, c = _panels()
    sr = session_returns(o, c)
    state = hold_state(sr.overnight, window=15)
    book = shape_book(sr.overnight, sr.intraday, state, SHAPES[shape_name], one_way_bps=1.1)
    rebuilt = book.active.shift(1).fillna(0.0) * book.asset_returns
    pd.testing.assert_frame_equal(rebuilt, book.unit_net, check_exact=False, atol=1e-15)
    # and the synthetic close really does carry those asset returns
    pd.testing.assert_frame_equal(
        book.synth_close.pct_change(fill_method=None).iloc[1:],
        book.asset_returns.iloc[1:],
        check_exact=False,
        atol=1e-12,
    )


def test_higher_cost_never_improves_the_net_book() -> None:
    o, c = _panels()
    sr = session_returns(o, c)
    state = hold_state(sr.overnight, window=15)
    cheap = shape_book(sr.overnight, sr.intraday, state, SHAPES["plain"], one_way_bps=1.0)
    dear = shape_book(sr.overnight, sr.intraday, state, SHAPES["plain"], one_way_bps=5.0)
    assert (dear.unit_net <= cheap.unit_net + 1e-15).all().all()
    # gross is cost-free and therefore identical
    pd.testing.assert_frame_equal(cheap.gross_unit_net, dear.gross_unit_net)


def test_shape_book_rejects_negative_cost() -> None:
    o, c = _panels()
    sr = session_returns(o, c)
    state = hold_state(sr.overnight, window=15)
    with pytest.raises(ValueError, match="one_way_bps"):
        shape_book(sr.overnight, sr.intraday, state, SHAPES["plain"], one_way_bps=-1.0)


# ------------------------------------------------------------------ turnover and breakeven ---
def test_annualized_turnover_counts_a_daily_round_trip_as_two_sides_per_bar() -> None:
    o, c = _flat_panels(n=300)
    sr = session_returns(o, c)
    book = shape_book(
        sr.overnight, sr.intraday, _always_on(sr.overnight.index), SHAPES["plain"], one_way_bps=0.0
    )
    assert annualized_turnover(book.sides, periods_per_year=252) == pytest.approx(504.0, rel=0.03)


def test_breakeven_matches_the_hand_computation() -> None:
    """gross 1%/night against 2 sides/day breaks even at 1e4 * 0.01 / 2 = 50 bps a side."""
    o, c = _flat_panels(n=300)
    sr = session_returns(o, c)
    book = shape_book(
        sr.overnight, sr.intraday, _always_on(sr.overnight.index), SHAPES["plain"], one_way_bps=0.0
    )
    assert breakeven_one_way_bps(book.gross_unit_net, book.sides) == pytest.approx(50.0, rel=0.03)


def test_breakeven_is_the_cost_at_which_the_net_book_flips_sign() -> None:
    o, c = _flat_panels(n=300)
    sr = session_returns(o, c)
    state = _always_on(sr.overnight.index)
    zero = shape_book(sr.overnight, sr.intraday, state, SHAPES["plain"], one_way_bps=0.0)
    be = breakeven_one_way_bps(zero.gross_unit_net, zero.sides)
    below = shape_book(sr.overnight, sr.intraday, state, SHAPES["plain"], one_way_bps=be - 5)
    above = shape_book(sr.overnight, sr.intraday, state, SHAPES["plain"], one_way_bps=be + 5)
    assert below.unit_net.iloc[3:-1].mean().mean() > 0
    assert above.unit_net.iloc[3:-1].mean().mean() < 0


def test_carry_breakeven_dominates_plain_because_turnover_collapses() -> None:
    """The pod's whole rescue thesis, as an invariant: fewer sides == higher survivable cost."""
    o, c = _panels()
    sr = session_returns(o, c)
    state = hold_state(sr.overnight, window=20)
    out = {}
    for name in ("plain", "carry"):
        bk = shape_book(sr.overnight, sr.intraday, state, SHAPES[name], one_way_bps=0.0)
        out[name] = (
            annualized_turnover(bk.sides),
            breakeven_one_way_bps(bk.gross_unit_net, bk.sides),
        )
    assert out["carry"][0] < out["plain"][0] / 5
    assert out["carry"][1] > out["plain"][1]


def test_breakeven_is_infinite_without_turnover() -> None:
    o, c = _panels()
    sr = session_returns(o, c)
    flat = pd.DataFrame(0.0, index=sr.overnight.index, columns=CODES)
    book = shape_book(sr.overnight, sr.intraday, flat, SHAPES["plain"], one_way_bps=1.0)
    assert breakeven_one_way_bps(book.gross_unit_net, book.sides) == float("inf")
