"""Whole-book e2e gate — the full fix for the portfolio-level e2e backlog ticket.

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
    BookCurrency,
    BookMarket,
    BookNautilusEngine,
    RiskGate,
    book_account_currency,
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
        currency: BookCurrency | None = ...,
        fx_translated: bool = ...,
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


def _naive_index(idx: pd.Index) -> pd.DatetimeIndex:
    di = pd.DatetimeIndex(pd.to_datetime(idx))
    return di.tz_localize(None) if di.tz is not None else di


def trim_bars_to_span(
    bars_by_code: dict[str, pd.DataFrame], lo: pd.Timestamp, hi: pd.Timestamp
) -> dict[str, pd.DataFrame]:
    """Each code's bars restricted to ``[lo, hi]`` (tz-naive bounds, compared on the bars'
    tz-naive clock -- the weight panels' convention). Bars carry their time either in a
    ``ts`` column or as the index; both are handled. A code with no bar left is dropped (the
    engine then audits any weight on it as ``unpriced``)."""
    out: dict[str, pd.DataFrame] = {}
    for code, b in bars_by_code.items():
        t = _naive_index(pd.Index(b["ts"]) if "ts" in b.columns else b.index)
        keep = np.asarray((t >= lo) & (t <= hi))
        if keep.any():
            kept = b.loc[keep]
            out[code] = kept.reset_index(drop=True) if "ts" in b.columns else kept
    return out


@dataclass
class BookE2E:
    """Whole-book gate verdict plus the full execution audit trail.

    ``span`` = the (tz-naive) first/last bar the book was measured over -- the weight panel's
    own index span (qs-6ig8), which is what both CAGRs are annualised over."""

    vector_cagr: float
    e2e_cagr: float
    gap_bps: float  # (e2e - vector) in bps/yr; negative = execution costs more than modeled
    verdict: str  # "ok" | "warn"
    book: BookBacktestResult
    span: tuple[pd.Timestamp, pd.Timestamp] | None = None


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
    currency: BookCurrency | None = None,
    fx_translated: bool = False,
    account_currency: str | None = None,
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
    overrides every column.

    **Measurement span (qs-6ig8).** The book is measured over the weight panel's OWN index
    span ``[weights.index.min(), weights.index.max()]``: bars outside it are dropped before
    either path runs, so both CAGRs (``compute_metrics`` annualises over ``len(equity)``) cover
    exactly the period the book was defined on. Before this, an OOS-slice panel handed
    full-history bars had every pre-slice bar counted as a flat year-fraction -- #736's OOS gap
    read -107 bps/yr where the window's real gap was -224.7. A panel that spans the bars (the
    usual call, warm-up rows included) is unaffected: a strategy that *chooses* to be flat
    inside its own index still pays that time. The span used is returned on ``BookE2E.span``.

    **Currency guard (qs-2ytu.26).** Both paths book every column into ONE currency, so a
    column quoted in another (a CNY leg in a USD book, a TO listing's CAD bars) would drop its
    FX P&L from the verdict silently. Each column's currency is ``currency`` where it names
    one, else its market yaml's (``trading.currency``); the ledger is ``account_currency``
    (``None`` -> the one currency the columns share). A mismatch raises ``ValueError`` before
    either path runs, unless ``fx_translated=True`` declares those bars already converted into
    the account currency. ``account_currency`` also builds the default engine (like ``risk``);
    a supplied ``engine`` checks against its own. Callers whose market currency is the account
    currency (every single-market book) are unaffected."""
    widx = _naive_index(weights.index)
    if len(widx):
        bars_by_code = trim_bars_to_span(bars_by_code, widx.min(), widx.max())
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
            starting_balance=starting_balance,
            commission_bps=fee_bps,
            risk=risk,
            account_currency=account_currency,
        )

    priced = {str(c): b for c, b in bars_by_code.items() if str(c) in map(str, weights.columns)}
    book_account_currency(
        {c: m for c, m in markets.items() if c in priced},
        currency=currency,
        account_currency=account_currency,
        fx_translated=fx_translated,
    )
    close = naive_panel(priced, "close") if priced else pd.DataFrame()
    w = weights.copy()
    w.index = widx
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
        currency=currency,
        fx_translated=fx_translated,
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
        span=(close.index.min(), close.index.max()) if len(close) else None,
    )
