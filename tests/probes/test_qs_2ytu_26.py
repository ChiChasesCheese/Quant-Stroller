"""qs-2ytu.26 — the whole-book e2e seam does not check bar currency against the account.

``BookNautilusEngine`` keeps ONE cash ledger (``book_engine._replay``: ``cash[0] -= qty * px``)
and ``book_e2e_check`` builds ONE vector book. Neither reads a currency anywhere. The
instruments are labels only: every ``us.stock`` / ``cn.stock`` equity is built as USD
(``nautilus_engine._equity_from_spec``). So a book that mixes a USD-quoted leg with a
CNY-quoted leg (a per-column market mapping, qs-k2rm) runs to completion and adds CNY prices to
USD cash as if they were dollars. The CNY leg's FX P&L is silently missing from the verdict,
and its weight is sized off the wrong NAV. qs-2ytu.25 (podAM) found that the confirmed DM4
numbers include FX only because every pod dump translated its bars to USD before calling the
gate. Nothing in ``src/`` enforces that.

**Claim** (xfail strict until the guard lands): a book whose legs are quoted in a currency other
than the account's is REFUSED by both ``BookNautilusEngine.run`` and ``book_e2e_check``, with a
message that names the currency problem. No translated / fx-translated marker is passed here.

**Positive control**: the detector (``_refusal``: run it and return the ValueError text, or
``None`` if it ran) does surface a refusal the engine already makes today (a market mapping
that leaves out a column). It also stays silent on a currency-coherent book (one CNY market, the
podR/podX/podW shape), so a green claim means "refused for currency", not "everything raises".
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

import numpy as np
import pandas as pd
import pytest

from quant.backtest.book_engine import BookMarket, BookNautilusEngine
from quant.experiment.book_e2e import book_e2e_check

US, CN = "SPY", "510500.XSHG"
N = 30
CAPITAL = 1_000_000.0
MIXED: dict[str, str] = {US: "us.stock", CN: "cn.stock"}  # a USD leg + a CNY leg, one book


def _bars(lo: float, hi: float) -> pd.DataFrame:
    idx = pd.date_range("2024-01-02", periods=N, freq="B", tz="UTC")
    px = np.linspace(lo, hi, N)
    eps = (hi - lo) / N * 0.1 + 1e-4
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 1e9}
    )


def _book() -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    bars = {US: _bars(470.0, 480.0), CN: _bars(5.50, 5.60)}  # SPY in USD, the ETF in CNY
    idx = pd.DatetimeIndex(bars[US]["ts"]).tz_localize(None)
    w = pd.DataFrame({US: [0.5] * N, CN: [0.4] * N}, index=idx)
    return w, bars


def _engine() -> BookNautilusEngine:
    return BookNautilusEngine(starting_balance=CAPITAL, commission_bps=0.0, min_fee=0.0)


def _engine_run(w: pd.DataFrame, bars: dict[str, pd.DataFrame], market: BookMarket) -> object:
    return _engine().run(w, bars, market=market, periods_per_year=252)


def _gate_run(w: pd.DataFrame, bars: dict[str, pd.DataFrame], market: BookMarket) -> object:
    return book_e2e_check(
        w, bars, market=market, fee_bps=0.0, periods_per_year=252, engine=_engine()
    )


def _refusal(run: Callable[[], object]) -> str | None:
    """The refusal message if ``run`` is refused with a ValueError, else ``None`` (it ran)."""
    try:
        run()
    except ValueError as exc:
        return str(exc)
    return None


@pytest.mark.xfail(
    strict=True,
    reason="qs-2ytu.26: a CNY-quoted leg in a USD book runs silently -- its FX P&L is dropped",
)
def test_local_currency_bars_are_rejected() -> None:
    w, bars = _book()
    for run in (_engine_run, _gate_run):
        msg = _refusal(partial(run, w, bars, MIXED))
        assert msg is not None, f"{run.__name__}: a USD+CNY book ran without a currency check"
        assert "currenc" in msg.lower(), msg


def test_detector_sees_an_engine_refusal_and_passes_a_coherent_book_positive_control() -> None:
    w, bars = _book()
    for run in (_engine_run, _gate_run):
        # a refusal the engine already makes is surfaced, not swallowed ...
        missing = _refusal(partial(run, w, bars, {US: "us.stock"}))
        assert missing is not None and "no market" in missing
        # ... and a book quoted in one currency (all CNY) is not refused
        assert _refusal(partial(run, w[[CN]], {CN: bars[CN]}, "cn.stock")) is None
