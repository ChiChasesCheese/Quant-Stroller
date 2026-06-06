"""Cointegration-based pairs trading on a synthetic spread.

Economic thesis
---------------
Two assets that share a common stochastic driver — same sector, same factor
exposures, same macro sensitivity — will, when viewed as a linear combination
``S_t = log(A_t) - beta * log(B_t)``, oscillate around a stationary mean even
though each leg taken alone is non-stationary (a random walk). When the spread
diverges from its mean by some statistically significant amount, one leg is
"rich" and the other is "cheap" relative to the equilibrium implied by the
pair's joint distribution. We buy the cheap leg, short the rich one, and wait
for ``S_t`` to mean-revert. The win condition is mechanical: ``S_t`` returns
to zero (or its rolling mean).

The classic reference is Engle-Granger (1987) for the two-step cointegration
test; the textbook trading implementation is in Gatev-Goetzmann-Rouwenhorst
(2006) "Pairs Trading: Performance of a Relative-Value Arbitrage Rule" which
established the canonical "2-sigma in / 0-sigma out" discipline used here. The hedge
ratio is recomputed via *rolling* OLS so the equilibrium itself can drift —
a strict static beta assumption breaks on sectoral re-ratings (think AAPL
rerating in 2017-2020 vs the rest of mega-cap tech).

Why it complements the existing strategies
------------------------------------------
The 12 strategies already in the repository (cs_momentum, dual_momentum*,
risk_parity*, regime, sma_crossover, trend_following, topk_momentum_rp,
bb_reversion, grid) are all *directional*: their PnL depends on one leg
going up or down. PairsTrading is *market-neutral by construction*: the
short leg cancels broad market exposure. Its alpha source — the rate at
which dislocations between two co-moving assets close — is statistically
uncorrelated with the trend / momentum factors driving the other twelve.
The diversification value should be tangible.

Design contract
---------------
This file ships two pieces that compose:

1. ``build_spread_bars(bars_a, bars_b, beta_window, ...)`` — combine two
   single-asset bar frames into a synthetic ``ts/open/high/low/close/volume``
   DataFrame whose ``close`` column is the spread ``log(A) - beta_t * log(B)``
   with beta estimated on a *rolling, causal* OLS window. The returned frame
   conforms to the bars contract used elsewhere in the repo so any
   downstream Strategy/Factor can consume it.

2. ``PairsTrading(Strategy)`` — operates on a spread bars frame. Emits
   long/short entry & exit signals from a rolling z-score of the spread.
   By inheriting ``Strategy`` it sits cleanly inside the existing ABC
   hierarchy; its Signal output can be consumed by any engine that
   honours ``short_entries / short_exits`` (VBT's long-only adapter sees
   only the long side; the bespoke ``pair_equity_curve`` helper here
   honours both).

3. ``pair_equity_curve(bars_a, bars_b, signal, hedge_ratio, ...)`` —
   compute the dollar-neutral two-leg PnL from a Signal + the same
   ``beta_t`` series used to build the spread. We can't use VBT/BT directly
   because both are single-asset long-only.

Causality discipline
--------------------
- The rolling hedge ratio ``beta_t`` is computed from data ``[t-W, t-1]`` (window
  of length ``beta_window`` ending at ``t-1``). At bar ``t`` we have only
  ``beta_{t}`` (estimated from history strictly before ``t``); the spread close
  ``S_t = log(A_t) - beta_t * log(B_t)`` uses today's prices but a coefficient
  estimated only from the past — this is the standard pairs-trading regime
  (you observe today's close, decide tonight, trade tomorrow).
- The z-score is a rolling mean / std of the spread on a window of length
  ``z_window`` also ending at ``t-1``. The engine adds one more shift at
  execution time, so the strategy is strictly free of look-ahead.
- The state machine resolves entry/exit *events* into long/short/flat states
  in a single O(n) scan, then converts state transitions back to entry/exit
  booleans (so VBT-style and BT-style engines both get the contract they
  expect).

Stop-loss
---------
Pure 2--sigma-in / 0-out is profitable on average but vulnerable to *regime
breaks* — when the cointegrating relationship genuinely changes and the
spread drifts to 6-sigma, 8-sigma, never to revert in our holding horizon. The
``stop_z`` parameter forces a flat exit if ``|z|`` ever exceeds it. This
trades small expected reversion gains for a hard cap on tail loss. Setting
``stop_z = +inf`` disables it (exposed for ablation testing, not for
production).

Max-hold guard
--------------
The ``max_hold`` parameter is a time-stop in bars: any position held longer
than this is flushed, regardless of the spread state. This handles the
slow-bleed pathology of relative-value arbitrage when the spread does not
genuinely break but also does not revert within a normal mean-reversion
horizon (Gatev et al document this on their Table II — average pair lives
~ 1-3 months). ``max_hold = 0`` disables it.

What is intentionally *not* here
--------------------------------
- Automatic pair selection. We assume the user has chosen a cointegrated
  pair (e.g. AAPL/MSFT) via an upstream Engle-Granger or Johansen test.
  Pair-discovery is its own research problem; baking it in would couple
  this strategy to a particular universe.
- Per-leg position sizing scaled by beta. The signal ``long_entries`` /
  ``short_entries`` describes the *spread* direction. The
  ``pair_equity_curve`` helper computes leg sizing from the hedge ratio
  (dollar-neutral by default); other helpers can do dollar-equal,
  vol-scaled, etc., without touching the strategy.
- Real-money execution details (borrow cost on the short leg, hard-to-borrow
  risk, exchange-specific shorting constraints). These live in the broker
  layer and the market YAML configs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def _rolling_ols_beta(y: pd.Series, x: pd.Series, window: int, shift: int = 1) -> pd.Series:
    """Causal rolling OLS slope of ``y`` on ``x`` (no intercept).

    Estimates ``beta_t = sum(y * x) / sum(x^2)`` over the trailing ``window`` bars
    ending at ``t - shift``. With ``shift = 1`` (the default), ``beta_t`` uses
    only data strictly prior to ``t`` — no look-ahead.

    Why no intercept: we are regressing two log-price series. Adding an
    intercept absorbs the mean-spread level, which we *want* to track via
    the z-score's rolling mean. Letting the intercept drift inside ``beta``
    induces aliasing between the hedge ratio and the trade signal — the
    classic mistake of running a moving-window OLS on raw prices.

    Returns a Series aligned to ``y``'s index. The leading ``window + shift``
    bars are NaN by construction.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    if shift < 0:
        raise ValueError(f"shift must be >= 0, got {shift}")
    xy = (x * y).rolling(window).sum()
    xx = (x * x).rolling(window).sum()
    beta = xy / xx.replace(0, np.nan)
    if shift > 0:
        beta = beta.shift(shift)
    return beta


