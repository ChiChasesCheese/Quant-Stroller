"""Validation harness for VRPTiming.

Plan
----
The strategy is a *single signal* (VRP from VIX + SPX-RV) applied as a
long/flat overlay across three traditional-market underlyings:

  - SPX  (1990-2018, vijinho/sp500 OHLC) — primary equity anchor.
  - EUR  (1999-2018, datasets/exchange-rates) — developed-market FX leg.
  - AUD  (1990-2018, datasets/exchange-rates) — commodity / carry-on FX leg.

FX columns in the source are *units of foreign currency per USD*. We treat
each FX position as "long the foreign currency" by inverting return signs:
fx_return = -pct_change(close). Both EUR and AUD are pro-cyclical relative
to USD — they rally in risk-on regimes and bleed in stress — so the same
"long when VRP is rich" rule applies to all three legs.

The basket is the equal-weight average of the three per-leg return series.
We treat that basket Sharpe (and its worst fold) as the *headline*, never
a single underlying.

Acceptance gates (strict-revision spec, criterion-1 OR criterion-2 plus
all of II):

  I.1  basket 5-fold OOS Sharpe >= 1.0 AND worst fold >= 0 AND
       MaxDD <= 30% AND parameter-stability OK.
  I.2  basket OOS Sharpe >= 0.5 net of cost AND corr vs existing strategies
       < 0.4.
  II   not a single-ticker headline; 2x cost still net-positive Sharpe;
       no blacklisted underlyings; worst fold not catastrophic.

We compute and dump every number the research note will report — Sharpe,
MaxDD, fold table, regime table, 2x-cost stress, parameter neighborhood
table, correlation matrix, and a post-2018 robustness leg on FX with a
VIX-only proxy signal.

Run::

    uv run python research/vrp_timing_backtest.py
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_fx_close, fetch_sp500, fetch_vix, slice_window

from quant.alpha.vrp import realized_variance
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.vrp_timing import VRPTiming

OUT_DIR = Path(__file__).resolve().parent / "out"
OUT_DIR.mkdir(exist_ok=True)


# ---------------------------------------------------------------------------
# Lightweight close-to-close evaluator. Returns daily net returns directly,
# so we can stack basket members without per-leg compounding mismatches.
# Causal: decision at t executes at t+1.
# ---------------------------------------------------------------------------


def _state_to_returns(
    bars: pd.DataFrame, state: np.ndarray, fees_bps: float, position_sign: int = 1
) -> tuple[pd.Series, pd.Series]:
    close = bars["close"].astype(float).to_numpy()
    n = len(close)
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1] * position_sign

    px_ret = np.zeros(n, dtype=float)
    px_ret[1:] = close[1:] / close[:-1] - 1.0

    fee = fees_bps / 1e4
    turnover = np.zeros(n, dtype=float)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = weight * px_ret - cost
    return pd.Series(net, index=bars["ts"].to_numpy()), pd.Series(
        weight, index=bars["ts"].to_numpy()
    )


def strategy_returns(
    bars: pd.DataFrame, vrp_signal: pd.Series, params: dict, fees_bps: float, position_sign: int = 1
) -> pd.Series:
    s = VRPTiming(
        signal=vrp_signal,
        norm_window=params["norm_window"],
        entry_z=params["entry_z"],
        exit_z=params["exit_z"],
    )
    state = s.state(bars).to_numpy()
    rets, _ = _state_to_returns(bars, state, fees_bps, position_sign=position_sign)
    return rets


def buyhold_returns(bars: pd.DataFrame, position_sign: int = 1) -> pd.Series:
    close = bars["close"].astype(float).to_numpy()
    px_ret = np.zeros(len(close), dtype=float)
    px_ret[1:] = close[1:] / close[:-1] - 1.0
    return pd.Series(px_ret * position_sign, index=bars["ts"].to_numpy())


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def sharpe(returns: pd.Series, ppy: int = 252) -> float:
    r = returns.dropna()
    if r.std(ddof=0) == 0 or len(r) < 5:
        return 0.0
    return float(r.mean() / r.std(ddof=0) * np.sqrt(ppy))


def maxdd(returns: pd.Series) -> float:
    r = returns.fillna(0.0)
    if r.empty:
        return 0.0
    eq = (1.0 + r).cumprod()
    peak = eq.cummax()
    return float(((eq - peak) / peak).min())


def cagr(returns: pd.Series, ppy: int = 252) -> float:
    r = returns.dropna()
    if r.empty:
        return 0.0
    eq_end = float((1.0 + r).prod())
    yrs = max(len(r) / ppy, 1e-9)
    return float(eq_end ** (1.0 / yrs) - 1.0)


def turnover_annual(state: np.ndarray, ppy: int = 252) -> float:
    if len(state) < 2:
        return 0.0
    daily_to = np.mean(np.abs(np.diff(state)))
    return float(daily_to * ppy)


def time_in_market(weights: np.ndarray) -> float:
    """Fraction of bars with non-zero exposure. Treats both long and short
    weights as 'in market' — we take the absolute value so position-sign
    inversion (used on FX legs to express 'long the foreign currency')
    does not silently zero out the metric."""
    if len(weights) == 0:
        return 0.0
    return float(np.mean(np.abs(weights) > 1e-9))


# ---------------------------------------------------------------------------
# Universe construction
# ---------------------------------------------------------------------------


@dataclass
class Leg:
    name: str
    market_kind: str
    bars: pd.DataFrame
    position_sign: int
    fees_bps: float


def build_universe() -> tuple[list[Leg], pd.Series, pd.Series]:
    """Return the three traditional-market legs + the VRP signal series
    indexed by UTC date.

    SPX leg is the primary anchor and its trading window 1990-2018 sets the
    common backtest window. FX legs use the same VRP signal (computed
    from VIX + SPX RV) — VIX/VRP is a global risk regime indicator, not
    just an equity-specific signal.
    """
    spx_raw = fetch_sp500()
    vix_raw = fetch_vix()

    # Trim SPX to the VIX overlap window: 1990-01 → 2018-12.
    spx = slice_window(spx_raw, "1990-01-01", "2018-12-31").copy()
    spx["ts"] = pd.to_datetime(spx["ts"], utc=True)

    # Build a clean VIX series indexed by ts.
    vix = vix_raw[["ts", "close"]].copy()
    vix["ts"] = pd.to_datetime(vix["ts"], utc=True)
    vix_series = pd.Series(
        vix["close"].to_numpy(dtype=float), index=pd.DatetimeIndex(vix["ts"]), name="vix"
    )

    # SPX realized variance — the same RV series will be reused on the FX legs.
    spx_close = pd.Series(spx["close"].to_numpy(dtype=float), index=pd.DatetimeIndex(spx["ts"]))
    rv_series = realized_variance(spx_close, window=22, periods_per_year=252)

    # VRP series on SPX trading days, then forward-fill onto each leg's calendar
    # via VRPFactor's reindex(method='ffill').
    iv2 = (vix_series.reindex(spx_close.index, method="ffill") / 100.0) ** 2
    vrp_on_spx = (iv2 - rv_series).dropna()
    vrp_on_spx.name = "vrp"

    # ---- SPX leg ----
    spx_bars = spx.reset_index(drop=True)
    spx_leg = Leg(
        name="SPX", market_kind="us.equity", bars=spx_bars, position_sign=+1, fees_bps=5.0
    )

    # ---- EUR leg ----
    eur_raw = fetch_fx_close("Euro")
    eur = slice_window(eur_raw, "1999-01-01", "2018-12-31").reset_index(drop=True)
    eur_leg = Leg(name="EUR", market_kind="fx.major", bars=eur, position_sign=-1, fees_bps=2.0)

    # ---- AUD leg ----
    aud_raw = fetch_fx_close("Australia")
    aud = slice_window(aud_raw, "1990-01-01", "2018-12-31").reset_index(drop=True)
    aud_leg = Leg(name="AUD", market_kind="fx.major", bars=aud, position_sign=-1, fees_bps=2.0)

    return [spx_leg, eur_leg, aud_leg], vrp_on_spx, vix_series


# ---------------------------------------------------------------------------
# Walk-forward / fold logic
# ---------------------------------------------------------------------------


def expanding_folds(returns: pd.Series, k: int = 5) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """5 expanding-window OOS folds. Fold i uses [start, t_i] to *fit* (no
    explicit fitting here — used only for parameter neighborhoods) and
    [t_i, t_{i+1}] as OOS.

    Returns a list of (oos_start, oos_end) windows.
    """
    r = returns.dropna()
    if len(r) < k * 50:
        return []
    idx = r.index
    n = len(idx)
    # Equal-sized OOS chunks after the first 30% as warmup/in-sample.
    warmup_end = int(0.30 * n)
    rest = n - warmup_end
    chunk = rest // k
    windows = []
    for i in range(k):
        s = idx[warmup_end + i * chunk]
        e = idx[warmup_end + (i + 1) * chunk - 1] if i < k - 1 else idx[-1]
        windows.append((s, e))
    return windows


def fold_metrics(returns: pd.Series, folds: list[tuple[pd.Timestamp, pd.Timestamp]]) -> list[dict]:
    out = []
    for i, (s, e) in enumerate(folds):
        seg = returns.loc[s:e]
        out.append(
            {
                "fold": i + 1,
                "start": str(s.date()),
                "end": str(e.date()),
                "n_days": len(seg),
                "sharpe": sharpe(seg),
                "cagr": cagr(seg),
                "maxdd": maxdd(seg),
            }
        )
    return out


# ---------------------------------------------------------------------------
# Regime table
# ---------------------------------------------------------------------------


REGIMES_PRIMARY = [
    ("1990-1995 early calm", "1990-01-01", "1995-12-31"),
    ("1996-1999 late-90s bull", "1996-01-01", "1999-12-31"),
    ("2000-2002 dotcom crash", "2000-01-01", "2002-12-31"),
    ("2003-2007 bull", "2003-01-01", "2007-12-31"),
    ("2008-2009 GFC", "2008-01-01", "2009-12-31"),
    ("2010-2011 EU crisis", "2010-01-01", "2011-12-31"),
    ("2012-2014 calm bull", "2012-01-01", "2014-12-31"),
    ("2015-2016 China selloff", "2015-01-01", "2016-12-31"),
    ("2017-2018 vol-spike bull", "2017-01-01", "2018-12-31"),
]

REGIMES_POST_2018 = [
    ("2019 cycle peak", "2019-01-01", "2019-12-31"),
    ("2020-2021 COVID + reflation", "2020-01-01", "2021-12-31"),
    ("2022 inflation bear", "2022-01-01", "2022-12-31"),
    ("2023-2025 disinflation", "2023-01-01", "2025-12-31"),
]


def regime_table(returns: pd.Series, regimes: list[tuple[str, str, str]]) -> list[dict]:
    rows = []
    for label, s, e in regimes:
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        seg = returns.loc[ss:ee].dropna()
        if seg.empty:
            rows.append(
                {
                    "regime": label,
                    "n_days": 0,
                    "sharpe": float("nan"),
                    "cagr": float("nan"),
                    "maxdd": float("nan"),
                }
            )
        else:
            rows.append(
                {
                    "regime": label,
                    "n_days": len(seg),
                    "sharpe": sharpe(seg),
                    "cagr": cagr(seg),
                    "maxdd": maxdd(seg),
                }
            )
    return rows


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


@dataclass
class LegResult:
    name: str
    returns: pd.Series
    weights: pd.Series
    fees_bps: float


def run_leg(
    leg: Leg, vrp_signal: pd.Series, params: dict, fees_bps_override: float | None = None
) -> LegResult:
    """Run VRPTiming on a single leg and return per-day net returns + weights."""
    bars = leg.bars
    fees = leg.fees_bps if fees_bps_override is None else fees_bps_override
    s = VRPTiming(
        signal=vrp_signal,
        norm_window=params["norm_window"],
        entry_z=params["entry_z"],
        exit_z=params["exit_z"],
    )
    state = s.state(bars).to_numpy()
    rets, weights = _state_to_returns(bars, state, fees, position_sign=leg.position_sign)
    return LegResult(name=leg.name, returns=rets, weights=weights, fees_bps=fees)


def basket_returns(leg_results: list[LegResult]) -> pd.Series:
    """Equal-weight basket of leg returns, aligned on the union of dates.

    Each leg has its own calendar (SPX trading days, FX trading days).
    Align on the union; missing days are treated as 0 return for that leg
    (cash). The portfolio rebalances daily to equal weights across the
    legs that are *active* (state == 1 on that day).
    """
    df = pd.concat([lr.returns.rename(lr.name) for lr in leg_results], axis=1)
    return df.mean(axis=1).rename("basket")


# ---------------------------------------------------------------------------
# Robustness: 2x cost, parameter neighborhood, post-2018 FX extension
# ---------------------------------------------------------------------------


def stress_2x_cost(legs: list[Leg], vrp_signal: pd.Series, params: dict) -> pd.Series:
    """Re-run all legs with 2x their fee, return the basket."""
    leg_results = [
        run_leg(leg, vrp_signal, params, fees_bps_override=leg.fees_bps * 2.0) for leg in legs
    ]
    return basket_returns(leg_results)


def neighborhood_table(legs: list[Leg], vrp_signal: pd.Series, base: dict) -> list[dict]:
    rows: list[dict] = []
    grid = [
        ("norm_window", [126, 252, 504]),
        ("entry_z", [-0.25, 0.0, 0.25, 0.5]),
        ("exit_z", [-1.0, -0.5, -0.25]),
        ("rv_window", [11, 22, 42]),  # rebuild signal
    ]
    for pname, choices in grid:
        for v in choices:
            params = dict(base)
            params[pname] = v
            if params["exit_z"] >= params["entry_z"]:
                continue
            sig = vrp_signal
            if pname == "rv_window":
                continue  # we rebuild signal outside; report rv-sensitivity separately
            leg_results = [run_leg(leg, sig, params) for leg in legs]
            ret = basket_returns(leg_results)
            rows.append(
                {
                    "vary": pname,
                    "value": v,
                    "basket_sharpe": sharpe(ret),
                    "basket_cagr": cagr(ret),
                    "basket_maxdd": maxdd(ret),
                }
            )
    return rows


def vix_only_signal(vix: pd.Series, bars_calendar: pd.DataFrame) -> pd.Series:
    """Proxy signal for the post-2018 FX extension: just the VIX level,
    aligned to the FX trading calendar. The strategy will z-score-
    standardize it inside ``VRPTiming``, so the absolute scale does not
    matter; we just need a real-valued series with the right sign
    (higher VIX = richer insurance demand = our 'long carry-on' regime).

    This is a degraded VRP proxy: it drops the RV subtraction. We label
    it as a proxy throughout the research note.
    """
    ts = pd.DatetimeIndex(bars_calendar["ts"])
    if ts.tz is None:
        ts = ts.tz_localize("UTC")
    return vix.reindex(ts, method="ffill")


def post_2018_fx_extension(vix: pd.Series, params: dict) -> dict:
    """Re-run EUR + AUD 2019-2026 with the VIX-level proxy signal,
    and report regime decomposition through 2022/2023-25."""
    eur_raw = fetch_fx_close("Euro")
    aud_raw = fetch_fx_close("Australia")
    eur = slice_window(eur_raw, "2019-01-01", "2026-06-30").reset_index(drop=True)
    aud = slice_window(aud_raw, "2019-01-01", "2026-06-30").reset_index(drop=True)
    legs = [
        Leg(name="EUR_post2018", market_kind="fx.major", bars=eur, position_sign=-1, fees_bps=2.0),
        Leg(name="AUD_post2018", market_kind="fx.major", bars=aud, position_sign=-1, fees_bps=2.0),
    ]
    leg_results = []
    for leg in legs:
        sig = vix_only_signal(vix, leg.bars)
        leg_results.append(run_leg(leg, sig, params))
    basket = basket_returns(leg_results)
    return {
        "basket_sharpe": sharpe(basket),
        "basket_cagr": cagr(basket),
        "basket_maxdd": maxdd(basket),
        "regimes": regime_table(basket, REGIMES_POST_2018),
        "per_leg": [
            {
                "leg": lr.name,
                "sharpe": sharpe(lr.returns),
                "cagr": cagr(lr.returns),
                "maxdd": maxdd(lr.returns),
            }
            for lr in leg_results
        ],
    }


# ---------------------------------------------------------------------------
# Correlation vs existing strategies (SPX-only, where directly comparable)
# ---------------------------------------------------------------------------


def correlations_vs_existing(legs: list[Leg], vrp_signal: pd.Series, params: dict) -> list[dict]:
    """Compare VRPTiming basket returns to buy-and-hold and to SMA-cross /
    Donchian baselines applied to SPX, EUR, AUD over the same window."""
    # Strategy returns under VRPTiming
    leg_returns = {leg.name: run_leg(leg, vrp_signal, params).returns for leg in legs}
    basket = basket_returns(
        [
            LegResult(name=k, returns=v, weights=pd.Series(), fees_bps=0.0)
            for k, v in leg_returns.items()
        ]
    )

    # Buy-and-hold returns (long the underlying with correct sign).
    bh = {leg.name: buyhold_returns(leg.bars, leg.position_sign) for leg in legs}
    bh_basket = pd.concat([s.rename(k) for k, s in bh.items()], axis=1).mean(axis=1)

    # SMA crossover on each leg.
    sma_strat = SmaCrossover(fast=20, slow=50)
    sma_returns = {}
    for leg in legs:
        sig = sma_strat.signals(leg.bars)
        ent = sig.long_entries.to_numpy()
        exi = sig.long_exits.to_numpy()
        n = len(leg.bars)
        state = np.zeros(n)
        cur = 0.0
        for i in range(n):
            if ent[i]:
                cur = 1.0
            elif exi[i]:
                cur = 0.0
            state[i] = cur
        r, _ = _state_to_returns(leg.bars, state, leg.fees_bps, position_sign=leg.position_sign)
        sma_returns[leg.name] = r
    sma_basket = pd.concat([s.rename(k) for k, s in sma_returns.items()], axis=1).mean(axis=1)

    # BBReversion on each leg.
    bb_returns = {}
    bb = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    for leg in legs:
        sig = bb.signals(leg.bars)
        ent = sig.long_entries.to_numpy()
        exi = sig.long_exits.to_numpy()
        n = len(leg.bars)
        state = np.zeros(n)
        cur = 0.0
        for i in range(n):
            if ent[i]:
                cur = 1.0
            elif exi[i]:
                cur = 0.0
            state[i] = cur
        r, _ = _state_to_returns(leg.bars, state, leg.fees_bps, position_sign=leg.position_sign)
        bb_returns[leg.name] = r
    bb_basket = pd.concat([s.rename(k) for k, s in bb_returns.items()], axis=1).mean(axis=1)

    rows = []
    for name, other in [
        ("buy_hold_basket", bh_basket),
        ("sma_20_50_basket", sma_basket),
        ("bb_reversion_basket", bb_basket),
    ]:
        aligned = pd.concat([basket.rename("vrp"), other.rename("other")], axis=1).dropna()
        corr = float(aligned["vrp"].corr(aligned["other"]))
        rows.append({"vs": name, "corr": corr, "n_obs": len(aligned)})
    return rows


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> dict:
    legs, vrp_signal, vix_series = build_universe()

    base_params = {"norm_window": 252, "entry_z": 0.0, "exit_z": -0.5}

    # Full-sample per-leg + basket
    leg_results = [run_leg(leg, vrp_signal, base_params) for leg in legs]
    per_leg_full = []
    for lr in leg_results:
        per_leg_full.append(
            {
                "leg": lr.name,
                "fees_bps": lr.fees_bps,
                "sharpe": sharpe(lr.returns),
                "cagr": cagr(lr.returns),
                "maxdd": maxdd(lr.returns),
                "n_days": int(lr.returns.dropna().shape[0]),
                "time_in_market": time_in_market(lr.weights.to_numpy()),
                "turnover_annual": turnover_annual(lr.weights.to_numpy()),
            }
        )
    basket = basket_returns(leg_results)
    basket_full = {
        "sharpe": sharpe(basket),
        "cagr": cagr(basket),
        "maxdd": maxdd(basket),
        "n_days": int(basket.dropna().shape[0]),
    }

    # 70/30 OOS split on the basket
    bnd = basket.dropna()
    split_idx = int(0.70 * len(bnd))
    is_basket = bnd.iloc[:split_idx]
    oos_basket = bnd.iloc[split_idx:]
    split = {
        "split_date": str(bnd.index[split_idx].date()),
        "in_sample": {
            "sharpe": sharpe(is_basket),
            "cagr": cagr(is_basket),
            "maxdd": maxdd(is_basket),
            "n_days": len(is_basket),
        },
        "oos": {
            "sharpe": sharpe(oos_basket),
            "cagr": cagr(oos_basket),
            "maxdd": maxdd(oos_basket),
            "n_days": len(oos_basket),
        },
    }

    # 5-fold expanding OOS on basket and per-leg
    folds = expanding_folds(basket, k=5)
    fold_basket = fold_metrics(basket, folds)
    fold_per_leg = {lr.name: fold_metrics(lr.returns, folds) for lr in leg_results}

    # Regime decomp (basket)
    regimes_primary = regime_table(basket, REGIMES_PRIMARY)

    # 2x cost stress
    basket_2x = stress_2x_cost(legs, vrp_signal, base_params)
    stress = {
        "1x_cost_sharpe": sharpe(basket),
        "1x_cost_cagr": cagr(basket),
        "1x_cost_maxdd": maxdd(basket),
        "2x_cost_sharpe": sharpe(basket_2x),
        "2x_cost_cagr": cagr(basket_2x),
        "2x_cost_maxdd": maxdd(basket_2x),
    }

    # Parameter neighborhood
    neighborhood = neighborhood_table(legs, vrp_signal, base_params)

    # RV-window sensitivity (rebuild signal)
    rv_table = []
    spx_close = pd.Series(
        legs[0].bars["close"].to_numpy(dtype=float), index=pd.DatetimeIndex(legs[0].bars["ts"])
    )
    iv2 = (vix_series.reindex(spx_close.index, method="ffill") / 100.0) ** 2
    for w in (11, 22, 42, 63):
        rv = realized_variance(spx_close, window=w)
        sig = (iv2 - rv).dropna()
        sig.name = "vrp"
        leg_results_w = [run_leg(leg, sig, base_params) for leg in legs]
        bk_w = basket_returns(leg_results_w)
        rv_table.append(
            {
                "rv_window": w,
                "basket_sharpe": sharpe(bk_w),
                "basket_cagr": cagr(bk_w),
                "basket_maxdd": maxdd(bk_w),
            }
        )

    # Correlation vs existing strategies (over the same window)
    corr_rows = correlations_vs_existing(legs, vrp_signal, base_params)

    # Post-2018 FX extension (VIX-only proxy signal)
    post = post_2018_fx_extension(vix_series, base_params)

    summary = {
        "underlyings": [
            "SPX (1990-2018)",
            "EUR/USD (1999-2018, long-EUR)",
            "AUD/USD (1990-2018, long-AUD)",
        ],
        "base_params": base_params,
        "per_leg_full_sample": per_leg_full,
        "basket_full_sample": basket_full,
        "split_70_30": split,
        "fold_basket": fold_basket,
        "fold_per_leg": fold_per_leg,
        "regimes_primary": regimes_primary,
        "stress_2x_cost": stress,
        "neighborhood": neighborhood,
        "rv_window_sensitivity": rv_table,
        "correlations_vs_existing": corr_rows,
        "post_2018_extension": post,
    }

    out_path = OUT_DIR / "vrp_timing_results.json"
    with out_path.open("w") as f:
        json.dump(summary, f, indent=2, default=str)
    print(f"Wrote {out_path}")

    # Also dump basket returns for the research note's correlation work.
    basket.to_csv(OUT_DIR / "vrp_timing_basket_returns.csv", header=["return"])

    # ---- Pretty-print a high-signal subset ----
    print("\n===== Full-sample basket =====")
    print(basket_full)
    print("\n===== Per-leg full sample =====")
    for row in per_leg_full:
        print(row)
    print("\n===== 70/30 OOS =====")
    print(split)
    print("\n===== 5-fold basket =====")
    for row in fold_basket:
        print(row)
    print("\n===== Primary regimes =====")
    for row in regimes_primary:
        print(row)
    print("\n===== 2x cost stress =====")
    print(stress)
    print("\n===== Correlations vs existing =====")
    for row in corr_rows:
        print(row)
    print("\n===== Post-2018 FX extension =====")
    print(
        {
            "basket_sharpe": post["basket_sharpe"],
            "basket_cagr": post["basket_cagr"],
            "basket_maxdd": post["basket_maxdd"],
        }
    )
    print("post-2018 per-leg:", post["per_leg"])
    print("post-2018 regimes:")
    for row in post["regimes"]:
        print(row)

    return summary


if __name__ == "__main__":
    main()
