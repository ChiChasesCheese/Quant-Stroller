"""quant.alpha.index_reconstitution — add/delete event stream + flow signal (synthetic, no network).

Pins the two things easy to get wrong: (1) the event stream is a strictly-causal first difference
of PIT membership (add on entry day, delete on exit day, no phantom edge events); (2) the traded
signal never peeks at future membership — a leaky variant is caught by the harness
truncation-invariance gate while the real signal passes it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.index_reconstitution import (
    index_flow_signal,
    membership_panel,
    reconstitution_events,
)
from quant.experiment.gates import Severity, truncation_invariance_gate


def _dates(n: int, start: str = "2020-01-01") -> pd.DatetimeIndex:
    return pd.bdate_range(start, periods=n, tz="UTC")


def _membership(dates: pd.DatetimeIndex, cols: list[str], spec: dict[str, slice]) -> pd.DataFrame:
    """Boolean membership panel; ``spec`` maps a code to the row-slice where it is a member."""
    m = pd.DataFrame(False, index=dates, columns=cols)
    for code, sl in spec.items():
        m.iloc[sl, m.columns.get_loc(code)] = True
    return m


# --------------------------------------------------------------------------- events


def test_reconstitution_events_add_and_delete_days() -> None:
    dates = _dates(10)
    # AAA joins at row 3; BBB leaves at row 6; CCC is a member the whole time.
    m = _membership(
        dates, ["AAA", "BBB", "CCC"], {"AAA": slice(3, 10), "BBB": slice(0, 6), "CCC": slice(0, 10)}
    )
    ev = reconstitution_events(m)
    assert ev["AAA"].iloc[3] == 1.0  # entry day -> +1
    assert (ev["AAA"].drop(index=dates[3]) == 0.0).all()
    assert ev["BBB"].iloc[6] == -1.0  # exit day -> -1
    assert (ev["BBB"].drop(index=dates[6]) == 0.0).all()
    assert (ev["CCC"] == 0.0).all()  # never changes


def test_reconstitution_events_no_phantom_edge_event() -> None:
    # A name present from the very first row must NOT register an add on row 0.
    dates = _dates(5)
    m = _membership(dates, ["AAA"], {"AAA": slice(0, 5)})
    ev = reconstitution_events(m)
    assert (ev["AAA"] == 0.0).all()
    assert ev.shape == m.shape


def test_membership_panel_forward_fills_between_snapshots() -> None:
    # Two rebalance snapshots; membership must hold between them and be non-member before the first.
    comp = pd.DataFrame(
        {
            "date": ["2020-02-01", "2020-02-01", "2020-04-01"],
            "code": ["AAA", "BBB", "AAA"],  # BBB dropped at the April rebalance
        }
    )
    dates = pd.bdate_range("2020-01-01", "2020-05-01", tz="UTC")
    m = membership_panel(comp, dates)
    assert not m.loc[dates[dates < "2020-02-01"], "AAA"].any()  # non-member before first snapshot
    assert m.loc[pd.Timestamp("2020-03-02", tz="UTC"), "AAA"]  # held between snapshots
    assert m.loc[pd.Timestamp("2020-03-02", tz="UTC"), "BBB"]
    assert not m.loc[pd.Timestamp("2020-04-30", tz="UTC"), "BBB"]  # dropped in April


# --------------------------------------------------------------------------- signal shape/dtype


def test_signal_shape_dtype_and_gross() -> None:
    dates = _dates(60)
    cols = ["AAA", "BBB", "CCC", "DDD"]
    m = _membership(
        dates,
        cols,
        {"AAA": slice(0, 60), "BBB": slice(0, 60), "CCC": slice(0, 60), "DDD": slice(10, 60)},
    )
    close = pd.DataFrame(100.0, index=dates, columns=cols)
    w = index_flow_signal({"close": close, "membership": m}, hold=10)
    assert w.shape == close.shape
    assert (w.dtypes == np.float64).all()
    gross = w.abs().sum(axis=1)
    # days with an active event are normalized to unit gross; others are flat.
    assert np.isclose(gross.max(), 1.0)
    assert (gross <= 1.0 + 1e-9).all()


def test_long_only_when_short_disabled() -> None:
    # A-share-deployable config: no short leg, deletion reversal long -> all weights >= 0.
    dates = _dates(120)
    cols = ["AAA", "BBB", "CCC"]
    m = _membership(dates, cols, {"AAA": slice(0, 120), "BBB": slice(0, 120), "CCC": slice(0, 40)})
    close = pd.DataFrame(100.0, index=dates, columns=cols)
    w = index_flow_signal(
        {"close": close, "membership": m},
        hold=10,
        short_deletions=False,
        deletion_reversal=True,
        reversal_lag=5,
        reversal_hold=30,
    )
    assert (w >= -1e-12).to_numpy().all()  # long-only
    # CCC leaves at row 40; the reversal window later goes long CCC.
    assert w["CCC"].iloc[41:76].sum() > 0.0


def test_short_leg_present_when_enabled() -> None:
    dates = _dates(60)
    cols = ["AAA", "BBB", "CCC"]
    m = _membership(dates, cols, {"AAA": slice(0, 60), "BBB": slice(0, 60), "CCC": slice(0, 20)})
    close = pd.DataFrame(100.0, index=dates, columns=cols)
    w = index_flow_signal({"close": close, "membership": m}, hold=10, short_deletions=True)
    assert (w["CCC"].iloc[20:30] < 0.0).any()  # deletion is shorted in the flow window


def test_zero_weight_where_price_missing() -> None:
    # A deleted name whose price goes NaN after exit cannot be traded -> zero weight, not phantom.
    dates = _dates(60)
    cols = ["AAA", "BBB", "CCC"]
    m = _membership(dates, cols, {"AAA": slice(0, 60), "BBB": slice(0, 60), "CCC": slice(0, 20)})
    close = pd.DataFrame(100.0, index=dates, columns=cols)
    close.iloc[20:, close.columns.get_loc("CCC")] = np.nan  # delisted after leaving
    w = index_flow_signal({"close": close, "membership": m}, hold=10, short_deletions=True)
    assert (w["CCC"].iloc[20:] == 0.0).all()


# --------------------------------------------------------------------------- empty / NaN


def test_empty_membership_yields_zero_weights() -> None:
    dates = _dates(10)
    close = pd.DataFrame(100.0, index=dates, columns=["AAA", "BBB"])
    empty = pd.DataFrame(index=dates, columns=pd.Index([], dtype=object))
    w = index_flow_signal({"close": close, "membership": empty}, hold=5)
    assert w.shape == close.shape
    assert (w == 0.0).to_numpy().all()


def test_nan_membership_treated_as_non_member() -> None:
    dates = _dates(10)
    cols = ["AAA"]
    m = pd.DataFrame(np.nan, index=dates, columns=cols)
    ev = reconstitution_events(m)
    assert (ev["AAA"] == 0.0).all()  # NaN -> False -> no events


# --------------------------------------------------------------------------- lookahead counterexample


def _leaky_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """A deliberately look-ahead variant: it trades the addition ON the day BEFORE it happens by
    reading *next* row's membership (``shift(-1)``). Must be caught by the truncation gate."""
    close = bundle["close"]
    membership = bundle["membership"].reindex(index=close.index, columns=close.columns)
    future_add = (membership.astype(float).diff().shift(-1) > 0).astype(float)
    gross = future_add.abs().sum(axis=1)
    return future_add.div(gross.where(gross > 0.0), axis=0).fillna(0.0)


def test_truncation_gate_catches_leaky_but_passes_index_flow() -> None:
    dates = _dates(80)
    cols = ["AAA", "BBB", "CCC", "EEE"]
    # EEE joins exactly at row 60 — the truncation boundary (80 - 20) — so a signal that peeks one
    # bar ahead reveals itself at row 59, while a causal one does not.
    m = _membership(
        dates,
        cols,
        {"AAA": slice(0, 80), "BBB": slice(0, 80), "CCC": slice(30, 80), "EEE": slice(60, 80)},
    )
    close = pd.DataFrame(
        100.0
        * (
            1
            + pd.DataFrame(
                np.random.default_rng(0).normal(0, 0.01, (80, 4)), index=dates, columns=cols
            )
        ).cumprod(),
        index=dates,
        columns=cols,
    )
    bundle = {"close": close, "membership": m}

    leaky = truncation_invariance_gate(_leaky_signal, bundle)
    assert leaky.severity is Severity.FAIL  # peeking at future membership is caught

    clean = truncation_invariance_gate(
        lambda b: index_flow_signal(b, hold=10, short_deletions=True), bundle
    )
    assert clean.severity is Severity.OK  # our signal reads only past membership