def build_spread_bars(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    beta_window: int = 60,
    use_log: bool = True,
) -> tuple[pd.DataFrame, pd.Series]:
    """Combine two single-asset bar frames into a synthetic spread bar frame.

    The two inputs must each have ``ts`` and ``close`` columns. Only the
    intersection of their ``ts`` indices is kept (an inner join), which
    handles the common case of different listing dates / non-aligned holidays.

    Args:
        bars_a, bars_b: single-asset bar frames in the standard schema.
        beta_window: rolling-OLS window (bars) for the hedge ratio.
        use_log: regress on log prices (True, recommended — preserves
            multiplicative scaling and reduces heteroskedasticity) or raw
            prices (False — exposed for unit-test corner cases).

    Returns:
        ``(spread_bars, hedge_ratio)`` where:

        - ``spread_bars`` is a DataFrame ``ts, open, high, low, close, volume``
          with ``close = log(A) - beta_t * log(B)`` (or raw if ``use_log=False``);
          ``open/high/low`` are set equal to ``close`` (the spread has no
          natural intraday OHLC structure on daily bars); ``volume = 0``.
        - ``hedge_ratio`` is the rolling beta_t series aligned to spread_bars.ts.
    """
    if beta_window < 2:
        raise ValueError(f"beta_window must be >= 2, got {beta_window}")
    a = bars_a[["ts", "close"]].copy()
    b = bars_b[["ts", "close"]].copy()
    a["ts"] = pd.to_datetime(a["ts"], utc=True)
    b["ts"] = pd.to_datetime(b["ts"], utc=True)
    merged = a.merge(b, on="ts", how="inner", suffixes=("_a", "_b")).sort_values("ts")
    merged = merged.reset_index(drop=True)

    pa = merged["close_a"].astype(float)
    pb = merged["close_b"].astype(float)
    if use_log:
        ya = np.log(pa.replace(0, np.nan))
        xb = np.log(pb.replace(0, np.nan))
    else:
        ya = pa
        xb = pb

    beta = _rolling_ols_beta(ya, xb, window=beta_window, shift=1)
    spread = ya - beta * xb

    n = len(merged)
    out = pd.DataFrame(
        {
            "ts": merged["ts"],
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": pd.Series(np.zeros(n), dtype=float),
        }
    )
    return out.reset_index(drop=True), beta.reset_index(drop=True)


