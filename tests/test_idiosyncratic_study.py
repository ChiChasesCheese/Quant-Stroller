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
