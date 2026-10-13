"""qs-5sph — deep_macro_trend annualises at 252 on a union calendar of ~280 bars a year.

``research/deep_macro_trend_e2e.py`` scores an eleven-market panel built by
:func:`quant.data.panel.cross_market_close_panel`, whose index is the UNION of every market's
sessions — other markets' holidays and the Saturday sessions Taiwan / Korea / Japan / Hong Kong
traded until 1989-2001 all become bars. Measured on fornax (podV, qs-2ytu.7,
``results_dtb3_history.json``): **13,412 OOS bars over 47.96 calendar years = 279.6 bars/yr**.
The script nevertheless hard-codes ``periods_per_year=252`` for the harness (``COMMON``), for
its own ``_sharpe`` and for the DSR arms, so every Sharpe it reports is understated by
``sqrt(252/279.6) = 0.949`` (~5%), and the family's annual trial dispersion is converted to a
per-bar benchmark with the wrong factor. The carry charge already knows this calendar — it
accrues on ACT/365.25 precisely because "a union-calendar panel has ~280 bars/yr"
(:class:`quant.core.financing.CarryConvention`) — the Sharpe annualisation does not.

Fixed (podY_annualise): the script annualises every number at ONE ``periods_per_year`` measured
on the scored window (:func:`quant.core.clock.realized_periods_per_year`, via
``deep_macro_trend_e2e.annualisation``); ``--annualise 252`` survives only to reproduce the runs
recorded before the fix. The claim below is now a permanent regression guard.

Offline: a two-market union calendar (a Mon-Fri market + a Mon-Sat market, as TWII/KS11 traded
until 2001) is built through the real panel builder under a tmp raw root; the script is imported
from its file. No fornax data, no network.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import numpy as np
import pandas as pd
import pytest

from quant.data.panel import cross_market_close_panel

_E2E = Path(__file__).resolve().parents[2] / "research" / "deep_macro_trend_e2e.py"


def _e2e() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deep_macro_trend_e2e_probe", _E2E)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(root: Path, code: str, index: pd.DatetimeIndex) -> None:
    d = root / "raw" / "eodhd" / "eod" / "INDX"
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(len(index))
    px = 100 * np.cumprod(1 + rng.normal(0.0, 0.01, len(index)))
    pd.DataFrame(
        {
            "date": index.tz_localize(None),
            "open": px,
            "high": px,
            "low": px,
            "close": px,
            "adjusted_close": px,
            "volume": 1.0,
        }
    ).to_parquet(d / f"{code}.parquet")


def _union_index(root: Path) -> pd.DatetimeIndex:
    days = pd.date_range("1990-01-01", "1999-12-31", freq="D", tz="UTC")
    _write(root, "WEEKDAY", days[days.dayofweek < 5])
    _write(root, "SATURDAY", days[days.dayofweek < 6])  # Mon-Sat sessions (TWII/KS11 to 2001)
    close, _traded, _audit = cross_market_close_panel(["WEEKDAY", "SATURDAY"], root=root)
    return pd.DatetimeIndex(close.index)


def _bars_per_year(index: pd.DatetimeIndex) -> float:
    return len(index) / ((index[-1] - index[0]).days / 365.25)


def _annualisation_error(sharpe: Callable[[pd.Series], float], index: pd.DatetimeIndex) -> float:
    """The detector: |reported / calendar-true - 1| for a Sharpe function on ``index``.

    Calendar-true = per-bar mean/std x sqrt(bars per calendar year) on the same sample, so the
    ratio isolates the annualisation factor from sampling noise.
    """
    r = pd.Series(np.random.default_rng(1).normal(0.0004, 0.01, len(index)), index=index)
    per_bar = float(r.mean() / r.std())
    true = per_bar * np.sqrt(_bars_per_year(index))
    return abs(sharpe(r) / true - 1.0)


def test_deep_macro_trend_annualises_at_its_own_bar_rate(tmp_path: Path) -> None:
    e2e = _e2e()
    index = _union_index(tmp_path)
    assert _bars_per_year(index) > 300  # the fixture really is a Mon-Sat union calendar
    ppy = e2e.annualisation(index)  # the script's DEFAULT convention
    assert ppy == pytest.approx(_bars_per_year(index), rel=0.02)
    assert _annualisation_error(lambda r: e2e._sharpe(r, ppy), index) < 0.01
    # nothing left that would annualise at 252 behind the convention's back
    assert "periods_per_year" not in e2e.COMMON
    src = _E2E.read_text()
    assert "periods_per_year=252" not in src
    assert "sqrt(252)" not in src


def test_the_detector_fires_on_a_known_mismatch_positive_control(tmp_path: Path) -> None:
    """Given a Sharpe hard-wired to 252 on a 7-day calendar, the detector must fire; given one
    annualised at the index's own bar rate it must stay quiet."""
    index = pd.date_range("2018-01-01", "2023-12-31", freq="D", tz="UTC")  # ~365 bars/yr

    def at(ppy: float) -> Callable[[pd.Series], float]:
        return lambda r: float(r.mean() / r.std() * np.sqrt(ppy))

    assert _annualisation_error(at(252.0), index) > 0.15  # sqrt(252/365) = 0.83
    assert _annualisation_error(at(_bars_per_year(index)), index) < 1e-9
    # and the union-calendar fixture is what it claims to be
    union = _union_index(tmp_path)
    assert _bars_per_year(union) == pytest.approx(313, rel=0.01)
    # the script's own legacy convention is exactly the defect the claim guards against
    legacy = _e2e().annualisation(union, "252")
    assert _annualisation_error(at(legacy), union) > 0.05  # sqrt(252/313) = 0.897
