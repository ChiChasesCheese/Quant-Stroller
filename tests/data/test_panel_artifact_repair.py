"""qs-yhs1 — date-local adjustment-artifact repair in the data layer.

The research script ``research/scout_gate_stack_e2e.py`` used to drop 8 tickers from the
*entire* 2010-2026 history because each carried one bad print. Whole-name removal keyed on a
realized-return criterion (">50% single-day move") is outcome-correlated selection: three of
the eight were merger delistings — exactly what a survivorship-free panel exists to carry —
and one (DHR) was a 16-year winner deleted over a single 2016 spinoff step.

The repair belongs in the data layer, per **date**, not per name. These tests pin the two
boundaries that give the change its value:

1. a name with ONE artifact day keeps the rest of its history;
2. a genuine, volume-corroborated crash (COVID-class -50%) is NOT erased.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.artifacts import clean_panel, repair_adjustment_artifacts

N = 300
SPLIT_AT = 150
BASE_VOLUME = 1_000_000.0


def _idx(n: int = N) -> pd.DatetimeIndex:
    return pd.bdate_range("2015-01-01", periods=n, tz="UTC")


def _flat_panel(n: int = N) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Two names on a gentle uptrend plus a flat baseline volume panel."""
    idx = _idx(n)
    close = pd.DataFrame(
        {"A": 100.0 + np.arange(n) * 0.01, "B": 50.0 + np.arange(n) * 0.01}, index=idx
    )
    volume = pd.DataFrame(BASE_VOLUME, index=idx, columns=["A", "B"], dtype=float)
    return close, volume


# --------------------------------------------------------------- boundary 1: local repair
def test_one_day_artifact_does_not_cost_the_ticker_its_whole_history() -> None:
    """An unadjusted 3:1 split (the WMT class) is repaired *at that date*.

    Whole-name exclusion would make column A vanish; a date-local back-adjustment keeps every
    one of its 300 bars and only removes the one fictitious return."""
    close, volume = _flat_panel()
    close.iloc[SPLIT_AT:, 0] /= 3.0  # unadjusted 3:1 split, no volume spike

    cleaned, _n, dropped = clean_panel(close, volume=volume)

    assert dropped == [], "a single bad print must not delete a name"
    assert cleaned["A"].notna().all(), "the ticker's whole history must survive the repair"
    assert cleaned.shape == close.shape
    rets = cleaned["A"].pct_change(fill_method=None)
    assert rets.abs().max() < 0.01, "the phantom -50% return must be gone after repair"
    # the repair is a *rescale*, not a deletion: pre-split bars are halved, post-split untouched
    assert cleaned["A"].iloc[SPLIT_AT] == pytest.approx(close["A"].iloc[SPLIT_AT])
    # (rel tolerance: the back-adjustment uses the *measured* step ratio, which on a drifting
    # price is 1/3 only to within one bar of drift — that is the correct vendor behaviour)
    assert cleaned["A"].iloc[0] == pytest.approx(close["A"].iloc[0] / 3.0, rel=1e-3)
    assert cleaned["B"].equals(close["B"]), "a clean neighbour is untouched"


def test_repair_returns_a_price_scale_panel_so_ohlc_stay_coherent() -> None:
    """The repair must be expressible as a per-cell price multiplier — otherwise a rescaled
    close would sit outside its own unrescaled high/low."""
    close, volume = _flat_panel()
    close.iloc[SPLIT_AT:, 0] /= 3.0

    repaired, scale, repairs = repair_adjustment_artifacts(close, volume)

    assert [r.code for r in repairs] == ["A"]
    assert repairs[0].kind == "step"
    assert repairs[0].date == str(close.index[SPLIT_AT].date())
    assert repairs[0].ratio == pytest.approx(1 / 3, rel=1e-3)
    assert scale["A"].iloc[0] == pytest.approx(1 / 3, rel=1e-3)
    assert scale["A"].iloc[SPLIT_AT] == pytest.approx(1.0)
    assert (scale["B"] == 1.0).all()
    assert repaired["A"].equals(close["A"] * scale["A"])


