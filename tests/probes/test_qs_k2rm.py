"""qs-k2rm — the whole-book engine cannot hold two markets in one book.

``BookNautilusEngine.run`` / ``book_e2e_check`` take ONE ``market`` string and read the board
lot, the per-side fee, the structural rules (no-short / T+1 / price limit) and the instrument
symbol from it for EVERY column. A mixed CN book — long CFFEX IC contracts (cn.futures: lot =
one contract = 200 index units, 0.5 bps) plus a CSI500 ETF residual (cn.stock: 100-share lot,
2.5 bps, no-short, T+1) — is therefore unexpressible: whichever market you pass, the other leg
is sized and charged with the wrong rules (qs-2ytu.11, podW_ic_sizing).

The claim (xfail strict): a per-column ``market`` mapping runs the mixed book with each leg on
its own lot and fee. Positive control: the single-market run really does charge the ETF the
futures fee — the detector (fee drag from two otherwise-identical runs) sees the mis-spec.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

IC = "IC2203.CCFX"
ETF = "510500.XSHG"
N = 30


def _bars(lo: float, hi: float) -> pd.DataFrame:
    idx = pd.date_range("2022-01-03", periods=N, freq="B", tz="UTC")
    px = np.linspace(lo, hi, N)
    eps = (hi - lo) / N * 0.1 + 1e-4
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 1e7}
    )


def _book() -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    # CNY 3.5M at IC 5000 pt: 3 contracts (= 3.0M notional, 86%) + the ETF at ~14% of NAV
    bars = {IC: _bars(5000.0, 5100.0), ETF: _bars(7.00, 7.14)}
    idx = pd.DatetimeIndex(bars[IC]["ts"]).tz_localize(None)
    w = pd.DataFrame({IC: [1.0] * N, ETF: [0.14] * N}, index=idx)
    return w, bars


def _fee_drag(market: object) -> tuple[float, pd.DataFrame]:
    """Commission paid on the deployment bar: every fill lands at that bar's close, so the
    marked NAV on bar 0 is exactly ``starting - commission`` (no price move, no sizing noise)."""
    from quant.backtest.book_engine import BookNautilusEngine

    w, bars = _book()
    start = 3_500_000.0
    res = BookNautilusEngine(starting_balance=start).run(w, bars, market=market)  # type: ignore[arg-type]
    assert (pd.DatetimeIndex(res.fills["ts"]) == res.equity.index[0]).all()
    return start - float(res.equity.iloc[0]), res.fills


@pytest.mark.xfail(strict=True, reason="qs-k2rm: book engine takes one market for every column")
def test_mixed_futures_and_etf_book_uses_each_legs_own_lot_and_fee() -> None:
    drag, fills = _fee_drag({IC: "cn.futures", ETF: "cn.stock"})
    by = fills.groupby("code")["qty"].sum()
    notional = (fills["qty"] * fills["px"]).abs().groupby(fills["code"]).sum()
    assert by[IC] % 200 == 0 and by[IC] > 0  # whole contracts
    assert by[ETF] % 100 == 0 and by[ETF] > 0  # A-share board lot
    expected = notional[IC] * 0.5 / 1e4 + notional[ETF] * 2.5 / 1e4
    assert drag == pytest.approx(expected, rel=0.02)


def test_single_market_book_charges_the_etf_the_futures_fee_positive_control() -> None:
    drag, fills = _fee_drag("cn.futures")
    notional = float((fills["qty"] * fills["px"]).abs().sum())
    etf_notional = float((fills.loc[fills["code"] == ETF, "qty"] * fills["px"]).abs().sum())
    assert etf_notional > 0  # the ETF leg did trade ...
    # ... but at the CFFEX 0.5 bps, not the A-share 2.5 bps: the detector sees the mis-spec
    assert drag == pytest.approx(notional * 0.5 / 1e4, rel=0.02)
    assert drag < (notional - etf_notional) * 0.5 / 1e4 + etf_notional * 2.5 / 1e4 - 1.0
