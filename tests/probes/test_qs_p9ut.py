"""qs-p9ut — the xs_momentum deep_* scripts annualise at 252 on a ~280 bar/yr union calendar.

Same defect as qs-5sph, in the two sibling scripts that score the same kind of panel.
``research/deep_country_xs_momentum_e2e.py`` (exp_id ``deep_country_xs_mom_12_1``) and
``research/deep_breadth_xs_momentum_e2e.py`` (``deep_breadth_xs_mom_3block``) both build their panel
with :func:`quant.data.panel.cross_market_close_panel`. That index is the UNION of every market's
sessions: other markets' holidays become bars, and so do the Saturdays that Taiwan / Korea traded
until 2001. Both scripts nevertheless pass ``periods_per_year=252`` to ``run_experiment`` and to
their own decade table. Canonical ledger rows on record (``research/ledger_snapshot.parquet``):

* ``deep_country_xs_mom_12_1``: 13,412 OOS bars, 1978-07-20 -> 2026-07-06 = **279.6 bars/yr**,
  recorded ``periods_per_year`` 252;
* ``deep_breadth_xs_mom_3block``: 13,381 OOS bars, 1978-06-14 -> 2026-07-06 = **278.4 bars/yr**,
  recorded ``periods_per_year`` 252.

So both headline Sharpes are understated by ``sqrt(252/279) = 0.95``, and any DSR benchmark built
from an annual trial dispersion is converted to per-bar units with the wrong factor.

The claim is checked end to end. Each script's ``main()`` runs on a synthetic union calendar (a
Mon-Fri market plus a Mon-Sat market, built through the real panel builder under a tmp raw root)
into a tmp ledger. The ledger row's ``periods_per_year`` is then compared with the realised bar
rate of the window that row itself says it scored. No fornax data, no network.

Fixed (podAB_union_annualise, qs-2ytu.13): both scripts annualise every number at ONE
``periods_per_year`` measured on the scored window (:func:`quant.core.clock.
realized_periods_per_year`, via each script's ``annualisation``); ``--annualise 252`` survives
only to reproduce the rows recorded before the fix. The claims below are now permanent
regression guards.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pandas as pd
import pytest

from quant.experiment.ledger import LedgerRoot, load_ledger

_RESEARCH = Path(__file__).resolve().parents[2] / "research"
_COUNTRY = _RESEARCH / "deep_country_xs_momentum_e2e.py"
_BREADTH = _RESEARCH / "deep_breadth_xs_momentum_e2e.py"
#: |recorded / realised - 1| above this is a material mis-annualisation (Sharpe off by ~0.5%).
TOL = 0.01


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(root: Path, code: str, index: pd.DatetimeIndex, seed: int) -> None:
    d = root / "raw" / "eodhd" / "eod" / "INDX"
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    px = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, len(index)))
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


_DAYS = pd.date_range("1988-01-01", "1999-12-31", freq="D", tz="UTC")
WEEKDAYS = _DAYS[_DAYS.dayofweek < 5]
MON_SAT = _DAYS[_DAYS.dayofweek < 6]  # the Saturday sessions TWII / KS11 traded until 2001


def _raw_root(root: Path, weekday: list[str], saturday: list[str]) -> None:
    for i, code in enumerate(weekday):
        _write(root, code, WEEKDAYS, seed=i)
    for i, code in enumerate(saturday):
        _write(root, code, MON_SAT, seed=100 + i)


def _realised(row: pd.Series) -> float:
    """Bar intervals per ACT/365.25 year over the window the row says it scored."""
    span = pd.Timestamp(row["oos_end"]) - pd.Timestamp(row["oos_start"])
    return (int(row["oos_n_bars"]) - 1) / (span.days / 365.25)


def _annualisation_gap(row: pd.Series) -> float:
    """The detector: |recorded periods_per_year / realised bar rate - 1| for one ledger row."""
    return abs(float(row["periods_per_year"]) / _realised(row) - 1.0)


def _run_main(
    path: Path, name: str, tmp: Path, monkeypatch: pytest.MonkeyPatch, **patch: object
) -> pd.Series:
    """Run a script's ``main()`` against the tmp raw root into a tmp ledger; return its row."""
    ledger = tmp / "ledger"
    monkeypatch.setenv("QUANT_RAW_ROOT", str(tmp))
    monkeypatch.setenv("QUANT_LEDGER", str(ledger))
    monkeypatch.setattr(sys, "argv", [str(path)])
    mod = _load(path, name)
    monkeypatch.setattr(mod, "LEDGER", LedgerRoot.canonical())
    monkeypatch.setattr(mod, "OUT_JSON", tmp / "out.json")
    for k, v in patch.items():
        monkeypatch.setattr(mod, k, v)
    mod.main()
    rows = load_ledger(LedgerRoot.canonical())
    assert len(rows) == 1, rows["exp_id"].tolist()
    return rows.iloc[0]


