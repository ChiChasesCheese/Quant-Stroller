"""Z-score spread reversion for a cointegrated pair — statistical arbitrage.

Economic thesis
---------------
When two assets share a common driver (e.g. EUR and GBP both quoted in USD;
two safe-haven currencies; two oil majors), their *spread* — defined as
``log(A) - β·log(B)`` with β the OLS hedge ratio — is approximately a
stationary mean-reverting process. The standard references are:

  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of
    a Relative-Value Arbitrage Rule" — the original empirical study of
    distance-based pairs on US equities. ~1% per month average excess
    return over 1962-2002, no leverage, ≈1.0 Sharpe.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis"
    — formalizes cointegration-based spread construction (Engle-Granger).
  - Avellaneda & Lee (2010), "Statistical Arbitrage in the U.S. Equities
    Market" — z-score formulation with stop-loss for path-dependent
    cointegration breakdowns.

Why this is a complement, not a substitute, to the existing 12 strategies
------------------------------------------------------------------------
The repository ships eleven trend / momentum / risk-parity strategies plus
``bb_reversion`` (single-asset mean reversion). All twelve are *directional*
on a single asset or basket; their net market exposure is positive at almost
all times. ``pairs_zscore`` is *market-neutral by construction* — it holds
+50 % of one leg and -50 % of the other, so the net delta to the underlying
market factor is approximately zero, and so its equity-curve correlation
with any directional strategy is mechanically low. This is the textbook
diversification argument for adding statistical-arb to a long-bias book.

Signal construction
-------------------
For a 2-column price panel ``P = [A, B]`` and rolling window ``lookback``:

1. ``log_A = log(A)``, ``log_B = log(B)``.
2. Causal rolling OLS hedge ratio (closed form): for the window of
   ``lookback`` bars *ending at t-1*,
        β_t = Cov(log_A, log_B) / Var(log_B)
   computed via ``rolling().cov() / rolling().var()`` on the shifted series.
   The shift is mandatory so today's price is not in the window it is
   compared against — the same causality discipline as ``bb_reversion``.
3. Spread at t-1 using β_t:
        s_{t-1} = log_A_{t-1} - β_t · log_B_{t-1}
4. Z-score of spread, normalized by the same lookback:
        z_t = (s_{t-1} - mean(s)) / std(s)
   ``mean`` and ``std`` are also rolling over the window ending at t-1.

Trading rule (state machine)
---------------------------
  - Flat (state = 0):
        z_t < -entry_z  →  go long spread  (state = +1, +50% A, -50% B)
        z_t > +entry_z  →  go short spread (state = -1, -50% A, +50% B)
        otherwise stay flat
  - Long spread (state = +1):
        z_t ≥ -exit_z   →  flatten (spread reverted enough)
        z_t < -stop_z   →  flatten (cointegration broke; preserve capital)
        otherwise hold
  - Short spread (state = -1): mirror image.

Sizing is *dollar-neutral* (the classic GGR convention) rather than
β-weighted. β is used only to detect mispricings; for capital allocation we
budget 50 % gross to each leg. β-weighted hedging is more cointegration-
faithful but doubles the risk of catastrophic loss when β jumps (which is
the dominant failure mode of pairs trading — see Khandani-Lo 2007 on the
August 2007 quant-meltdown).

Causality
---------
Every input to ``z_t`` is shifted so it uses prices through *t-1* only.
The position decided at t executes at t+1 once the engine adds its own
``shift(1)``. There is no look-ahead. ``test_pairs_zscore.py`` enforces
this with a truncation invariance test.

What is intentionally not here
------------------------------
- **ADF / cointegration pre-test gating.** A pre-test that demands p < 0.05
  on the formation window before allowing trades is a classic in-sample
  filter; it can be added by the caller. We assume the user picked the pair
  on a-priori grounds (textbook cointegration: EUR/USD vs GBP/USD,
  AUD vs NZD, USD/JPY vs USD/CHF) and we trade unconditionally.
- **β-weighted hedge sizing.** GGR-style 50/50 dollar-neutral is robust to
  β-jumps. β-weighted would be ``w_A = +0.5 / (1+|β|)``,
  ``w_B = -0.5·β / (1+|β|)`` — a one-line change for any future caller
  who wants it.
- **More than 2 legs.** True portfolio stat-arb (eigenportfolios, PCA
  residual reversion) is a different beast and warrants its own class.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


class PairsZScore:
    """Mean-reversion pairs trade on a cointegrated 2-asset spread.

    Output convention: ``compute_weights(prices)`` returns a DataFrame with
    *signed* weights aligned to the input's index and columns. Each row's
    L1 norm is at most ``gross``; the row sums (net delta) are approximately
    zero by construction. The strategy is intentionally NOT a
    ``PortfolioStrategy`` subclass because that ABC's contract is long-only.
    """

    name: str = "pairs_zscore"

    def __init__(
        self,
        beta_lookback: int = 252,
        z_lookback: int = 90,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        gross: float = 1.0,
    ) -> None:
        """
        Args:
            beta_lookback: rolling window in bars for the OLS hedge-ratio
                fit. Default 252 ≈ 1 year — long enough that β is stable
                bar-to-bar (a too-short window adds spurious noise to the
                spread definition; see Brunnermeier-Pedersen 2009 on
                "demanding liquidity in a stressed window"). The β should
                reflect long-run cointegration, not transient noise.
            z_lookback: rolling window for the spread's z-score
                normalization. Shorter than ``beta_lookback`` because z
                captures the *deviation from the long-run mean*, which is
                a faster-moving signal. Default 90 ≈ one quarter.
            entry_z: absolute z-score threshold to enter a position.
                Textbook 2.0 — a ~2 std-dev mispricing.
            exit_z: absolute z-score threshold to flatten. Must satisfy
                ``exit_z < entry_z``. Smaller = wait closer to mean
                before exit = more profit per trade but more variance.
            stop_z: absolute z-score beyond which we assume the spread has
                regime-shifted and flatten to preserve capital. Must
                satisfy ``stop_z > entry_z``. Avellaneda-Lee use 4-5 on
                US equities; tighter on currencies where regime shifts
                can persist (no fundamental "value anchor").
            gross: total gross exposure cap, |w_A| + |w_B|. Default 1.0
                (50% to each leg). Set < 1 to leave a cash cushion.
        """
        if beta_lookback < 30:
            raise ValueError(f"beta_lookback must be >= 30, got {beta_lookback}")
        if z_lookback < 5:
            raise ValueError(f"z_lookback must be >= 5, got {z_lookback}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}); "
                "otherwise the strategy cannot enter and exit on the same z move"
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}); "
                "otherwise entries are stopped out immediately"
            )
        if not (0 < gross <= 2.0):
            raise ValueError(f"gross must be in (0, 2.0], got {gross}")
        self.beta_lookback = int(beta_lookback)
        self.z_lookback = int(z_lookback)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.gross = float(gross)
        self.name = f"pairs_z_b{beta_lookback}_z{z_lookback}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}"

    def compute_weights(self, prices: pd.DataFrame) -> pd.DataFrame:
        """Signed target-weight panel for a 2-asset price frame.

        Args:
            prices: (ts x 2) close panel. Strictly positive (we take logs).
                Column order = (leg_A, leg_B); leg_A receives +weight when
                z is below -entry (long-spread state) and vice versa.

        Returns:
            (ts x 2) signed weights DataFrame with same index/columns.
            ``weights.iloc[t]`` is the *desired* position at end-of-bar-t;
            the backtest engine is expected to shift by 1 bar to execute at
            t+1 (matching the convention used by ``PortfolioEngine``).
        """
        if prices.shape[1] != 2:
            raise ValueError(f"PairsZScore needs exactly 2 columns, got {prices.shape[1]}")
        if (prices <= 0).any().any():
            raise ValueError("PairsZScore requires strictly positive prices for log()")

        a_col, b_col = prices.columns[0], prices.columns[1]
        log_p = np.log(prices.astype(float))
        # Shifted-by-1 series so today's price is excluded from its own
        # rolling window. β_t and z_t are then strictly causal.
        a_lag = log_p[a_col].shift(1)
        b_lag = log_p[b_col].shift(1)

        # Rolling OLS hedge ratio via closed form: β = Cov / Var.
        # min_periods enforces full-window warmup; before that, β is NaN
        # and no signal can fire. Both .cov() and .var() default to ddof=1
        # so the OLS slope estimate is unbiased.
        cov = a_lag.rolling(self.beta_lookback, min_periods=self.beta_lookback).cov(b_lag)
        var = b_lag.rolling(self.beta_lookback, min_periods=self.beta_lookback).var()
        beta = cov / var.replace(0.0, np.nan)

        # Spread at t-1 using β_t. Both are functions of the same trailing
        # β-window, so this is consistent.
        spread_lag = a_lag - beta * b_lag

        # z-score uses a SEPARATE (shorter) window so the deviation from the
        # long-run mean is measured on a faster horizon than the structural
        # β fit. Empirically this matters: a single window for both produces
        # noise-on-noise. See research/pairs_zscore.md for the β-stability
        # diagnostic that motivated this separation.
        mu = spread_lag.rolling(self.z_lookback, min_periods=self.z_lookback).mean()
        sigma = spread_lag.rolling(self.z_lookback, min_periods=self.z_lookback).std()
        z = (spread_lag - mu) / sigma.replace(0.0, np.nan)

        # State machine — path-dependent because of the stop-loss memory.
        # +1 = long-spread (long A, short B), -1 = short-spread, 0 = flat.
        z_arr = z.to_numpy(dtype=float)
        state = np.zeros(len(z_arr), dtype=np.int8)
        prev = 0
        for t in range(len(z_arr)):
            zt = z_arr[t]
            if not np.isfinite(zt):
                state[t] = 0
                prev = 0
                continue

            if prev == 0:
                if zt < -self.entry_z:
                    prev = 1
                elif zt > self.entry_z:
                    prev = -1
                # else stay flat
            elif prev == 1:
                # Long spread; want z to rise toward 0.
                if zt < -self.stop_z:
                    prev = 0  # spread blew wider — cointegration likely broke
                elif zt >= -self.exit_z:
                    prev = 0  # reverted enough; take profit / flatten
                # else hold
            else:  # prev == -1
                if zt > self.stop_z or zt <= self.exit_z:
                    prev = 0
            state[t] = prev

        # Build dollar-neutral signed weights from state.
        # Each leg gets ``gross/2`` of capital; A is the "long-spread" leg.
        half = self.gross / 2.0
        w_a = pd.Series(state.astype(float) * half, index=prices.index, name=a_col)
        # Sign of beta is informative — if cov(A,B) < 0 (rare for an actual
        # cointegrated pair, but possible during regime shifts) the hedge
        # direction flips. ``np.sign(NaN) = NaN``, which would poison the
        # warm-up bars with NaN weights; substitute 0 so the warm-up region
        # is cleanly flat regardless of β availability.
        beta_sign = np.sign(np.nan_to_num(beta.to_numpy(), nan=0.0))
        w_b = pd.Series(
            -state.astype(float) * half * beta_sign,
            index=prices.index,
            name=b_col,
        )
        weights = pd.concat([w_a, w_b], axis=1)
        weights.columns = prices.columns
        return weights
