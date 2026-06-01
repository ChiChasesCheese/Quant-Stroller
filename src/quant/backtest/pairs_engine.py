"""Dollar-neutral pairs-trading backtest engine.

Why a dedicated engine
----------------------
``VBTEngine`` is single-asset, long-only. ``PortfolioEngine`` is
multi-asset target-weight but documented as long-only too. Pairs trading
is intrinsically *two-asset* and *long-short*: every long position in the
spread is

    + $X in asset A  AND  - $β·X in asset B

The numerical adjustments — choosing X so gross exposure equals one unit
of capital, paying fees on both legs, handling the rolling hedge ratio —
are specific enough that wrapping vectorbt's general engine would be
more fragile than writing a small dedicated one. This file is ~150
lines of explicit NumPy, no vectorbt, deterministic on identical inputs.

Hedge ratio (β)
---------------
We use rolling ordinary-least-squares on log prices, with the hedge
window passed in via ``hedge_window``. β at bar ``t`` uses the *prior*
``hedge_window`` observations (i.e. the window is shifted by one), so
the spread at ``t`` is strictly causal. This matches the discipline of
``trend_following.py`` and ``bb_reversion.py``.

Spread construction
-------------------
``S_t = log(P_A_t) - β_t · log(P_B_t)``

The caller passes raw bars. We compute log prices internally and reduce
both NaN handling and timestamp alignment to inner-joining the two ``ts``
columns. Any timestamps present in only one input are silently dropped.

Dollar-neutral execution
------------------------
At any moment we hold one of:
  - flat: cash only.
  - +1 spread: long A, short β·B. Gross dollar exposure is ``$1 + $β``;
    we normalize by ``1 + |β|`` so the *total gross* (long + |short|)
    equals one unit of equity.
  - -1 spread: short A, long β·B (mirror image).

Sign convention: if β is negative (legs move in opposite directions —
unusual for a typical pair like AUD vs NZD, but possible for some
cross-FX), we still apply the formula faithfully. The strategy logic
in PairsTrading is sign-agnostic; the equity curve here is too.

PnL accounting per bar
----------------------
On the bar following an entry/exit event ("exec at next close"):

    leg_A_pnl = w_A * r_A * equity
    leg_B_pnl = w_B * r_B * equity
    equity_{t+1} = equity_t + leg_A_pnl + leg_B_pnl - fees

where ``w_A, w_B`` are the *signed dollar* weights and r_A, r_B are
simple (close-to-close) returns. We deliberately use simple returns,
not log returns: the equity curve is a $-based geometric compounding
of (1 + r_portfolio).

Fees
----
``fees_bps_per_leg`` charges that many basis points each time *either*
leg trades. Crossing from flat → long_spread pays 2 x bps (both legs
trade). Closing pays 2 x bps. Round-trip cost ≈ 4 x bps.

Limitations
-----------
- Spread positions are always sized at gross-1; no vol targeting.
- No borrow cost on the short leg. For G10 FX this is reasonable
  (borrow is essentially zero); for individual equities a 1-2%
  annual financing drag would be realistic and is *not* added here.
- The hedge window must end before the trading window starts in the
  sense that the first ``hedge_window`` bars produce NaN spreads and
  therefore no trades. The engine warms up silently.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.pairs_trading import PairsTrading


@dataclass
class PairsBacktestResult(BacktestResult):
    """Augmented result: also exposes the spread and z-score series."""

    spread: pd.Series | None = None
    beta: pd.Series | None = None
    position: pd.Series | None = None  # +1 long-spread, -1 short, 0 flat


def _rolling_ols_beta(log_a: pd.Series, log_b: pd.Series, window: int) -> pd.Series:
    """Rolling OLS slope of log_a regressed on log_b. Causal: β_t uses
    the prior ``window`` observations only (the result is shifted by 1).

    Implements β = Cov(a, b) / Var(b) with population statistics
    (``ddof=0``). Pandas' rolling.cov and rolling.var default to ddof=1;
    both numerator and denominator share the same ddof so the choice
    cancels — we go with the default for ``cov`` and matching ``var``.
    """
    cov = log_a.rolling(window).cov(log_b)
    var = log_b.rolling(window).var()
    beta = cov / var.where(var > 0)
    # Shift by 1: β at row t was estimated from data through t-1.
    return beta.shift(1)


def compute_spread(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    hedge_window: int,
) -> pd.DataFrame:
    """Build a strictly-causal log-spread bars frame from two inputs.

    Args:
        bars_a: bars for asset A (columns ts, close, ...). Monotonic ts.
        bars_b: bars for asset B. Monotonic ts.
        hedge_window: rolling window for the hedge ratio. Must be >= 5.

    Returns:
        DataFrame with columns ts, close, beta, log_pa, log_pb. ``close``
        is the spread ``S_t = log(P_A_t) - β_t · log(P_B_t)``. ``beta`` is
        the rolling OLS hedge ratio (shifted by 1 → strictly causal). The
        first ``hedge_window`` rows have NaN ``beta`` and NaN ``close``.
    """
    if hedge_window < 5:
        raise ValueError(f"hedge_window must be >= 5, got {hedge_window}")
    a = bars_a[["ts", "close"]].rename(columns={"close": "pa"}).copy()
    b = bars_b[["ts", "close"]].rename(columns={"close": "pb"}).copy()
    merged = pd.merge(a, b, on="ts", how="inner").sort_values("ts").reset_index(drop=True)
    merged["log_pa"] = np.log(merged["pa"].astype(float))
    merged["log_pb"] = np.log(merged["pb"].astype(float))
    merged["beta"] = _rolling_ols_beta(merged["log_pa"], merged["log_pb"], hedge_window)
    merged["close"] = merged["log_pa"] - merged["beta"] * merged["log_pb"]
    return merged[["ts", "close", "beta", "log_pa", "log_pb", "pa", "pb"]]


class PairsEngine:
    """Dollar-neutral pairs backtester. One engine instance per param choice.

    Args:
        init_cash: starting equity (USD).
        fees_bps_per_leg: bps charged on each leg's trade. Round-trip
            (open + close, two legs each) costs ≈ 4 x bps. For FX, 2 bps
            per leg is realistic; for US equities, 5 bps; for crypto,
            10 bps.
        periods_per_year: annualization base. FX & equities = 252;
            crypto = 365.
    """

    def __init__(
        self,
        init_cash: float = 100_000.0,
        fees_bps_per_leg: float = 2.0,
        periods_per_year: int = 252,
    ) -> None:
        self.init_cash = float(init_cash)
        self.fees_bps_per_leg = float(fees_bps_per_leg)
        self.periods_per_year = int(periods_per_year)

    def run(
        self,
        bars_a: pd.DataFrame,
        bars_b: pd.DataFrame,
        strategy: PairsTrading,
        hedge_window: int = 60,
    ) -> PairsBacktestResult:
        """Backtest a PairsTrading strategy on two asset bars.

        The state machine in ``strategy`` decides the *desired* position
        (-1, 0, +1) at each bar. We compound the dollar-neutral PnL.

        Args:
            bars_a, bars_b: bars frames. Need ``ts`` and ``close`` columns.
            strategy: a configured ``PairsTrading`` instance.
            hedge_window: lookback for the rolling hedge ratio.

        Returns:
            PairsBacktestResult including equity curve, spread, β series,
            position series, and standard risk metrics.
        """
        spread_bars = compute_spread(bars_a, bars_b, hedge_window)
        sig = strategy.signals(spread_bars)

        # Reconstruct the desired state series from event booleans. We can't
        # use ffill on (entry=±1, exit=0, otherwise=NaN) because that would
        # carry the position through *flat* gaps between an exit and the next
        # entry. Run a small state-machine loop instead: O(n), explicit.
        n = len(spread_bars)
        # PairsTrading always emits all four event series; the Optional type
        # on the Signal dataclass is for single-side strategies.
        assert sig.short_entries is not None
        assert sig.short_exits is not None
        le = sig.long_entries.to_numpy()
        lx = sig.long_exits.to_numpy()
        se = sig.short_entries.to_numpy()
        sx = sig.short_exits.to_numpy()
        state_arr_recon = np.zeros(n, dtype=np.int8)
        cur = 0
        for t in range(n):
            if cur == 0:
                if le[t]:
                    cur = 1
                elif se[t]:
                    cur = -1
            elif cur == 1:
                if lx[t]:
                    cur = 0
            else:  # cur == -1
                if sx[t]:
                    cur = 0
            state_arr_recon[t] = cur
        state = pd.Series(state_arr_recon, index=range(n), dtype="int8")

        # Causal execution: decision at t executes at close of t+1.
        # In dollar terms, when state == +1 we are long $w_a of A and
        # short $w_b of B at the close of the *prior* bar.
        beta = spread_bars["beta"].to_numpy()
        pa = spread_bars["pa"].to_numpy()
        pb = spread_bars["pb"].to_numpy()

        # Simple per-bar returns.
        ra = np.zeros(n)
        rb = np.zeros(n)
        ra[1:] = pa[1:] / pa[:-1] - 1.0
        rb[1:] = pb[1:] / pb[:-1] - 1.0

        state_arr = state.to_numpy()
        # Executed state at bar t is the decision from bar t-1.
        exec_state = np.zeros(n)
        exec_state[1:] = state_arr[:-1]

        # Dollar weights per leg. Normalize so gross exposure (|w_a|+|w_b|) = 1.
        # When |β| is NaN (warmup) we treat the bar as flat to avoid contagion.
        beta_safe = np.where(np.isnan(beta), 0.0, beta)
        gross_unit = 1.0 + np.abs(beta_safe)
        # Avoid div-by-zero on first row where beta might be 0; in that case
        # the position is degenerate (no B leg). We simply set weights to 0
        # on bars where the spread is undefined.
        gross_unit = np.where(gross_unit > 0, gross_unit, 1.0)
        w_a = exec_state * (1.0 / gross_unit)
        w_b = exec_state * (-beta_safe / gross_unit)
        # Where the spread is NaN, force flat.
        spread_nan = np.isnan(spread_bars["close"].to_numpy())
        w_a = np.where(spread_nan, 0.0, w_a)
        w_b = np.where(spread_nan, 0.0, w_b)

        # Per-bar portfolio return: w_A * r_A + w_B * r_B.
        port_ret = w_a * ra + w_b * rb

        # Fees: when *either* leg's signed weight changes, that leg trades.
        # Bps charge applied on the absolute change in weight for that leg.
        d_wa = np.empty(n)
        d_wb = np.empty(n)
        d_wa[0] = abs(w_a[0])
        d_wb[0] = abs(w_b[0])
        d_wa[1:] = np.abs(np.diff(w_a))
        d_wb[1:] = np.abs(np.diff(w_b))
        fee_rate = self.fees_bps_per_leg / 1e4
        cost = (d_wa + d_wb) * fee_rate

        net_ret = port_ret - cost
        equity = self.init_cash * np.cumprod(1.0 + net_ret)

        eq_series = pd.Series(equity, index=spread_bars["ts"].to_numpy())
        metrics = compute_metrics(eq_series, periods_per_year=self.periods_per_year)

        return PairsBacktestResult(
            equity=eq_series,
            returns=eq_series.pct_change().fillna(0.0),
            total_return=metrics.total_return,
            cagr=metrics.cagr,
            sharpe=metrics.sharpe,
            sortino=metrics.sortino,
            max_drawdown=metrics.max_drawdown,
            calmar=metrics.calmar,
            spread=pd.Series(spread_bars["close"].to_numpy(), index=spread_bars["ts"].to_numpy()),
            beta=pd.Series(beta, index=spread_bars["ts"].to_numpy()),
            position=pd.Series(exec_state, index=spread_bars["ts"].to_numpy()),
        )
