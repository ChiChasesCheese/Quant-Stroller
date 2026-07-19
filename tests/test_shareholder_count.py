"""quant.alpha.shareholder_count — Δlog(share_holders) construction + PIT panel contract.

Pins the three things easy to get wrong: (1) the quarter-over-quarter Δlog and its sign
(concentration = -Δ, so a shrinking holder base scores positive); (2) the panel is strictly
point-in-time — a count is visible from its ``pub_date`` and never a bar before, and a truncation
of future disclosures leaves every earlier date byte-identical (the lookahead counter-example);
(3) cross-sectional residualization removes a control cleanly. No network.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.shareholder_count import (
    holder_delta_events,
    residualize_cross_section,
    shareholder_pit_panel,
)


def _records(
    code: str, period_ends: list[str], holders: list[float], lag_days: int = 45
) -> pd.DataFrame:
    rows = []
    for pe_str, h in zip(period_ends, holders, strict=True):
        pe = pd.Timestamp(pe_str, tz="UTC")
        rows.append(
            {
                "code": code,
                "end_date": pe,
                "pub_date": pe + pd.Timedelta(days=lag_days),
                "share_holders": float(h),
            }
        )
    return pd.DataFrame(rows)


def test_delta_sign_shrinking_holders_scores_positive_concentration() -> None:
    # holders halve then double: Δlog is -ln2 then +ln2; concentration is the negation.
    recs = _records("AAA", ["2020-03-31", "2020-06-30", "2020-09-30"], [40000, 20000, 40000])
    ev = holder_delta_events(recs).sort_values("pub_date").reset_index(drop=True)
    assert len(ev) == 2  # first period has no prior → no event
    assert ev.loc[0, "dlog_holders"] < 0  # holders shrank
    assert ev.loc[0, "concentration"] > 0  # concentration score positive
    assert np.isclose(ev.loc[0, "concentration"], np.log(2), atol=1e-9)
    assert np.isclose(ev.loc[1, "concentration"], -np.log(2), atol=1e-9)


def test_event_anchored_to_pubdate_not_period_end() -> None:
    recs = _records("BBB", ["2020-03-31", "2020-06-30"], [10000, 8000], lag_days=50)
    ev = holder_delta_events(recs)
    assert ev["pub_date"].iloc[0] == pd.Timestamp("2020-06-30", tz="UTC") + pd.Timedelta(days=50)


def test_first_print_wins_over_restatement() -> None:
    recs = _records("CCC", ["2020-03-31", "2020-06-30"], [10000, 5000])
    # a later restatement of Q2 with a different count must not create a new event nor change Δ.
    restate = _records("CCC", ["2020-06-30"], [9999])
    restate["pub_date"] = restate["pub_date"] + pd.Timedelta(days=200)
    ev = holder_delta_events(pd.concat([recs, restate], ignore_index=True))
    ev1 = holder_delta_events(recs)
    assert len(ev) == len(ev1) == 1
    assert np.isclose(ev["dlog_holders"].iloc[0], ev1["dlog_holders"].iloc[0])


def test_pit_panel_visible_from_pubdate_never_before() -> None:
    dates = pd.bdate_range("2020-01-01", periods=120, tz="UTC")
    recs = _records("ZZ", ["2019-12-31", "2020-03-31"], [10000, 6000], lag_days=0)
    # only the second event (2020-03-31, pub 2020-03-31) yields a Δ; place it on the grid
    ev = holder_delta_events(recs)
    pub = ev["pub_date"].iloc[0]
    panel = shareholder_pit_panel(ev, dates, stale_days=1000)
    before = dates[dates < pub]
    assert panel.loc[before, "ZZ"].isna().all()  # strictly NaN before disclosure
    on_after = dates[dates >= pub]
    assert panel.loc[on_after[0], "ZZ"] == panel.loc[on_after[0], "ZZ"]  # finite from pub_date


def test_lookahead_truncation_invariance_counterexample() -> None:
    # The death-line guarantee: truncating FUTURE disclosures must not alter any earlier panel cell.
    dates = pd.bdate_range("2019-06-01", periods=400, tz="UTC")
    recs = _records(
        "DD",
        ["2019-06-30", "2019-09-30", "2019-12-31", "2020-03-31", "2020-06-30"],
        [50000, 45000, 40000, 30000, 20000],
        lag_days=40,
    )
    events = holder_delta_events(recs)
    full = shareholder_pit_panel(events, dates, stale_days=200)
    # drop the last two disclosures (the "future") and rebuild
    cutoff = events["pub_date"].sort_values().iloc[-2]
    trunc_events = events[events["pub_date"] < cutoff]
    trunc = shareholder_pit_panel(trunc_events, dates, stale_days=200)
    shared = dates[dates < cutoff]
    a = full.reindex(shared).reindex(columns=["DD"])
    b = trunc.reindex(shared).reindex(columns=["DD"])
    # equal where both finite, and identical NaN pattern → no future leak into the past
    assert (a.isna().to_numpy() == b.isna().to_numpy()).all()
    both = a.notna() & b.notna()
    assert np.allclose(a.to_numpy()[both.to_numpy()], b.to_numpy()[both.to_numpy()], atol=1e-12)


def test_pit_panel_expires_when_stale() -> None:
    dates = pd.bdate_range("2020-01-01", periods=200, tz="UTC")
    recs = _records("EE", ["2019-06-30", "2019-09-30"], [10000, 7000], lag_days=0)
    ev = holder_delta_events(recs)  # one event, pub 2019-09-30 (before grid start)
    panel = shareholder_pit_panel(ev, dates, stale_days=30)
    # the only disclosure is > 30 days before the grid starts → everything stale → all NaN
    assert panel["EE"].isna().all() if "EE" in panel.columns else panel.empty


def test_empty_and_nonpositive_holders() -> None:
    empty = pd.DataFrame(columns=["code", "end_date", "pub_date", "share_holders"])
    ev = holder_delta_events(empty)
    assert list(ev.columns) == ["code", "pub_date", "dlog_holders", "concentration"] and ev.empty
    # non-positive / NaN counts are dropped (log undefined) → no spurious events
    recs = _records("FF", ["2020-03-31", "2020-06-30", "2020-09-30"], [10000, 0.0, np.nan])
    assert holder_delta_events(recs).empty
    dates = pd.bdate_range("2020-01-01", periods=5, tz="UTC")
    panel = shareholder_pit_panel(ev, dates)
    assert panel.empty or panel.isna().all().all()


def test_panel_shape_and_dtype() -> None:
    dates = pd.bdate_range("2020-01-01", periods=80, tz="UTC")
    recs = pd.concat(
        [
            _records("AAA", ["2019-12-31", "2020-03-31"], [10000, 8000], lag_days=10),
            _records("BBB", ["2019-12-31", "2020-03-31"], [20000, 25000], lag_days=10),
        ],
        ignore_index=True,
    )
    panel = shareholder_pit_panel(holder_delta_events(recs), dates)
    assert panel.index.equals(pd.DatetimeIndex(dates))
    assert set(panel.columns) <= {"AAA", "BBB"}
    assert panel.to_numpy().dtype == np.float64


def test_residualize_removes_a_perfect_control() -> None:
    # score = 3*control + noise-free constant → residual should be ~0 everywhere valid.
    dates = pd.bdate_range("2020-01-01", periods=3, tz="UTC")
    cols = [f"c{i}" for i in range(12)]
    rng = np.random.default_rng(0)
    ctrl = pd.DataFrame(rng.normal(size=(3, 12)), index=dates, columns=cols)
    score = 3.0 * ctrl + 5.0
    resid = residualize_cross_section(score, {"x": ctrl})
    assert np.allclose(resid.to_numpy(), 0.0, atol=1e-8)


def test_residualize_passes_through_when_too_few_names() -> None:
    dates = pd.bdate_range("2020-01-01", periods=2, tz="UTC")
    cols = ["a", "b", "c"]
    score = pd.DataFrame([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], index=dates, columns=cols)
    ctrl = pd.DataFrame([[1.0, 0.0, 1.0], [0.0, 1.0, 0.0]], index=dates, columns=cols)
    resid = residualize_cross_section(score, {"x": ctrl}, min_names=8)
    # fewer than min_names → unchanged
    assert np.allclose(resid.to_numpy(), score.to_numpy())