def test_deep_country_xs_momentum_annualises_at_its_own_bar_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raw_root(tmp_path, weekday=["GSPC", "GDAXI"], saturday=["TWII", "KS11"])
    row = _run_main(_COUNTRY, "deep_country_probe", tmp_path, monkeypatch, MIN_YEARS=5.0)
    assert row["exp_id"] == "deep_country_xs_mom_12_1"
    assert _realised(row) > 300  # the scored window really is a Mon-Sat union calendar
    assert _annualisation_gap(row) < TOL


def test_deep_breadth_xs_momentum_annualises_at_its_own_bar_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # >= 20 declared names (the script's own host check): 9 country declared + 11 block members
    commodity = [f"BCOM{c}" for c in ("CO", "GC", "HG", "NG", "SB", "WH")]
    sector = [f"SP500-{n}" for n in (10, 15, 20, 25, 30)]
    _raw_root(tmp_path, weekday=["GSPC", *commodity, *sector], saturday=["TWII", "KS11"])
    row = _run_main(_BREADTH, "deep_breadth_probe", tmp_path, monkeypatch, MIN_YEARS=5.0)
    assert row["exp_id"] == "deep_breadth_xs_mom_3block"
    assert _realised(row) > 300
    assert _annualisation_gap(row) < TOL


def test_the_detector_fires_on_a_known_mismatch_positive_control() -> None:
    """A row annualised at 252 over a Mon-Sat window must fire; one annualised at the window's
    own rate must stay quiet; and the fixture calendars are what they claim to be."""

    def row(index: pd.DatetimeIndex, ppy: float) -> pd.Series:
        return pd.Series(
            {
                "periods_per_year": ppy,
                "oos_start": index[0],
                "oos_end": index[-1],
                "oos_n_bars": len(index),
            }
        )

    rate = (len(MON_SAT) - 1) / ((MON_SAT[-1] - MON_SAT[0]).days / 365.25)
    assert rate == pytest.approx(313, rel=0.01)
    assert _annualisation_gap(row(MON_SAT, 252)) > 0.15  # 252 / 313 = 0.80
    assert _annualisation_gap(row(MON_SAT, round(rate))) < TOL
    # each script's own legacy convention is exactly the defect the claims guard against, and its
    # default convention is the cure
    for path, name in ((_COUNTRY, "country_ctl"), (_BREADTH, "breadth_ctl")):
        mod = _load(path, name)
        assert _annualisation_gap(row(MON_SAT, mod.annualisation(MON_SAT, "252"))) > 0.15
        assert _annualisation_gap(row(MON_SAT, mod.annualisation(MON_SAT))) < TOL
    # the canonical rows on record carry exactly the gap the claims guard against
    assert _annualisation_gap(
        pd.Series(
            {
                "periods_per_year": 252,
                "oos_start": "1978-07-20",
                "oos_end": "2026-07-06",
                "oos_n_bars": 13412,
            }
        )
    ) == pytest.approx(1 - 252 / 279.6, abs=0.002)
