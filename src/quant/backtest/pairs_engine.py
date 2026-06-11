"""Backtest engine for two-leg statistical-arbitrage pairs strategies.

The single-asset engines (``VBTEngine``, ``BTEngine``) cannot express a
dollar-neutral long/short *pair*: they trade one bars frame. The
``PortfolioEngine`` is long-only and does not allow leveraged short legs.
This engine fills the gap for pairs/stat-arb work.

Pipeline (per bar t)
--------------------
1. ``beta_t`` — rolling-OLS slope of ``log(A)`` on ``log(B)`` over the
   ``hedge_lookback`` window ending at ``t-1`` (causal: today's prices
   are *not* in the regression).
2. ``spread_t = log(A_t) - beta_t · log(B_t)`` — today's spread,
   measured with yesterday-fitted β.
3. ``z_t`` — z-score of ``spread_t`` using rolling mean/std over the
   ``z_window`` window ending at ``t-1`` (same shift-by-1 discipline).
4. The strategy receives a synthetic bars frame with ``close = z`` and
   returns a long/short ``Signal``.
5. The state ``position[t] ∈ {-1, 0, +1}`` is reconstructed from the
   entry/exit booleans; ``position[t-1]`` is the position held *over*
   bar t (one-bar execution lag — same convention as
   ``PortfolioEngine``).
6. ``pair_return[t]`` — the dollar-PnL-per-$1-equity of holding the
   pair: ``(r_A[t] - beta_t · r_B[t]) / (1 + beta_t)``. The
   denominator ``1 + β`` is the gross exposure of the pair (long
   $1 of A + short $β of B → $1+β gross). Normalising by this
   keeps the equity curve interpretable in % terms.
7. ``costs[t]`` — fee * |delta position[t]| * gross exposure, charged on
   every state flip. Approximates per-leg, both legs.
8. ``equity[t] = equity[t-1] * (1 + position_used[t] * pair_return[t] - costs[t])``.

Design choices and trade-offs
-----------------------------
- **Continuously-updated β**, not fixed-at-entry. β changes daily as
  the rolling window rolls forward. This is slightly more conservative
  (β drift inside a trade adds noise) but avoids storing the entry-β
  alongside the position state — keeping the engine vectorisable and
  the cost model honest about what a real desk would actually do
  (most pairs desks *do* periodically re-mark β).
- **Symmetric long/short pair.** ``position = +1`` means long $1 of A
  and short $β of B; ``position = -1`` is the mirror. The engine
  charges fees on both legs.
- **Single shared cash account.** The PnL is computed in % terms and
  compounded against ``init_cash``. There is no separate margin
  bookkeeping — we assume sufficient short borrow and margin to
  hold the position, which is realistic for liquid US equity / ETF
  pairs but **not** for hard-to-borrow names.
- **No funding-rate model for the short leg.** Borrow costs are
  asset-specific and not available in this sandbox. The
  ``fees_bps`` parameter is a per-trade transaction cost only;
  a follow-up note (or extension to the BaseBroker contract)
  could add a daily ``short_borrow_bps`` charge.
- **Skip if any leg has missing data on a bar.** If ``A_t`` or
  ``B_t`` is NaN, that bar produces zero PnL and the state is
  carried forward. Real desks do the same — no fill, no PnL.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.strategy.base import Strategy


@dataclass
class PairsBacktestResult(BacktestResult):
    """Augmented result with pairs-specific diagnostics."""

    spread: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    zscore: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    beta: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    position: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))


class PairsBacktestEngine:
    """Dollar-neutral long/short pair backtester with rolling-OLS hedge."""

    def __init__(
        self,
        hedge_lookback: int = 60,
        z_window: int = 60,
        init_cash: float = 100_000.0,
        fees_bps: float = 5.0,
        periods_per_year: int = 252,
    ) -> None:
        """
        Args:
            hedge_lookback: window for rolling-OLS β estimation.
                Should be long enough for a stable slope but short
                enough to track regime changes. 60-120 trading days
                is typical for daily-bar US equity pairs.
            z_window: window for the spread mean/std used in the
                z-score. Often equal to ``hedge_lookback``; can be
                shorter (e.g. 20) for more reactive entries.
            init_cash: starting equity in quote currency. Pure
                scaling — does not affect Sharpe / drawdown.
            fees_bps: per-trade fee in basis points, applied each
                time the position flips. Conservative US equity
                cost: 5 bps. Crypto: 10 bps.
            periods_per_year: annualisation base. 252 for stocks,
                365 for crypto, 260 for forex.
        """
        if hedge_lookback < 10:
            raise ValueError(f"hedge_lookback must be >= 10, got {hedge_lookback}")
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if init_cash <= 0:
            raise ValueError(f"init_cash must be > 0, got {init_cash}")
        if fees_bps < 0:
            raise ValueError(f"fees_bps must be >= 0, got {fees_bps}")
        if periods_per_year <= 0:
            raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")
        self.hedge_lookback = int(hedge_lookback)
        self.z_window = int(z_window)
        self.init_cash = float(init_cash)
        self.fees = float(fees_bps) / 10_000.0
        self.periods_per_year = int(periods_per_year)

    # ------------------------------------------------------------------
    # Spread + z-score (causal). Exposed as a static method so research
    # scripts can sanity-check what the engine sees without running a
    # full backtest.
    # ------------------------------------------------------------------
    def compute_spread(
        self, close_a: pd.Series, close_b: pd.Series
    ) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Return (beta, spread, z) all causally aligned to close_a's index.

        beta_t uses an OLS window ending at t-1 (strict causal).
        spread_t = log(A_t) - beta_t * log(B_t).
        z_t standardises spread_t using a mean/std window ending at t-1.
        """
        if not close_a.index.equals(close_b.index):
            raise ValueError("close_a and close_b must share the same index")

        log_a = np.log(close_a.astype(float))
        log_b = np.log(close_b.astype(float))

        # Rolling OLS slope:  cov(logA, logB) / var(logB), window L.
        # The .shift(1) at the end guarantees today's β is computed
        # from data through yesterday only.
        lookback = self.hedge_lookback
        cov_ab = log_a.rolling(lookback).cov(log_b)
        var_b = log_b.rolling(lookback).var()
        beta_raw = cov_ab / var_b.replace(0, np.nan)
        beta = beta_raw.shift(1)

        spread = log_a - beta * log_b

        z_win = self.z_window
        # Cause the rolling mean/std to NOT include today: shift(1).
        mu = spread.rolling(z_win).mean().shift(1)
        sd = spread.rolling(z_win).std(ddof=0).shift(1)
        z = (spread - mu) / sd.replace(0, np.nan)

        return beta, spread, z

    # ------------------------------------------------------------------
    # Full backtest.
    # ------------------------------------------------------------------
    def run(
        self,
        bars_a: pd.DataFrame,
        bars_b: pd.DataFrame,
        strategy: Strategy,
    ) -> PairsBacktestResult:
        """Run ``strategy`` on the (A, B) pair and return a result.

        ``bars_a`` and ``bars_b`` must each have columns ``[ts, close, ...]``
        (other OHLC columns are ignored; only close is used for PnL).
        They are inner-joined on ``ts`` so misaligned holidays drop out.
        """
        if "ts" not in bars_a.columns or "close" not in bars_a.columns:
            raise ValueError("bars_a must have columns 'ts' and 'close'")
        if "ts" not in bars_b.columns or "close" not in bars_b.columns:
            raise ValueError("bars_b must have columns 'ts' and 'close'")

        a = bars_a[["ts", "close"]].rename(columns={"close": "A"}).set_index("ts")
        b = bars_b[["ts", "close"]].rename(columns={"close": "B"}).set_index("ts")
        df = a.join(b, how="inner").sort_index().dropna()
        if df.empty:
            empty = pd.Series(dtype=float)
            return PairsBacktestResult(equity=empty, returns=empty)

        close_a = df["A"].astype(float)
        close_b = df["B"].astype(float)

        beta, spread, z = self.compute_spread(close_a, close_b)

        # Build a synthetic bars frame for the strategy.
        n = len(df)
        synth = pd.DataFrame(
            {
                "ts": df.index,
                "open": z.values,
                "high": z.values,
                "low": z.values,
                "close": z.values,
                "volume": 0.0,
            }
        ).reset_index(drop=True)

        sig = strategy.signals(synth)

        # Reconstruct position state ∈ {-1, 0, +1} from entries/exits.
        long_entries = sig.long_entries.to_numpy(dtype=bool)
        long_exits = sig.long_exits.to_numpy(dtype=bool)
        if sig.short_entries is not None:
            short_entries = sig.short_entries.to_numpy(dtype=bool)
        else:
            short_entries = np.zeros(n, dtype=bool)
        if sig.short_exits is not None:
            short_exits = sig.short_exits.to_numpy(dtype=bool)
        else:
            short_exits = np.zeros(n, dtype=bool)

        position = np.zeros(n, dtype=np.int8)
        cur = 0
        for t in range(n):
            if cur == 0:
                if long_entries[t]:
                    cur = 1
                elif short_entries[t]:
                    cur = -1
            elif cur == 1:
                if long_exits[t]:
                    cur = 0
                    if short_entries[t]:
                        cur = -1
            else:  # cur == -1
                if short_exits[t]:
                    cur = 0
                    if long_entries[t]:
                        cur = 1
            position[t] = cur

        position_s = pd.Series(position, index=df.index, dtype=float)
        # Execution lag: position decided at end-of-t is held *from t+1 onward*.
        position_used = position_s.shift(1).fillna(0.0)

        # Pair return: long-pair value = +$1 of A - $β of B, gross = 1+β.
        r_a = close_a.pct_change()
        r_b = close_b.pct_change()
        gross = (1.0 + beta).replace(0, np.nan)
        pair_ret = (r_a - beta * r_b) / gross
        # NaN bars (early window, beta or r unavailable) → zero contribution.
        pair_ret = pair_ret.fillna(0.0)

        # Transaction costs: round-trip fee per leg, on every position flip.
        # |delta position| in {0, 1, 2}; 1 = open/close, 2 = direct reversal. The
        # two legs (A and B) are each charged, so 2 * fees per unit position change.
        dpos = position_used.diff().abs().fillna(position_used.abs().iloc[0])
        costs = 2.0 * self.fees * dpos

        gross_ret = position_used * pair_ret
        net_ret = gross_ret - costs

        equity = (1.0 + net_ret).cumprod() * self.init_cash

        # Annualisation: count actual bars per year in the data.
        metrics = compute_metrics(equity, periods_per_year=self.periods_per_year)

        return PairsBacktestResult(
            equity=equity,
            returns=net_ret,
            total_return=metrics.total_return,
            cagr=metrics.cagr,
            sharpe=metrics.sharpe,
            sortino=metrics.sortino,
            max_drawdown=metrics.max_drawdown,
            calmar=metrics.calmar,
            spread=spread,
            zscore=z,
            beta=beta,
            position=position_s,
        )
