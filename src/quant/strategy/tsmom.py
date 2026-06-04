"""Time-Series Momentum (TSMOM) — Moskowitz, Ooi, Pedersen (2012).

Economic thesis
---------------
The defining empirical claim of "Time Series Momentum" (Moskowitz, Ooi &
Pedersen, *Journal of Financial Economics*, 2012) is that an asset's own
past 1-12 month excess return predicts its future return *independently
of any cross-sectional ranking*. They document this across 58 futures
contracts (equities, bonds, currencies, commodities), 1985-2009, with
a t-statistic on the pooled regression exceeding 10. Asness, Moskowitz
& Pedersen (2013) extend the finding across four centuries of data and
all liquid asset classes.

TSMOM is the canonical "managed-futures / CTA" alpha source: AQR's
Style Premia Trend, MAN AHL's flagship, Winton Futures all run a
TSMOM core. Its key behavioural property is **crisis alpha**: in
sustained down-trends (2008, 2022), the time-series signal flips
short well before the asset bottoms, generating positive returns
exactly when long-only stock / bond portfolios bleed. The 2022 stocks-
and-bonds-down-together regime was a textbook case — CTA replicators
returned +20% to +30% while the 60/40 was -18%.

Why this is *not* a duplicate of any existing strategy here
-----------------------------------------------------------
The repository already ships ten portfolio strategies plus three
single-asset ones. None implement the original Moskowitz formulation,
and each existing strategy violates *at least one* of TSMOM's three
defining choices:

  - **Per-asset, time-series signal — not cross-sectional rank.** TSMOM
    decides each asset's exposure from that asset's own past return;
    it never compares assets to each other. cs_momentum, dual_momentum,
    momentum_tilted_rp, topk_momentum_rp all use cross-sectional
    ranking — they pick winners *relative* to losers in the same
    universe. dual_momentum's absolute-momentum gate is the closest,
    but it bundles all selected assets into a single all-in bet
    against a safe asset; it has no per-asset sizing or per-asset
    standalone gate.

  - **Signal = sign of trailing return, not Donchian breakout.** TSMOM
    flips on whenever the 12-month cumulative return is positive,
    independently of recent local highs/lows. trend_following uses
    Donchian channel breakouts (event-triggered) which respond to
    *new highs*, not to *total return over a horizon*. The two have
    very different turnover profiles and correlation structures.

  - **Inverse-vol position sizing targeted to a portfolio-vol budget.**
    risk_parity, universal_rp, momentum_tilted_rp use inverse-vol, but
    they always size all assets simultaneously into a basket. TSMOM
    sizes each asset *only when its signal is on*; flipped-off assets
    contribute zero, freeing budget for the surviving longs. Realised
    portfolio vol therefore swings between zero (everything off in a
    crash) and the target (all on in a calm bull) — a very different
    return distribution from a continuously-deployed risk-parity book.

Signal construction
-------------------
At each bar t, for each asset i:

  1. Trailing total return over the past ``lookback`` bars, computed
     **causally** with a one-bar shift:

         R_i,t = close_i,t-1 / close_i,t-lookback-1 - 1

     If ``skip`` > 0 we drop the most recent ``skip`` bars from the
     end of the lookback window — the standard "12-1" momentum convention
     that excludes the short-horizon mean-reversion zone (Jegadeesh-Titman
     1993, Asness 1994):

         R_i,t = close_i,t-skip-1 / close_i,t-lookback-1 - 1

  2. Signal: long-only TSMOM flips on when R_i,t > 0, off when R_i,t ≤ 0.

         s_i,t = 1{R_i,t > 0}

     The long-short variant emits -1 for shorts; this implementation
     stays long-only because (a) the project's PortfolioStrategy
     ABC documents long-only execution, (b) crisis alpha can still be
     captured by going to cash, and (c) long-only avoids the asymmetric
     borrow / short-rebate complications of equity / ETF shorts.

  3. Inverse-vol scaling. Estimate per-asset volatility from a rolling
     stdev of daily returns over ``vol_window`` bars, annualise, and
     scale each asset's weight to contribute equal risk:

         sigma_i,t = stdev_{vol_window}(returns_i,t-1) * sqrt(periods_per_year)
         raw_w_i,t = s_i,t * (target_vol / sigma_i,t)

  4. Gross-exposure cap. The raw weights can sum above 1 in calm regimes
     when most assets have on-signals and low vol — that would imply
     leverage which a spot-only portfolio cannot use. We rescale the
     entire row so that ``sum_i raw_w_i ≤ 1``:

         w_i,t = raw_w_i,t / max(1, sum_j raw_w_j,t)

     The cap is intentionally *one-sided*: when the row already sums to
     ≤ 1 (because some assets are off, or all are very volatile), we
     leave the rest as cash. This is exactly the TSMOM behaviour that
     makes 2022 work — when every signal flips off, the entire
     portfolio is cash.

  5. Rebalance cadence. Original TSMOM rebalances monthly; we expose
     ``rebalance_days`` (default 21 trading days ≈ 1 month) and ffill
     between rebalances. Daily rebalancing is also valid but adds 4x
     turnover for marginal Sharpe gain on a 12-month-lookback signal.

Multi-horizon ensemble (optional)
---------------------------------
The original paper reports that ensemble-averaging signals across
1-, 3-, and 12-month lookbacks improves Sharpe by ~10-20% vs any single
horizon, because the signals are noisily correlated and combining them
removes idiosyncratic look-back risk. Pass ``ensemble_lookbacks=
(21, 63, 252)`` to enable; the signal becomes the *mean* of per-horizon
binary signals (so 0, 1/3, 2/3, or 1 — a continuous "conviction" weight).

Defaults and provenance
-----------------------
- ``lookback_days = 252`` — original 12-month TSMOM (Moskowitz 2012)
- ``skip_days = 21`` — Jegadeesh-Titman 12-1 (avoid short-horizon reversal)
- ``vol_window = 60`` — 3-month vol window (industry standard, AQR uses 60)
- ``target_vol = 0.15`` — 15% annualised, standard CTA budget
- ``rebalance_days = 21`` — 1 month
- ``periods_per_year = 252`` — trading days
- ``ensemble_lookbacks = None`` — single-horizon by default

None of these are tuned to the validation universe. They are the
literature-standard values, which is the whole point of TSMOM — it
isn't a strategy you optimise, it's a baseline that should work out of
the box on any asset class with persistent trends. We verify parameter
stability via the walk-forward grid in ``research/tsmom_backtest.py``.

Causality audit
---------------
Every rolling statistic is ``.shift(1)``-ed before being used to set
weights at bar t, and the ``PortfolioEngine`` additionally shifts the
returned weight DataFrame by 1 bar at execution time. Combined: a
signal computed from data ending at close-of-t is acted on at the
close of t+1. There is no look-ahead at any layer.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


def _binary_tsmom_signal(close: pd.DataFrame, lookback: int, skip: int) -> pd.DataFrame:
    """1 if the trailing (lookback - skip)-bar excess return is positive, else 0.

    Causally shifted by ``skip + 1`` bars: at bar t we compare close_{t-skip-1}
    to close_{t-lookback-1}, never touching close_{t}.
    """
    if skip < 0 or lookback <= skip:
        raise ValueError(f"need 0 <= skip < lookback, got skip={skip}, lookback={lookback}")
    ref = close.shift(skip + 1)
    base = close.shift(lookback + 1)
    ratio = ref / base
    sig = (ratio > 1.0).astype(float)
    # If either reference price is missing we have no signal — keep NaN so the
    # weight stays at zero rather than producing a spurious "0 = no entry".
    sig = sig.where(ratio.notna(), other=np.nan)
    return sig


class TimeSeriesMomentum(PortfolioStrategy):
    """Per-asset signed-return signal, inverse-vol sized to a portfolio-vol budget.

    Args:
        lookback_days: trailing-return horizon for the primary signal. Default
            252 ≈ 12 months (Moskowitz 2012).
        skip_days: bars dropped from the recent end of the lookback to avoid
            the short-horizon reversal zone. Default 21 ≈ 1 month
            (Jegadeesh-Titman 1993 "12-1" convention). 0 disables the skip.
        vol_window: rolling daily-return stdev window for inverse-vol sizing.
            60 = 3 months (AQR / Man AHL standard).
        target_vol: per-asset annualised volatility target. Each on-signal
            asset is sized to contribute roughly this much vol; combined with
            the gross-exposure cap the portfolio realises a lower number.
            0.15 = 15% ann is a typical CTA per-position budget.
        rebalance_days: bars between weight updates. 21 ≈ monthly. Set to 1
            for daily rebalancing (more turnover, marginal alpha gain).
        periods_per_year: annualisation factor. 252 for equity / FX trading
            days, 365 for crypto's 24/7 calendar.
        max_gross_exposure: cap on row sum of raw weights. Default 1.0 means
            no leverage. The cap only ever *shrinks* — when the row already
            sums to less than the cap, the remainder is cash.
        ensemble_lookbacks: optional sequence of lookback windows (in bars)
            to average over. When provided, the binary signal becomes the
            mean of per-horizon binary signals — e.g. ``(21, 63, 252)`` for
            the Moskowitz 1+3+12-month ensemble. ``skip_days`` applies to
            each horizon. ``None`` disables the ensemble and uses the single
            ``lookback_days`` horizon.
        assets: optional whitelist of columns to consider. Defaults to all
            columns in the close panel.
    """

    name = "tsmom"

    def __init__(
        self,
        lookback_days: int = 252,
        skip_days: int = 21,
        vol_window: int = 60,
        target_vol: float = 0.15,
        rebalance_days: int = 21,
        periods_per_year: int = 252,
        max_gross_exposure: float = 1.0,
        ensemble_lookbacks: Sequence[int] | None = None,
        assets: list[str] | None = None,
    ) -> None:
        if lookback_days <= skip_days:
            raise ValueError(f"lookback_days ({lookback_days}) must be > skip_days ({skip_days})")
        if skip_days < 0:
            raise ValueError(f"skip_days must be >= 0, got {skip_days}")
        if vol_window < 10:
            raise ValueError(f"vol_window must be >= 10, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        if max_gross_exposure <= 0:
            raise ValueError(f"max_gross_exposure must be > 0, got {max_gross_exposure}")
        if ensemble_lookbacks is not None:
            lb_list = list(ensemble_lookbacks)
            if not lb_list:
                raise ValueError("ensemble_lookbacks must be non-empty when provided")
            for lb in lb_list:
                if lb <= skip_days:
                    raise ValueError(
                        f"every ensemble lookback must be > skip_days ({skip_days}); got {lb}"
                    )
            self.ensemble_lookbacks: tuple[int, ...] | None = tuple(int(x) for x in lb_list)
        else:
            self.ensemble_lookbacks = None

        self.lookback_days = int(lookback_days)
        self.skip_days = int(skip_days)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.rebalance_days = int(rebalance_days)
        self.periods_per_year = int(periods_per_year)
        self.max_gross_exposure = float(max_gross_exposure)
        self.assets = assets

        tag = (
            f"ens{'-'.join(str(x) for x in self.ensemble_lookbacks)}"
            if self.ensemble_lookbacks is not None
            else f"lb{self.lookback_days}_sk{self.skip_days}"
        )
        self.name = f"tsmom_{tag}_vw{self.vol_window}_tv{self.target_vol:g}_rb{self.rebalance_days}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        sub = close[cols].astype(float)

        # ---- Signal: per-asset binary momentum, or ensemble mean ----
        if self.ensemble_lookbacks is None:
            signal = _binary_tsmom_signal(sub, self.lookback_days, self.skip_days)
        else:
            parts = [
                _binary_tsmom_signal(sub, lb, self.skip_days) for lb in self.ensemble_lookbacks
            ]
            # Mean across horizons. NaN-propagation: ignore horizons whose
            # lookback exceeds the available history at this bar, so the
            # earliest valid signal comes from the shortest horizon.
            signal = sum(p.fillna(0.0) for p in parts) / float(len(parts))
            # Mask the whole bar to NaN if *no* horizon has a valid signal yet.
            any_valid = parts[0].notna()
            for p in parts[1:]:
                any_valid = any_valid | p.notna()
            signal = signal.where(any_valid, other=np.nan)

        # ---- Inverse-vol sizing (causal: returns ending at t-1) ----
        rets = sub.pct_change()
        vol = rets.rolling(self.vol_window, min_periods=self.vol_window).std().shift(1) * np.sqrt(
            self.periods_per_year
        )
        inv_vol = self.target_vol / vol.replace(0.0, np.nan)

        # ---- Raw weights = signal * inv_vol_scale ----
        raw_w = (signal.fillna(0.0) * inv_vol).fillna(0.0)

        # ---- Gross-exposure cap (one-sided shrink to <= cap) ----
        row_sum = raw_w.sum(axis=1)
        scale = (self.max_gross_exposure / row_sum.where(row_sum > 0.0)).clip(upper=1.0)
        scale = scale.fillna(1.0)
        w = raw_w.multiply(scale, axis=0)

        # ---- Rebalance cadence ----
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # ---- Shape alignment back to caller's full panel ----
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)

        return w
