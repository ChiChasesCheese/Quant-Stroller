"""qs-2ytu.13 — NEGATIVE result: ``tradable_tsmom_true_monthly_e2e`` is NOT mis-annualised.

podY (qs-5sph) listed ``research/tradable_tsmom_true_monthly_e2e.py`` among the scripts that build
on :func:`quant.data.panel.cross_market_close_panel` and might annualise at 252 on a union
calendar. It does not. The script reads twelve ETFs from ONE exchange (``exchange="US"``), so
the union of their sessions is the NYSE session calendar itself, and 252 is that calendar's own
rate. The canonical rows on record agree (``research/ledger_snapshot.parquet``): 4,207 OOS bars,
2009-10-09 -> 2026-07-02 = **251.4 bars/yr**, recorded ``periods_per_year`` 252. That is a 0.2% gap,
or 0.1% on Sharpe. No bug was filed, and ``tradable_tsmom_daily_drift`` /
``tradable_tsmom_true_monthly`` are not re-run.

This file keeps that finding executable rather than narrative (ADR-0012). The script's ``main()``
runs on a panel laid out on the real XNYS session calendar into a tmp ledger, and both rows must
sit within 1% of their scored window's own bar rate. The positive control shows the same detector
fires when the identical script is fed a calendar that is not 252 bars a year (Mon-Fri with no
holidays, ~261). If someone later points this script at a multi-exchange basket, this guard goes
red. No fornax data, no network.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import exchange_calendars as xcals
import numpy as np
import pandas as pd
import pytest

from quant.experiment.ledger import LedgerRoot, load_ledger

_E2E = Path(__file__).resolve().parents[2] / "research" / "tradable_tsmom_true_monthly_e2e.py"
TOL = 0.01


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("tradable_tsmom_probe", _E2E)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(root: Path, code: str, index: pd.DatetimeIndex, seed: int) -> None:
    d = root / "raw" / "eodhd" / "eod" / "US"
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
            "volume": 1e6,
        }
    ).to_parquet(d / f"{code}.parquet")


def _xnys() -> pd.DatetimeIndex:
    cal = xcals.get_calendar("XNYS", start="2000-01-03", end="2020-12-31")
    sessions = cal.sessions_in_range("2006-01-03", "2019-12-31")
    return pd.DatetimeIndex(sessions).tz_localize("UTC")


def _weekdays() -> pd.DatetimeIndex:
    days = pd.date_range("2006-01-02", "2019-12-31", freq="D", tz="UTC")
    return days[days.dayofweek < 5]  # no holidays: ~261 bars a year


def _gap(row: pd.Series) -> float:
    span = pd.Timestamp(row["oos_end"]) - pd.Timestamp(row["oos_start"])
    realised = (int(row["oos_n_bars"]) - 1) / (span.days / 365.25)
    return abs(float(row["periods_per_year"]) / realised - 1.0)


def _rows(index: pd.DatetimeIndex, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> pd.DataFrame:
    mod = _load()
    for i, code in enumerate(mod.ETFS):
        _write(tmp, code, index, seed=i)
    monkeypatch.setenv("QUANT_RAW_ROOT", str(tmp))
    monkeypatch.setenv("QUANT_LEDGER", str(tmp / "ledger"))
    monkeypatch.setattr(sys, "argv", [str(_E2E)])
    monkeypatch.setattr(mod, "LEDGER", LedgerRoot.canonical())
    monkeypatch.setattr(mod, "OUT_JSON", tmp / "out.json")
    mod.main()
    rows = load_ledger(LedgerRoot.canonical())
    assert sorted(rows["exp_id"]) == ["tradable_tsmom_daily_drift", "tradable_tsmom_true_monthly"]
    return rows


def test_tradable_tsmom_annualises_a_single_exchange_panel_at_its_own_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = _rows(_xnys(), tmp_path, monkeypatch)
    for _, row in rows.iterrows():
        assert _gap(row) < TOL, (row["exp_id"], _gap(row))


def test_the_detector_fires_off_the_exchange_calendar_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same script, same detector, a holiday-free Mon-Fri calendar (~261 bars/yr): 252 is now
    3.5% off and the detector must say so."""
    rows = _rows(_weekdays(), tmp_path, monkeypatch)
    for _, row in rows.iterrows():
        assert _gap(row) > 0.03, (row["exp_id"], _gap(row))
