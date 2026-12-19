"""`audit_bars` criteria are not all universal: price semantics vs level semantics (qs-e1nu.24).

`quant.data.panel.cross_market_close_panel` calls `raise_if_failed()` on every **kept** series,
and the `OHLC <= 0` criterion in `_check_ohlc` misreads the whole negative-rate era as a defect on
**yield / rate level** series. Measured (committed cross-market archive): DE1Y has **2092**
negative days, FR3M 2127, ES3M 1913, DE10Y 788; US3M has 10 days (the 2008/2020 bill squeezes --
those are real market moves). So the helper is **unusable** on a yield panel, and
`research/bond_term_carry_prep.py` and `research/cn_fut_carry_round2.py` could only re-implement
its semantics inline.

The ticket underestimated the scope. Here all **five** criteria that imply price semantics are
listed, and the interface is designed once, instead of fixing a single one -- fixing just one is
exactly the "half a seam" this epic exists to eliminate:

| Criterion | What it asks of a level series |
| --- | --- |
| `ohlc_sanity` | "price > 0" -- the negative-rate era is honest data |
| `constant_series` | "close not moving = placeholder" -- a pinned central-bank rate really does not move |
| `staleness` | counts `volume == 0` -- a yield panel has no meaningful volume |
| `outliers` | `log(x_t/x_{t-1})` -- **undefined** once a series crosses zero |
| `ohlc_basis_consistency` | "open/close share an adjustment basis?" -- yields have no splits or dividends |

**The direction is "which questions can be asked", not "loosen the gate"** (#648 precedent: the
report is not muted, only the raise arms the price side). Under level semantics a raise is just as
fatal, and every askable criterion (high/low ordering, jumps, flat stretches) is still there; what
is swapped out are the questions that are **meaningless** for this kind of data.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity, audit_bars

_N = 800


def _bars(close: np.ndarray) -> pd.DataFrame:
    """A close-only OHLC series (O=H=L=C) -- exactly the shape of a cross-market yield panel."""
    idx = pd.date_range("2015-01-01", periods=len(close), freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.zeros(len(close)),
        }
    )


def _negative_rate_era() -> pd.DataFrame:
    """A yield level that walks into negative territory and back -- the DE1Y 2015-2022 shape."""
    rng = np.random.default_rng(3)
    drift = np.linspace(0.6, -0.7, _N)
    return _bars(drift + rng.normal(0.0, 0.01, _N))


def _price_series() -> pd.DataFrame:
    rng = np.random.default_rng(5)
    return _bars(100.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.01, _N))))


# ---------------------------------------------------------------------------------------
# 1 · level semantics: negative rates no longer FAIL by mistake
# ---------------------------------------------------------------------------------------


def test_a_negative_rate_era_does_not_fail_under_level_semantics() -> None:
    """Core contract: once level is declared, negative values are not a defect."""
    rep = audit_bars(_negative_rate_era(), semantics="level")

    assert rep.worst is not Severity.FAIL, [
        (c.name, c.severity.value, c.detail) for c in rep.checks if c.severity is Severity.FAIL
    ]
    rep.raise_if_failed()  # this is exactly the step cross_market_close_panel takes


def test_the_same_series_does_fail_under_price_semantics_positive_control() -> None:
    """Positive control: the same series **does** FAIL under price semantics -- so the green above
    is "asked a different question", not "the fixture never had negatives"."""
    rep = audit_bars(_negative_rate_era(), semantics="price")

    failed = {c.name for c in rep.checks if c.severity is Severity.FAIL}

    assert "ohlc_sanity" in failed


def test_the_fixture_really_is_negative_for_a_long_stretch_positive_control() -> None:
    """Second positive control: the fixture really has a large negative stretch (else both
    above are vacuous)."""
    close = _negative_rate_era()["close"]

    assert int((close < 0).sum()) > 200


# ---------------------------------------------------------------------------------------
# 2 · level semantics still catch bad prints (the other half of the acceptance criteria)
# ---------------------------------------------------------------------------------------


def test_a_zero_fake_print_is_still_caught_under_level_semantics() -> None:
    """Acceptance: level still catches `0.000` false-print spikes -- relaxing the positivity
    assertion is not abandoning the health check.

    This is the whole reason for swapping the "positivity assertion" for an "absolute jump":
    the same bad print, measured with a different ruler.
    """
    close = np.full(_N, 4.9)
    close[400] = 0.0  # a one-day false print
    rep = audit_bars(_bars(close), semantics="level")

    assert rep.worst is Severity.FAIL
    ohlc = next(c for c in rep.checks if c.name == "ohlc_sanity")
    assert ohlc.severity is Severity.FAIL
    assert ohlc.detail["level_spikes"] == 1  # counts **that one** bar, not its two legs


def test_a_one_way_regime_step_is_not_a_spike_positive_control() -> None:
    """Positive control (false-positive direction, where this criterion is most likely to hurt): a
    **one-way** policy step is not a spike.

    A criterion that cannot tell "goes out and comes back" from "goes out and stays" would flag
    every rate hike as a defect -- which just swaps `_check_ohlc` from one criterion asking the
    wrong question for another one asking the wrong question.
    """
    from quant.data.quality import _level_spikes

    close = np.concatenate([np.full(400, 0.25), np.full(_N - 400, 2.75)])

    rep = audit_bars(_bars(close), semantics="level")

    assert _level_spikes(close) == 0
    assert next(c for c in rep.checks if c.name == "ohlc_sanity").severity is Severity.OK
    assert rep.worst is not Severity.FAIL


def test_a_pegged_rate_is_reported_but_not_fatal() -> None:
    """A central bank pins the rate = close really does not move. Still **reported** (#648: the
    report is not muted), but not fatal."""
    rep = audit_bars(_bars(np.full(_N, 0.0)), semantics="level")
    const = next(c for c in rep.checks if c.name == "constant_series")

    assert const.severity is Severity.WARN
    assert rep.worst is not Severity.FAIL


def test_a_flat_price_is_still_fatal_positive_control() -> None:
    """Positive control: the same criterion still FAILs under price semantics -- the downgrade
    only happens on the level side."""
    rep = audit_bars(_bars(np.full(_N, 100.0)), semantics="price")

    assert next(c for c in rep.checks if c.name == "constant_series").severity is Severity.FAIL


def test_level_semantics_drops_the_questions_a_level_cannot_be_asked() -> None:
    """`quote_bounce` / `ohlc_basis_consistency` do **not appear** under level.

    Skipping beats confidently answering a wrong question: the former infers bid/ask bounce from
    the first-order autocorrelation of `close.pct_change()`, the latter asks whether open/close
    share an **adjustment** basis -- yields have neither a bid/ask bounce construction nor splits.
    """
    names = {c.name for c in audit_bars(_negative_rate_era(), semantics="level").checks}

    assert "quote_bounce" not in names
    assert "ohlc_basis_consistency" not in names


# ---------------------------------------------------------------------------------------
# 3 · price semantics unchanged bit for bit (golden sample)
# ---------------------------------------------------------------------------------------


def test_price_semantics_unchanged() -> None:
    """Golden sample: explicit `semantics="price"` is **field-for-field identical** to passing
    nothing, and no criterion is missing.

    This guards that adding "a new knob" did not quietly change the default path -- every
    existing caller in this repo takes the default.
    """
    df = _price_series()

    default = audit_bars(df)
    explicit = audit_bars(df, semantics="price")

    assert [(c.name, c.severity, c.message, c.detail) for c in default.checks] == [
        (c.name, c.severity, c.message, c.detail) for c in explicit.checks
    ]
    assert {c.name for c in default.checks} == {
        "schema",
        "sample_size",
        "ohlc_sanity",
        "constant_series",
        "staleness",
        "quote_bounce",
        "outliers",
        "ohlc_basis_consistency",
        "freshness_regimes",
    }


def test_the_outlier_measure_is_the_one_the_semantics_calls_for() -> None:
    """`outliers` measures log returns under price and absolute differences under level --
    because once a level crosses zero `log(x_t/x_{t-1})` is undefined, and 0.05% -> 0.10% is a
    +69% log return yet an unremarkable day."""
    price = next(c for c in audit_bars(_price_series()).checks if c.name == "outliers")
    level = next(
        c
        for c in audit_bars(_negative_rate_era(), semantics="level").checks
        if c.name == "outliers"
    )

    assert "threshold_abs_logret" in price.detail
    assert "threshold_abs_level_step" in level.detail


def test_the_log_return_measure_would_have_been_undefined_positive_control() -> None:
    """Positive control: swapping the ruler is not an aesthetic choice -- the old ruler
    computes NaN on this series."""
    close = _negative_rate_era()["close"].to_numpy(dtype="float64")

    with np.errstate(divide="ignore", invalid="ignore"):
        logret = np.log(close[1:] / close[:-1])

    assert np.isnan(logret).any(), "fixture never crosses zero -- this control measures nothing"


# ---------------------------------------------------------------------------------------
# 4 · cross_market_close_panel works on a yield panel
# ---------------------------------------------------------------------------------------


@pytest.fixture
def yield_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Swap the raw seam for two hand-made yield levels -- zero fornax dependency, zero disk."""
    import quant.data.raw as raw

    frames = {"DE1Y": _negative_rate_era(), "US10Y": _bars(np.linspace(1.5, 3.0, _N))}
    monkeypatch.setattr(raw, "raw_has_exchange", lambda *a, **k: True)
    monkeypatch.setattr(raw, "raw_bars", lambda _ex, code, **k: frames[code].copy())


