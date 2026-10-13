"""Whole-book e2e gate — the 彻底解 of the portfolio-level e2e backlog ticket.

This gate runs the ENTIRE weight panel through one NautilusTrader backtest
(`BookNautilusEngine`) and reports a single deployment-relevant number: the
annualized CAGR gap between the vectorized book and the whole-book event run, on an
identical fee basis. It is the sole portfolio-level execution gate — the earlier
sampled per-leg proxy (`sampled_e2e`) was retired and deleted 2026-07-10 because its
fixed-notional single-leg replay reported holding-convention differences as
execution gaps (see docs/changelog.md).

Both paths read the same config: fees from ``instrument_spec(market)``, structural
constraints from ``MarketStructure.from_market(market)``, annualization from the
market calendar — so the gap measures *execution*, never a config disagreement.

**Risk-gate scope (qs-snpp).** ``book_e2e_check(..., risk=...)`` opts a spec-level
:class:`~quant.execution.risk.RiskManager` INTO this gate (``None`` by default — no
prior caller's behavior changes); the IB TradingNode shell's venue-specific fat-finger
notional cap stays deliberately OUT of it. Full adjudication and rationale live on
:class:`~quant.backtest.book_engine.BookNautilusEngine`'s class docstring — read that
first before assuming either mechanism belongs here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np
import pandas as pd

from quant.backtest.book_engine import (
    BookBacktestResult,
    BookMarket,
    BookNautilusEngine,
    RiskGate,
    book_periods_per_year,
    enforce_by_market,
    markets_by_code,
    naive_panel,
)
from quant.backtest.metrics import compute_metrics
from quant.core.instruments import instrument_spec


class _BookEngine(Protocol):
    def run(
        self,
        weights: pd.DataFrame,
        bars_by_code: dict[str, pd.DataFrame],
        *,
        market: BookMarket = ...,
        periods_per_year: int | None = ...,
        rebalance_on: pd.DatetimeIndex | None = ...,
    ) -> BookBacktestResult: ...


def vector_book_cagr(
    weights: pd.DataFrame,
    close: pd.DataFrame,
    *,
    fee_bps: float | pd.Series,
    periods_per_year: int,
) -> float:
    """The vectorized book's CAGR under the research convention: positions held at bar t
    were decided at t-1; per-side fees on the traded weight (turnover). ``fee_bps`` is one
    rate, or a per-column Series for a mixed-market book (qs-k2rm)."""
    ret = close.pct_change(fill_method=None).fillna(0.0)
    w = weights.reindex(index=close.index).fillna(0.0)
    traded = (w - w.shift(1, fill_value=0.0)).abs()
    if isinstance(fee_bps, pd.Series):
        cost = traded.mul(fee_bps.reindex(w.columns).astype(float), axis=1).sum(axis=1) / 1e4
    else:
        cost = traded.sum(axis=1) * fee_bps / 1e4
    net = (w.shift(1, fill_value=0.0) * ret).sum(axis=1) - cost
    equity = (1.0 + net).cumprod()
    return float(compute_metrics(equity, periods_per_year=periods_per_year).cagr)


@dataclass
class BookE2E:
    """Whole-book gate verdict plus the full execution audit trail."""

    vector_cagr: float
    e2e_cagr: float
    gap_bps: float  # (e2e - vector) in bps/yr; negative = execution costs more than modeled
    verdict: str  # "ok" | "warn"
    book: BookBacktestResult


def book_e2e_check(
    weights: pd.DataFrame,
    bars_by_code: dict[str, pd.DataFrame],
    *,
    market: BookMarket = "us.stock",
    fee_bps: float | None = None,
    warn_gap_bps: float = 200.0,
    starting_balance: float = 500_000.0,
    periods_per_year: int | None = None,
    rebalance_on: pd.DatetimeIndex | None = None,
    engine: _BookEngine | None = None,
    risk: RiskGate | None = None,
) -> BookE2E:
    """Run the book whole through the event engine and compare against the vectorized book.

    ``fee_bps=None`` resolves the market yaml's per-side fee for BOTH paths (one cost
    basis); ``engine=None`` builds a :class:`BookNautilusEngine` at ``starting_balance``
    (default the propshop $0.5M, so board-lot granularity is measured at deployment
    scale). The vectorized side applies the same ``MarketStructure`` constraints the
    engine applies, so the gap isolates execution fidelity.

    ``risk`` (qs-snpp) is the repo's own :class:`~quant.execution.risk.RiskManager` --
    opt-in, ``None`` by default (no gate, unchanged pre-qs-snpp behavior). Pass one built
    off the SAME ``BookSpec`` values ``quant.papertrack.track.run_track`` uses
    (``RiskManager(max_position_pct=spec.max_position_pct, max_gross_exposure=
    spec.max_gross_exposure)``) to make this gate's e2e path track what the live path
    would actually let trade -- see ``BookNautilusEngine``'s class docstring for the full
    adjudication (venue-level Nautilus notional caps stay explicitly OUT of this gate;
    spec-level position/gross caps do not). Ignored when ``engine`` is supplied directly
    -- the caller owns that engine's construction.

    ``market`` may be a per-column mapping (qs-k2rm) for a mixed-market book, e.g. CFFEX IC
    contracts on ``cn.futures`` plus a CSI500 ETF on ``cn.stock``: each column then gets its
    own yaml fee, lot and structure on BOTH paths. ``fee_bps`` given explicitly still
    overrides every column."""
    markets = markets_by_code(market, weights.columns)
    fees = pd.Series(
        {c: instrument_spec(m).fee_bps if fee_bps is None else fee_bps for c, m in markets.items()},
        dtype=float,
    )
    if periods_per_year is None:
        periods_per_year = book_periods_per_year(markets.values())
    if engine is None:
        # None -> the engine resolves each column's yaml fee itself (the same `fees` above)
        engine = BookNautilusEngine(
            starting_balance=starting_balance, commission_bps=fee_bps, risk=risk
        )

    priced = {str(c): b for c, b in bars_by_code.items() if str(c) in map(str, weights.columns)}
    close = naive_panel(priced, "close") if priced else pd.DataFrame()
    w = weights.copy()
    widx = pd.DatetimeIndex(pd.to_datetime(w.index))
    w.index = widx.tz_localize(None) if widx.tz is not None else widx
    w = w[[c for c in w.columns if str(c) in priced]].reindex(index=close.index).fillna(0.0)
    w = enforce_by_market(w, close, markets)

    vector_cagr = vector_book_cagr(
        w,
        close,
        fee_bps=fees if fees.nunique() > 1 else float(fees.iloc[0]) if len(fees) else 0.0,
        periods_per_year=periods_per_year,
    )
    book = engine.run(
        weights,
        bars_by_code,
        market=market,
        periods_per_year=periods_per_year,
        rebalance_on=rebalance_on,
    )
    e2e_cagr = float(book.metrics.cagr)
    gap_bps = (e2e_cagr - vector_cagr) * 1e4
    verdict = "ok" if np.isfinite(gap_bps) and abs(gap_bps) <= warn_gap_bps else "warn"
    return BookE2E(
        vector_cagr=vector_cagr,
        e2e_cagr=e2e_cagr,
        gap_bps=float(gap_bps),
        verdict=verdict,
        book=book,
    )
