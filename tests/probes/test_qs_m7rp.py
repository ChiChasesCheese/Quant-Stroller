"""The execution gate's whole-book engine lets through only 100 orders per bar; the rest are
silently rejected by Nautilus (qs-m7rp, found by podAA).

`quant.backtest.book_engine.BookNautilusEngine` uses Nautilus' default ``RiskEngine`` config
(``BacktestEngineConfig`` is not passed a ``risk_engine``), whose ``max_order_submit_rate``
defaults to ``100/00:00:01``. **All** of a book's orders on a rebalance day are submitted at the
timestamp of the same bar, so from the 101st on every one is rejected with
``Exceeded MAX_ORDER_SUBMIT_RATE``, leaving only a ``reason="denied"`` row in ``skipped``.

Measured (fornax, podAA / qs-2ytu.10): cheap500 (500 names, CNY 3.6M) over the 2022-04..2026-07
OOS window had B0 reject 28,389 orders and fill 38,529 -- the engine was measuring a book that
"cannot express its own target". Every ``book_e2e`` conclusion for books wider than 100 names
(podI2 #729, podS #732, podAA #745) is affected.

**Claim**: a 300-name equal-weight cn.stock book with flat prices, opened on the same bar, fills
all 300 names with none rejected.

**Fixed (qs-m7rp, #745)**: the engine raises ``RiskEngineConfig.max_order_submit_rate`` to
``BOOK_ORDER_SUBMIT_RATE`` (only the rate limit is lifted; the ``bypass`` pre-trade checks stay
on). After the probe XPASSed, the ``xfail`` was removed and it became a permanent regression
guard.

**Positive control**: the same measurement at 50 names (below the 100 rate limit) reads all 50
filled -- proving that "counting the filled names" itself reads accurately, so the red light is
not a measurement that cannot read anything.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.book_engine import BookNautilusEngine


def _deploy(n_names: int) -> tuple[int, int]:
    """(number of names filled, number of orders denied): n_names stocks opened equal-weight on
    the same bar."""
    idx = pd.date_range("2024-01-02", periods=5, freq="B", tz="UTC")
    px = np.full(len(idx), 10.0)
    bars = {
        f"{600000 + k}.XSHG": pd.DataFrame(
            {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1e8}
        )
        for k in range(n_names)
    }
    w = pd.DataFrame(1.0 / n_names, index=idx.tz_localize(None), columns=list(bars))
    res = BookNautilusEngine(
        starting_balance=n_names * 10_000.0, commission_bps=0.0, min_fee=0.0
    ).run(w, bars, market="cn.stock")
    denied = int((res.skipped["reason"] == "denied").sum()) if len(res.skipped) else 0
    return int(res.fills["code"].nunique()), denied


def test_book_engine_trades_every_name_of_a_wide_book_on_one_bar() -> None:
    filled, denied = _deploy(300)
    assert denied == 0
    assert filled == 300


def test_deployment_count_reads_a_narrow_book_positive_control() -> None:
    filled, denied = _deploy(50)
    assert denied == 0
    assert filled == 50