def test_cross_market_close_panel_accepts_a_yield_basket(yield_zone: None) -> None:
    """Acceptance: the helper can now build a yield panel -- exactly what the two research
    scripts were forced to re-implement inline."""
    from quant.data.panel import cross_market_close_panel

    close, traded, audit = cross_market_close_panel(
        ["DE1Y", "US10Y"], min_years=1.0, semantics="level"
    )

    assert list(close.columns) == ["DE1Y", "US10Y"]
    assert all(a["kept"] for a in audit.values())
    assert traded.shape == close.shape
    # the negative-rate stretch **was kept**, not a green bought by dropping it
    assert (close["DE1Y"] < 0).sum() > 200


def test_the_same_basket_loses_europe_under_price_semantics_positive_control(
    yield_zone: None,
) -> None:
    """Positive control: the same basket under default (price) semantics **cannot keep** the
    negative-rate series.

    The measured shape is one step earlier than the ticket described: `max_abs_return` (a price
    rule -- a >100% day is a misprint) drops DE1Y before the audit even runs, on the grounds of an
    "impossible move" -- because a rate going from -0.01 to +0.01 is a -200% "return" on a price
    basis. So under price semantics the helper does not "raise"; it **silently deletes Europe's
    whole negative-rate history**, leaving only US10Y which never went negative. That is exactly
    why `research/bond_term_carry_prep.py` refuses to use it, and silently deleted data is harder
    to notice than a raise.
    """
    from quant.data.panel import cross_market_close_panel

    close, _traded, audit = cross_market_close_panel(["DE1Y", "US10Y"], min_years=1.0)

    assert audit["DE1Y"]["kept"] is False
    assert "impossible" in str(audit["DE1Y"]["reason"])
    assert list(close.columns) == ["US10Y"]