# --------------------------------------------------------------- boundary 2: keep real events
def test_volume_corroborated_crash_is_kept() -> None:
    """2020-03-09 oil crash class: a one-way -50% on 10x volume is a market event, not an
    artifact. A survivorship-free panel MUST carry it."""
    close, volume = _flat_panel()
    close.iloc[SPLIT_AT:, 0] *= 0.4
    volume.iloc[SPLIT_AT, 0] = 10 * BASE_VOLUME  # the crash traded enormous volume

    repaired, _scale, repairs = repair_adjustment_artifacts(close, volume)

    assert repairs == [], "a volume-corroborated crash must not be 'repaired' away"
    assert repaired["A"].equals(close["A"])
    cleaned, _n, dropped = clean_panel(close, volume=volume)
    assert dropped == []
    assert cleaned["A"].pct_change(fill_method=None).min() == pytest.approx(-0.6, rel=1e-3)


def test_merger_delisting_terminal_print_only_costs_the_terminal_bars() -> None:
    """CBE/MYL class: the last print of a merger delisting is garbage (79.4 -> 0.07). Only the
    terminal bars go; the years of real history before the merger stay tradeable."""
    close, volume = _flat_panel()
    close.iloc[-1, 0] = 0.07  # terminal garbage print, no continuing history

    cleaned, _n, dropped = clean_panel(close, volume=volume)

    assert dropped == [], "a terminal bad print must not delete the pre-merger history"
    assert np.isnan(cleaned["A"].iloc[-1])
    assert cleaned["A"].iloc[:-1].notna().all()
    assert cleaned["A"].iloc[0] == pytest.approx(close["A"].iloc[0]), "no spurious rescale"


def test_ipo_first_days_are_exempt_not_repaired() -> None:
    """A name with no trailing baseline (fresh IPO) can be neither proven a market event nor an
    artifact — audit_panels already exempts it, so the repairer must not silently rescale it."""
    close, volume = _flat_panel()
    close.iloc[:2, 0] = np.nan  # A starts trading on bar 2
    close.iloc[3, 0] = close.iloc[2, 0] * 0.4  # violent, uncorroborated early move

    _repaired, _scale, repairs = repair_adjustment_artifacts(close, volume)

    assert repairs == []


def test_without_a_volume_panel_behaviour_is_unchanged() -> None:
    """Volume is the evidence that separates an artifact from an event. With no volume panel
    there is no evidence, so ``clean_panel`` must behave exactly as it did before qs-yhs1."""
    close, volume = _flat_panel()
    close.iloc[SPLIT_AT:, 0] /= 3.0

    without = clean_panel(close)
    with_vol = clean_panel(close, volume=volume)

    assert without[0].equals(close), "no volume -> no repair (and nothing NaN'd here)"
    assert not with_vol[0].equals(close)


def test_repaired_panel_clears_the_audit_gate_that_the_raw_one_fails() -> None:
    """End to end: a narrow basket with one unadjusted split FAILs ``audit_panels``; after the
    data layer's date-local repair the same basket passes — no name was removed."""
    from quant.data.quality import Severity, audit_panels

    n = 120
    idx = _idx(n)
    close = pd.DataFrame(
        {f"S{i}": 100.0 + np.arange(n) * 0.05 for i in range(6)}, index=idx, dtype=float
    )
    volume = pd.DataFrame(BASE_VOLUME, index=idx, columns=close.columns, dtype=float)
    close.iloc[60:, 0] /= 3.0  # unadjusted 3:1 split on S0

    raw = audit_panels({"close": close, "volume": volume})
    assert any(
        c.name == "panel_phantom_move" and c.severity is Severity.FAIL for c in raw.checks
    ), "precondition: the unrepaired panel must fail the gate"

    repaired, scale, _repairs = repair_adjustment_artifacts(close, volume)
    fixed = audit_panels({"close": repaired, "volume": volume * scale.notna()})
    assert fixed.ok
    assert list(repaired.columns) == list(close.columns), "no name was dropped"