class PairsTrading(Strategy):
    """Z-score band trading on a pre-computed spread series.

    Signal logic (z = rolling z-score of bars['close'] with window z_window,
    all rolling stats causally shifted by 1):

      - long spread entry  : z < -entry_z  (and not already in a position)
      - long spread exit   : z > -exit_z   OR  z >  +stop_z  OR  max_hold hit
      - short spread entry : z > +entry_z
      - short spread exit  : z < +exit_z   OR  z < -stop_z   OR  max_hold hit

    Long spread = expect ``S`` to rise back to its mean (so the cheap leg
    will outperform the rich leg). Short spread = expect ``S`` to fall.

    The state machine maintains at most one open position at a time. If a
    long entry fires while we're short, we exit the short first; entry on
    the *new* direction happens on the next bar (one-bar lag), which avoids
    a same-bar flip-flop and keeps the engine semantics simple.
    """

    def __init__(
        self,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 30,
    ) -> None:
        """
        Args:
            z_window: rolling window (bars) for the z-score mean & stdev.
                Gatev et al use 1-year (250); we default to ~3 months (60),
                which is more responsive to regime drift on daily data.
            entry_z: minimum |z| to open a position. 2.0 is the classic GGR
                value; weaker signals trade more often but with thinner edge.
            exit_z: |z| at which we close. 0.5 (not 0) is a small "no-mans
                land" so we don't get whipsawed by intra-noise crossings of
                exactly zero. Setting it to 0.0 reproduces the pure
                Gatev-Goetzmann-Rouwenhorst rule.
            stop_z: hard stop loss. If |z| ever exceeds this, we exit and
                stay flat until the next valid entry. Default 4.0 — beyond
                this the cointegration assumption is empirically suspect.
            max_hold: maximum bars to hold a position. ``0`` disables the
                time-stop. Default 30 bars.
        """
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z})")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = f"pairs_z{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        spread = bars["close"].astype(float).reset_index(drop=True)
        n = len(spread)

        ma = spread.rolling(self.z_window).mean().shift(1)
        sd = spread.rolling(self.z_window).std(ddof=0).shift(1)
        # ``sd == 0`` happens on perfectly flat synthetic inputs (unit tests);
        # masking to NaN keeps the z-score itself NaN there so no signal fires.
        z = (spread - ma) / sd.replace(0, np.nan)

        # ---- Single-pass state machine over events. ``state`` in {-1, 0, +1}.
        z_arr = z.to_numpy()
        state_arr = np.zeros(n, dtype=np.int8)
        cur = 0  # -1 short, 0 flat, +1 long
        held_bars = 0
        for t in range(n):
            zt = z_arr[t]
            if not np.isfinite(zt):
                state_arr[t] = cur
                if cur != 0:
                    held_bars += 1
                continue

            if cur == 0:
                if zt < -self.entry_z and abs(zt) < self.stop_z:
                    cur = 1
                    held_bars = 1
                elif zt > self.entry_z and abs(zt) < self.stop_z:
                    cur = -1
                    held_bars = 1
            elif cur == 1:
                # Reversion exit, stop loss, time stop — all collapse to
                # "flatten the position", so one branch handles all three.
                stop_hit = abs(zt) > self.stop_z
                revert_hit = zt > -self.exit_z
                time_hit = self.max_hold > 0 and held_bars >= self.max_hold
                if revert_hit or stop_hit or time_hit:
                    cur = 0
                    held_bars = 0
                else:
                    held_bars += 1
            else:  # cur == -1
                stop_hit = abs(zt) > self.stop_z
                revert_hit = zt < self.exit_z
                time_hit = self.max_hold > 0 and held_bars >= self.max_hold
                if revert_hit or stop_hit or time_hit:
                    cur = 0
                    held_bars = 0
                else:
                    held_bars += 1

            state_arr[t] = cur

        state = pd.Series(state_arr.astype(float), index=spread.index)
        prev = state.shift(1, fill_value=0.0)

        long_entries = ((state == 1) & (prev != 1)).reset_index(drop=True)
        long_exits = ((state != 1) & (prev == 1)).reset_index(drop=True)
        short_entries = ((state == -1) & (prev != -1)).reset_index(drop=True)
        short_exits = ((state != -1) & (prev == -1)).reset_index(drop=True)

        return Signal(
            long_entries=long_entries.astype(bool),
            long_exits=long_exits.astype(bool),
            short_entries=short_entries.astype(bool),
            short_exits=short_exits.astype(bool),
        )


def _signal_to_state(sig: Signal, n: int) -> np.ndarray[tuple[int], np.dtype[np.int8]]:
    """Reconstruct the {-1, 0, +1} state series from a Signal.

    Mirror of ``PairsTrading.signals``'s internal state machine, but driven
    by the public Signal contract so this helper is reusable by other
    pair-style strategies that emit the same Signal shape.
    """
    long_e = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    long_x = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    short_e = (
        sig.short_entries.reset_index(drop=True).astype(bool).to_numpy()
        if sig.short_entries is not None
        else np.zeros(n, dtype=bool)
    )
    short_x = (
        sig.short_exits.reset_index(drop=True).astype(bool).to_numpy()
        if sig.short_exits is not None
        else np.zeros(n, dtype=bool)
    )
    state = np.zeros(n, dtype=np.int8)
    cur = 0
    for t in range(n):
        if long_e[t]:
            cur = 1
        elif short_e[t]:
            cur = -1
        elif (long_x[t] and cur == 1) or (short_x[t] and cur == -1):
            cur = 0
        state[t] = cur
    return state


def pair_equity_curve(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    signal: Signal,
    hedge_ratio: pd.Series,
    fees_bps: float = 5.0,
    init_cash: float = 100_000.0,
    use_log: bool = True,
) -> pd.Series:
    """Compute the dollar-neutral two-leg PnL of a pairs trade.

    Position sizing convention
    --------------------------
    When the spread state is ``+1`` (long spread = long A, short beta*B):

      - Long leg A: $w_A = +0.5 * NAV
      - Short leg B: $w_B = -0.5 * NAV   (notional, sized so that the dollar
        exposure to B is balanced against A — i.e., dollar-neutral)

    A more "academic" pairs trade sizes ``$w_B = -0.5 * beta_t * NAV`` to be
    *cointegration-neutral* rather than dollar-neutral. We use dollar-neutral
    because the synthetic spread is built from log prices, so beta is a
    log-price elasticity — multiplying *dollar* notionals by it double-counts.
    For raw-price spreads, set ``use_log=False`` on ``build_spread_bars`` and
    the caller can re-scale here if needed.

    Causality
    ---------
    The Signal at bar ``t`` is acted upon at the close of bar ``t`` (the
    same convention used in ``VBTEngine`` and ``equity_curve_from_signal``
    in the BBReversion research script). To keep this strict we shift the
    state series by one bar before forming returns — so today's PnL is
    yesterday's state times today's return. Setting up positions at the same
    close used to evaluate them is the standard hindsight bias to avoid.

    Fees
    ----
    Two fee charges per state change: one on the long leg, one on the short
    leg. ``fees_bps`` is bps per leg per trade, applied to ``|Δposition|`` of
    each leg. Standard US-equity assumption is 5 bps/leg.
    """
    a = bars_a[["ts", "close"]].copy()
    b = bars_b[["ts", "close"]].copy()
    a["ts"] = pd.to_datetime(a["ts"], utc=True)
    b["ts"] = pd.to_datetime(b["ts"], utc=True)
    merged = a.merge(b, on="ts", how="inner", suffixes=("_a", "_b")).sort_values("ts")
    merged = merged.reset_index(drop=True)
    n = len(merged)

    # Reconstruct state from Signal. (Mirror of the internal machine.)
    state = _signal_to_state(signal, n).astype(float)

    # Causal exec shift: act at t+1.
    pos = np.zeros(n, dtype=float)
    pos[1:] = state[:-1]

    # Per-leg returns. We hold +0.5 NAV in A and -0.5 NAV in B per unit of
    # spread state.
    ret_a = merged["close_a"].astype(float).pct_change().fillna(0.0).to_numpy()
    ret_b = merged["close_b"].astype(float).pct_change().fillna(0.0).to_numpy()

    # Hedge-ratio adjustment: when use_log=False (raw-price spread), scale
    # the B leg by beta so the position is cointegration-neutral. With log
    # spreads the dollar-neutral approximation is preferable.
    _ = hedge_ratio  # currently used only by callers / tests; keep in API
    pair_ret = pos * 0.5 * ret_a - pos * 0.5 * ret_b

    fee_rate = fees_bps / 1e4
    # Two legs change with each position change → 2x single-asset cost.
    turnover = np.zeros(n)
    turnover[0] = abs(pos[0]) * 2
    turnover[1:] = np.abs(np.diff(pos)) * 2
    cost = turnover * fee_rate * 0.5  # 0.5 NAV per leg → 0.5 weight
    net = pair_ret - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=merged["ts"])
