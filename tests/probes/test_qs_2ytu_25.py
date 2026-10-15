"""Does the confirmed DM4 book's e2e measurement include FX P&L on its non-USD legs? (qs-2ytu.25)

The DM4 month-end book (podAC #748 / podAD #751 / podAK #758 / podAL #763) holds GBP (LSE/ISF,
IGLS), CAD (TO/XIU, XBB) and EUR (XETRA/DBXD, EXHC) listings in one USD account. podAK's
adopted variant A leaves a net CAD residual ``w_CA_EQ + s^CA * w_CA_BOND`` (about 15% NAV while
the CA sleeve is open). podAL computed that residual's FX P&L with a separate function, outside the
engine run. The question was whether ``book_e2e_check`` / ``BookNautilusEngine`` price these legs
translated into USD or in local units. If local, the confirmed E1/E2/E3 numbers leave out FX P&L.

What the code does: the engine is currency-naive. Every ``us.stock`` instrument is USD
(``quant.backtest.nautilus_engine._equity_from_spec``, ``currency=USD``), and the engine marks each
leg at the bar prices it is handed. FX enters only through podAD's ``instruments.to_usd_bars``,
which divides local OHLC by ``FOREX/USD<ccy>`` (local per USD) on the listing's date. Every dump of
the lineage writes those USD bars (podAD ``eval.py:151``, podAK ``:136``, podAL ``:157``).

**Claim** (green on main, so a permanent regression guard, not an ``xfail``): a CA sleeve long ¼ NAV
and short ``s`` x ¼ NAV, with flat local prices and a 6.25% CAD fall, routed through
``to_usd_bars`` and ``book_e2e_check``, books ``net x r_CAD`` on the e2e NAV, and the vector side
agrees with it. FX is IN the confirmed numbers.

**Positive control**: the same comparator, handed the LOCAL (untranslated) bars, must report that
FX is out (≈ 0 booked). This shows a green claim means "FX is booked", not "the comparator
cannot see FX". It also pins the footgun: nothing in ``src/`` translates. A pod that skips
``to_usd_bars`` drops FX silently.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pandas as pd

from quant.backtest.book_engine import BookNautilusEngine
from quant.experiment.book_e2e import book_e2e_check

_REPO = Path(__file__).resolve().parents[2]
_INSTRUMENTS = _REPO / "research" / "pods" / "podAD_pension_exec" / "instruments.py"

N_BARS, STEP_AT = 40, 20
W_EQ, SCALE = 0.25, 0.4  # podAK's A: CA_EQ at 1/4 NAV, CA_BOND short at s * 1/4 NAV
NET_CAD = W_EQ - SCALE * W_EQ  # 0.15 of NAV, the residual podAL measured outside the engine
FX_BEFORE, FX_AFTER = 1.25, 1.25 / (1.0 - 0.0625)  # CAD per USD: CAD falls 6.25% vs USD
CAPITAL = 1_000_000.0


def _instruments() -> ModuleType:
    spec = importlib.util.spec_from_file_location("podad_instruments_probe", _INSTRUMENTS)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _sleeve() -> tuple[dict[str, pd.DataFrame], pd.DataFrame, pd.Series]:
    """Two TO listings with flat local prices (CAD), a USDCAD step, podAK's A weights."""
    idx = pd.date_range("2024-01-02", periods=N_BARS, freq="B", tz="UTC")
    local = {}
    for code, px in (("CAEQ", 100.0), ("CABOND", 50.0)):
        local[code] = pd.DataFrame(
            {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1e9}
        )
    fx = pd.Series(
        np.where(np.arange(N_BARS) < STEP_AT, FX_BEFORE, FX_AFTER),
        index=idx.tz_localize(None),
    )
    w = pd.DataFrame({"CAEQ": W_EQ, "CABOND": -SCALE * W_EQ}, index=idx.tz_localize(None))
    return local, w, fx


def _booked(bars: dict[str, pd.DataFrame], w: pd.DataFrame) -> tuple[float, float]:
    """(share of the residual's FX P&L the e2e NAV books, |e2e - vector| gap in bps/yr)."""
    res = book_e2e_check(
        w,
        bars,
        market="us.stock",
        fee_bps=0.0,
        starting_balance=CAPITAL,
        periods_per_year=252,
        engine=BookNautilusEngine(starting_balance=CAPITAL, commission_bps=0.0, min_fee=0.0),
    )
    eq = res.book.equity
    expected = NET_CAD * (FX_BEFORE / FX_AFTER - 1.0)  # -0.9375% of NAV
    return float((eq.iloc[-1] / eq.iloc[0] - 1.0) / expected), abs(res.gap_bps)


def _fx_is_in(share: float, gap_bps: float) -> bool:
    return 0.98 <= share <= 1.02 and gap_bps < 1.0


def test_the_engine_books_the_cad_residual_fx_pnl_on_translated_bars() -> None:
    inst = _instruments()
    local, w, fx = _sleeve()
    usd = {c: inst.to_usd_bars(b, "TO", fx={"USDCAD": fx})[0] for c, b in local.items()}
    share, gap = _booked(usd, w)
    assert _fx_is_in(share, gap), f"booked {share:.3f} of net x r_CAD, |gap| {gap:.2f} bps/yr"


def test_the_detector_reports_fx_out_on_local_bars_positive_control() -> None:
    local, w, _ = _sleeve()
    share, gap = _booked(local, w)
    assert abs(share) < 0.02, f"local bars should book ~0 FX, booked {share:.3f}"
    assert not _fx_is_in(share, gap)
