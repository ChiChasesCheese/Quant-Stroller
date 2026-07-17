"""Idiosyncratic-alpha study engine: universe-agnostic residual momentum/reversal books.

The engine (``quant.experiment.idiosyncratic``) is what both the us.stock and the A-share
research drivers call — the study body extracted so a wide cross-section is one loader swap
away. These tests pin the two properties a driver relies on: the L/S books are dollar-neutral
(US, single-stock shorts allowed) and the long-only books never short (A-share, where the
trade_mode gate FAILs a single-stock-short L/S), plus the gated study returns a tabulated
verdict per signal. No network, no real data — a synthetic price panel exercises the shapes.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.experiment.idiosyncratic import idiosyncratic_books, idiosyncratic_study


def _panel(
    n_days: int = 380, n_names: int = 40, seed: int = 7
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Deterministic synthetic (close, volume) panel: independent geometric random walks."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2015-01-02", periods=n_days, freq="B", tz="UTC")
    names = [f"N{i:02d}" for i in range(n_names)]
    rets = rng.normal(0.0004, 0.015, size=(n_days, n_names))
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=names)
    volume = pd.DataFrame(rng.uniform(1e6, 5e6, size=(n_days, n_names)), index=idx, columns=names)
    return close, volume


def _resid(close: pd.DataFrame, seed: int = 11) -> pd.DataFrame:
    """A stand-in residual-return panel with the same grid (values need not be true residuals)."""
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        rng.normal(0.0, 0.01, size=close.shape), index=close.index, columns=close.columns
    )


def test_idiosyncratic_books_has_four_signals() -> None:
    close, _ = _panel()
    books = idiosyncratic_books(close, _resid(close), long_only=False)
    assert set(books) == {
        "raw momentum 12-1",
        "residual momentum 12-1",
        "raw reversal 1M",
        "residual reversal 1M",
    }


def test_idiosyncratic_books_long_only_never_shorts() -> None:
    close, _ = _panel()
    books = idiosyncratic_books(close, _resid(close), long_only=True)
    for name, book in books.items():
        assert (book.to_numpy() >= -1e-12).all(), f"{name} has a short weight in long-only mode"
        assert book.to_numpy().sum() > 0, f"{name} never holds anything"


def test_idiosyncratic_books_ls_are_dollar_neutral() -> None:
    close, _ = _panel()
    books = idiosyncratic_books(close, _resid(close), long_only=False)
    for name, book in books.items():
        row_sums = book.sum(axis=1)
        active = row_sums.index[book.abs().sum(axis=1) > 0]
        assert np.allclose(row_sums.loc[active], 0.0, atol=1e-9), f"{name} not dollar-neutral"


def test_idiosyncratic_study_returns_gated_table() -> None:
    close, volume = _panel()
    with tempfile.TemporaryDirectory() as d:
        table = idiosyncratic_study(
            close,
            volume,
            market="us.stock",
            fee_bps=3.0,
            long_only=False,
            n_trials=4,
            ledger_root=Path(d),
        )
    assert list(table.columns) == ["signal", "sharpe", "verdict", "dsr_prob", "factor_risk_share"]
    assert len(table) == 4
    # every row carries a numeric Sharpe and a verdict string from the gate
    assert table["sharpe"].map(lambda x: isinstance(x, float)).all()
    assert table["verdict"].map(lambda v: isinstance(v, str) and v).all()
    # ex-ante factor-risk share is a bounded fraction (or NaN for a never-live book)
    shares = table["factor_risk_share"].dropna()
    assert ((shares >= -1e-9) & (shares <= 1.0 + 1e-9)).all()


# ---- market-hedged L/S (recover the short leg long-only gives up) -------------


def test_market_index_close_tracks_equal_weight_universe_return() -> None:
    from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, market_index_close

    close, _ = _panel()
    returns = close.pct_change(fill_method=None)
    idx = market_index_close(returns)
    assert idx.name == MARKET_HEDGE_COL
    # synthetic index price = cumulative equal-weight universe return
    expected = float((1.0 + returns.mean(axis=1).fillna(0.0)).prod())
    assert float(idx.iloc[-1]) == pytest.approx(expected, rel=1e-9)


def test_hedge_book_is_dollar_neutral_and_shorts_only_the_index() -> None:
    from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book, idiosyncratic_books

    close, _ = _panel()
    long_book = idiosyncratic_books(close, _resid(close), long_only=True)["residual reversal 1M"]
    hb = hedge_book(long_book)
    assert MARKET_HEDGE_COL in hb.columns
    # dollar-neutral on every active date: long stock leg + short index net to ~0
    active = hb.index[hb.abs().sum(axis=1) > 0]
    assert np.allclose(hb.loc[active].sum(axis=1), 0.0, atol=1e-9)
    # the ONLY short is the index hedge — every stock column stays long-only (A-share tradeable)
    stock_cols = [c for c in hb.columns if c != MARKET_HEDGE_COL]
    assert (hb[stock_cols].to_numpy() >= -1e-12).all()
    assert (hb[MARKET_HEDGE_COL].loc[active] < 0).all()


def test_hedged_book_clears_cn_no_short_gate_only_via_hedge_exemption() -> None:
    from quant.core.market_structure import MarketStructure
    from quant.experiment.gates import Severity, trade_mode_gate
    from quant.experiment.idiosyncratic import MARKET_HEDGE_COL, hedge_book, idiosyncratic_books

    close, _ = _panel()
    long_book = idiosyncratic_books(close, _resid(close), long_only=True)["residual reversal 1M"]
    hb = hedge_book(long_book)
    cn = MarketStructure.from_market("cn.stock")
    # with the index leg declared a hedge, the A-share no-short gate is satisfied...
    ok = trade_mode_gate(hb, cn, hedge_cols=[MARKET_HEDGE_COL])
    assert ok.severity == Severity.OK
    # ...but WITHOUT the exemption the same short index leg trips the gate (proof the hedge_col
    # is doing the work, not that the book was accidentally long-only).
    tripped = trade_mode_gate(hb, cn)
    assert tripped.severity == Severity.FAIL


def test_market_hedge_survives_cn_no_short_construct() -> None:
    # regression: the cn.stock no-short construct clips ALL negative weights, so a PRE-hedged
    # book has its index-short leg zeroed and collapses back to long-only (identical Sharpes).
    # The hedge must be applied AFTER the construct's constraints so it survives. A strong common
    # market factor makes the hedge materially change the book, so identical == the bug is back.
    from quant.core.market_structure import MarketStructure

    rng = np.random.default_rng(3)
    idx = pd.date_range("2015-01-02", periods=380, freq="B", tz="UTC")
    names = [f"N{i:02d}" for i in range(40)]
    mkt = rng.normal(0.0010, 0.020, size=380)  # a strong common market return...
    idio = rng.normal(0.0, 0.008, size=(380, 40))  # ...plus small idiosyncratic noise
    close = pd.DataFrame(
        100.0 * np.exp(np.cumsum(mkt[:, None] + idio, axis=0)), index=idx, columns=names
    )
    volume = pd.DataFrame(rng.uniform(1e6, 5e6, size=(380, 40)), index=idx, columns=names)
    cn = MarketStructure.from_market("cn.stock").as_construct()

    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        long_only = idiosyncratic_study(
            close,
            volume,
            market="cn.stock",
            fee_bps=15.0,
            ledger_root=Path(d1),
            long_only=True,
            construct=cn,
        )
        hedged = idiosyncratic_study(
            close,
            volume,
            market="cn.stock",
            fee_bps=15.0,
            ledger_root=Path(d2),
            market_hedge=True,
            construct=cn,
        )
    # the market-neutral hedge leg survives the no-short construct -> the books differ
    assert not np.allclose(long_only["sharpe"].to_numpy(), hedged["sharpe"].to_numpy(), atol=1e-6)


def test_idiosyncratic_study_market_hedge_runs_end_to_end() -> None:
    close, volume = _panel()
    with tempfile.TemporaryDirectory() as d:
        table = idiosyncratic_study(
            close,
            volume,
            market="us.stock",
            fee_bps=3.0,
            ledger_root=Path(d),
            market_hedge=True,
            n_trials=4,
        )
    assert len(table) == 4
    assert table["sharpe"].map(lambda x: isinstance(x, float)).all()
    # factor-risk share still measured on the stock (long) leg, so it stays a bounded fraction
    shares = table["factor_risk_share"].dropna()
    assert ((shares >= -1e-9) & (shares <= 1.0 + 1e-9)).all()
