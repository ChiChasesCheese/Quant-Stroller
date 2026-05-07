"""Walk-forward OOS validation for PairsZReversion.

Acceptance discipline (per the round's task spec):
  - **Primary** validation on traditional markets only — FX (EUR-vs-GBP,
    JPY-vs-CHF, EUR-vs-CAD via the Fed H.10 dataset) and the WTI-vs-Brent
    oil pair. Crypto BTC-vs-ETH is reported as appendix robustness only.
  - At least 5 years of history per pair.
  - Walk-forward: train/test 70/30 split with fixed parameters + a
    5-fold expanding-window OOS evaluator.
  - Transaction costs: FX 2 bps/leg, oil 5 bps/leg, crypto 10 bps/leg.
    All double-sided (so 4 / 10 / 20 bps round-trip per pair-leg pair).
  - Parameter-stability: tested across z_window in {40, 60, 80, 100}
    and entry_z in {1.5, 2.0, 2.5}.
  - Regime decomposition: 2020-2021, 2022, 2023-2025.
  - Correlation: equity-curve daily returns vs SmaCrossover, BBReversion,
    and TrendFollowing on each pair's leg-A close.

Run:
    uv run python research/pairs_zreversion_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import (
    fetch_coin,
    fetch_fx,
    fetch_oil,
    slice_window,
)

from quant.alpha.pairs import RollingHedgeRatio
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_zreversion import PairsZReversion
from quant.strategy.sma_crossover import SmaCrossover

# --------------------------------------------------------------------------
# Pair specification.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class PairSpec:
    name: str
    market: str  # "fx", "oil", or "crypto"
    leg_a: str
    leg_b: str
    start: str  # YYYY-MM-DD
    cost_bps_per_leg: float


PAIRS: list[PairSpec] = [
    # ---- Traditional markets (acceptance verdict comes from these) ----
    PairSpec("EUR_GBP_fx", "fx", "EUR", "GBP", "2010-01-01", 2.0),
    PairSpec("JPY_CHF_fx", "fx", "JPY", "CHF", "2010-01-01", 2.0),
    PairSpec("EUR_CAD_fx", "fx", "EUR", "CAD", "2010-01-01", 2.0),
    PairSpec("WTI_BRENT_oil", "oil", "WTI", "BRENT", "2010-01-01", 5.0),
    # ---- Crypto cross-check (appendix only) ----
    PairSpec("BTC_ETH_crypto", "crypto", "btc", "eth", "2017-01-01", 10.0),
]


def load_pair(spec: PairSpec) -> pd.DataFrame:
    """Return a frame with columns [ts, A, B] aligned on date, dropping NaN rows."""
    if spec.market == "fx":
        a = fetch_fx(spec.leg_a)
        b = fetch_fx(spec.leg_b)
    elif spec.market == "oil":
        a = fetch_oil(spec.leg_a)
        b = fetch_oil(spec.leg_b)
    elif spec.market == "crypto":
        a = fetch_coin(spec.leg_a)
        b = fetch_coin(spec.leg_b)
    else:
        raise ValueError(f"unknown market {spec.market!r}")
    a = slice_window(a, spec.start)[["ts", "close"]].rename(columns={"close": "A"})
    b = slice_window(b, spec.start)[["ts", "close"]].rename(columns={"close": "B"})
    df = pd.merge(a, b, on="ts", how="inner").sort_values("ts").reset_index(drop=True)
    df = df.dropna(subset=["A", "B"]).reset_index(drop=True)
    return df


# --------------------------------------------------------------------------
# Spread construction + PnL.
# --------------------------------------------------------------------------


def build_spread_bars(
    pair: pd.DataFrame, formation_window: int = 120
) -> tuple[pd.DataFrame, pd.Series]:
    """Construct the synthetic bars frame whose ``close`` is exp(log-spread).

    Returns ``(bars, beta)`` where ``bars`` is the canonical OHLCV frame
    consumable by any Strategy and ``beta`` is the rolling hedge ratio
    *as fitted on data through bar t* (the strategy uses ``shift(1)``
    inside its own moments — but the spread itself uses ``β_{t-1}``
    explicitly to avoid look-ahead in the spread construction).
    """
    log_a = np.log(pair["A"].astype(float))
    log_b = np.log(pair["B"].astype(float))
    factor = RollingHedgeRatio(window=formation_window)
    bars_xy = pd.DataFrame(
        {
            "ts": pair["ts"],
            "open": pair["A"],
            "high": pair["A"],
            "low": pair["A"],
            "close": pair["A"],
            "volume": 0.0,
            "y": log_a,
            "x": log_b,
        }
    )
    beta = factor(bars_xy)
    beta_used = beta.shift(1)
    spread = log_a - beta_used * log_b
    close = np.exp(spread)
    out = pd.DataFrame(
        {
            "ts": pair["ts"],
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 0.0,
        }
    )
    return out.reset_index(drop=True), beta_used.reset_index(drop=True)


def signals_to_state(sig: tuple[pd.Series, pd.Series, pd.Series, pd.Series]) -> pd.Series:
    """(le, lx, se, sx) → tri-state {-1, 0, +1} series."""
    le, lx, se, sx = sig
    long_state = (le.astype(int).cumsum() - lx.astype(int).cumsum()).clip(0, 1)
    short_state = (se.astype(int).cumsum() - sx.astype(int).cumsum()).clip(0, 1)
    return (long_state - short_state).astype(int)


def pair_pnl(
    pair: pd.DataFrame,
    beta: pd.Series,
    state: pd.Series,
    cost_bps_per_leg: float,
) -> pd.DataFrame:
    """Compute the realised pair PnL.

    Returns a frame with ``ts`` and ``ret`` (per-bar net return). Math:

        gross_t = state_{t-1} * ( Δlog A_t  -  β_{t-1} * Δlog B_t )
        Δturnover_t = |state_t - state_{t-1}| * (1 + |β_{t-1}|)
        cost_t = Δturnover_t * cost_bps_per_leg / 10_000
        net_t = gross_t - cost_t

    The pair is treated as two unit-notional legs scaled by β. The cost
    proxy assumes both legs are crossed at the same bid/ask convention
    — a conservative approximation since bid/ask widens with size and
    illiquidity.
    """
    log_a = np.log(pair["A"].astype(float))
    log_b = np.log(pair["B"].astype(float))
    d_log_a = log_a.diff().fillna(0.0)
    d_log_b = log_b.diff().fillna(0.0)
    beta_eff = beta.fillna(0.0).reset_index(drop=True)
    state_eff = state.astype(float).reset_index(drop=True)
    state_lag = state_eff.shift(1, fill_value=0.0)

    gross = state_lag * (d_log_a - beta_eff * d_log_b)
    turnover = (state_eff - state_lag).abs() * (1.0 + beta_eff.abs())
    cost = turnover * (cost_bps_per_leg / 10_000.0)
    net = gross - cost
    return pd.DataFrame(
        {"ts": pair["ts"].reset_index(drop=True), "gross": gross, "cost": cost, "ret": net}
    )


def equity_metrics(returns: pd.Series, periods_per_year: int = 252) -> dict[str, float]:
    """Sharpe, Sortino, MaxDD, CAGR, Calmar, total return for a return series."""
    r = returns.dropna().astype(float)
    if r.empty or r.std() == 0:
        return {
            "n_bars": float(len(r)),
            "sharpe": 0.0,
            "sortino": 0.0,
            "max_drawdown": 0.0,
            "cagr": 0.0,
            "calmar": 0.0,
            "total_return": 0.0,
        }
    eq = (1.0 + r).cumprod()
    yrs = max(len(r) / periods_per_year, 1e-9)
    sharpe = float(r.mean() / r.std() * np.sqrt(periods_per_year))
    downside = r[r < 0]
    sortino = (
        float(r.mean() / downside.std() * np.sqrt(periods_per_year))
        if len(downside) > 0 and downside.std() > 0
        else 0.0
    )
    peak = eq.cummax()
    dd = (eq / peak) - 1.0
    max_dd = float(dd.min())
    cagr = float(eq.iloc[-1] ** (1 / yrs) - 1.0)
    calmar = cagr / abs(max_dd) if max_dd < 0 else 0.0
    return {
        "n_bars": float(len(r)),
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": max_dd,
        "cagr": cagr,
        "calmar": calmar,
        "total_return": float(eq.iloc[-1] - 1.0),
    }


# --------------------------------------------------------------------------
# Single-run wrapper.
# --------------------------------------------------------------------------


def run_pair(
    spec: PairSpec,
    z_window: int = 60,
    entry_z: float = 2.0,
    exit_z: float = 0.5,
    stop_z: float = 4.0,
    max_hold: int = 20,
    formation_window: int = 120,
    ar1_filter: float | None = None,
    ar1_window: int = 120,
) -> pd.DataFrame:
    pair = load_pair(spec)
    bars, beta = build_spread_bars(pair, formation_window=formation_window)
    strat = PairsZReversion(
        z_window=z_window,
        entry_z=entry_z,
        exit_z=exit_z,
        stop_z=stop_z,
        max_hold=max_hold,
        ar1_filter=ar1_filter,
        ar1_window=ar1_window,
    )
    sig = strat.signals(bars)
    assert sig.short_entries is not None and sig.short_exits is not None
    state = signals_to_state((sig.long_entries, sig.long_exits, sig.short_entries, sig.short_exits))
    pnl = pair_pnl(pair, beta, state, spec.cost_bps_per_leg)
    return pnl


# --------------------------------------------------------------------------
# Walk-forward / OOS evaluators.
# --------------------------------------------------------------------------


def split_70_30(pnl: pd.DataFrame) -> dict[str, dict[str, float]]:
    n = len(pnl)
    cut = int(n * 0.7)
    train = pnl.iloc[:cut]
    test = pnl.iloc[cut:]
    return {
        "all": equity_metrics(pnl["ret"]),
        "train(70%)": equity_metrics(train["ret"]),
        "test(30%)": equity_metrics(test["ret"]),
        "train_end_date": str(train["ts"].iloc[-1].date()) if len(train) else "n/a",
        "test_start_date": str(test["ts"].iloc[0].date()) if len(test) else "n/a",
    }  # type: ignore[return-value]


def expanding_kfold(pnl: pd.DataFrame, n_folds: int = 5) -> pd.DataFrame:
    """Expanding-window walk-forward.

    Fold ``k`` (1-indexed) trains on bars ``[0, k * n / (n_folds+1))`` and
    is evaluated on ``[k * n / (n_folds+1), (k+1) * n / (n_folds+1))``.
    Each fold reports the Sharpe over its OOS slice; the strategy
    parameters are constant across folds (no per-fold tuning), which
    is the strict form of OOS evaluation: the params chosen *ex ante*
    are assessed on bars never used in their selection.
    """
    n = len(pnl)
    chunk = n // (n_folds + 1)
    rows = []
    for k in range(1, n_folds + 1):
        train_end = k * chunk
        test_end = min((k + 1) * chunk, n)
        oos = pnl.iloc[train_end:test_end]
        if oos.empty:
            continue
        m = equity_metrics(oos["ret"])
        rows.append(
            {
                "fold": k,
                "oos_start": str(oos["ts"].iloc[0].date()),
                "oos_end": str(oos["ts"].iloc[-1].date()),
                "n_bars": len(oos),
                "sharpe": m["sharpe"],
                "max_drawdown": m["max_drawdown"],
                "total_return": m["total_return"],
            }
        )
    return pd.DataFrame(rows)


def regime_decomp(pnl: pd.DataFrame) -> pd.DataFrame:
    regimes = {
        "covid_bull_2020_2021": ("2020-01-01", "2021-12-31"),
        "rate_hike_2022": ("2022-01-01", "2022-12-31"),
        "recovery_2023_2025": ("2023-01-01", "2025-12-31"),
        "current_2026": ("2026-01-01", "2026-12-31"),
    }
    rows = []
    for name, (s, e) in regimes.items():
        sub = pnl[
            (pnl["ts"] >= pd.Timestamp(s, tz="UTC")) & (pnl["ts"] <= pd.Timestamp(e, tz="UTC"))
        ]
        if len(sub) < 30:
            continue
        m = equity_metrics(sub["ret"])
        rows.append(
            {
                "regime": name,
                "n_bars": len(sub),
                "sharpe": m["sharpe"],
                "max_drawdown": m["max_drawdown"],
                "total_return": m["total_return"],
            }
        )
    return pd.DataFrame(rows)


def param_grid(spec: PairSpec, ar1_filter: float | None = None) -> pd.DataFrame:
    """Sharpe across a grid of nearby parameters."""
    rows = []
    for zw in [40, 60, 80, 100]:
        for ez in [1.5, 2.0, 2.5]:
            pnl = run_pair(spec, z_window=zw, entry_z=ez, ar1_filter=ar1_filter)
            m = equity_metrics(pnl["ret"])
            rows.append(
                {"z_window": zw, "entry_z": ez, "sharpe": m["sharpe"], "mdd": m["max_drawdown"]}
            )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Strategy-vs-strategy correlation.
# --------------------------------------------------------------------------


def existing_strategy_returns_on_leg(pair: pd.DataFrame, leg: str = "A") -> pd.DataFrame:
    """Run a few existing single-asset strategies on the pair's leg-A close.

    Used to compute equity-curve return correlation against the new
    pairs strategy on the same calendar.
    """
    series = pair[leg].astype(float).reset_index(drop=True)
    bars = pd.DataFrame(
        {
            "ts": pair["ts"].reset_index(drop=True),
            "open": series,
            "high": series,
            "low": series,
            "close": series,
            "volume": 0.0,
        }
    )
    out = pd.DataFrame({"ts": bars["ts"]})
    log_ret = np.log(series).diff().fillna(0.0)
    for label, strat in [
        ("sma_crossover_20_50", SmaCrossover(fast=20, slow=50)),
        ("sma_crossover_10_30", SmaCrossover(fast=10, slow=30)),
        ("bb_reversion_20_200", BBReversion(bb_window=20, trend_window=200, max_hold=10)),
    ]:
        sig = strat.signals(bars)
        long_state = (
            (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum())
            .clip(0, 1)
            .astype(float)
        )
        # No costs — the correlation is what matters.
        out[label] = (long_state.shift(1, fill_value=0.0) * log_ret).reset_index(drop=True)
    return out


def correlation_matrix(spec: PairSpec, pair_pnl_df: pd.DataFrame) -> pd.DataFrame:
    pair = load_pair(spec)
    others = existing_strategy_returns_on_leg(pair, leg="A")
    df = others.merge(
        pair_pnl_df[["ts", "ret"]].rename(columns={"ret": "pairs_zreversion"}), on="ts"
    )
    df = df.dropna()
    return df.drop(columns=["ts"]).corr()


# --------------------------------------------------------------------------
# Driver.
# --------------------------------------------------------------------------


def _print(title: str, payload: object) -> None:
    print()
    print("=" * 78)
    print(title)
    print("-" * 78)
    if isinstance(payload, pd.DataFrame):
        print(payload.to_string(index=False, float_format=lambda v: f"{v: .4f}"))
    elif isinstance(payload, dict):
        for k, v in payload.items():
            print(f"  {k:<24} {v}")
    else:
        print(payload)


def run_all(specs: Iterable[PairSpec], ar1_filter: float | None = None) -> None:
    aggregate_rows = []
    pair_pnls: dict[str, pd.DataFrame] = {}

    for spec in specs:
        print()
        print("#" * 78)
        print(f"#   {spec.name}   |   market={spec.market}   |   start={spec.start}")
        print(f"#   legs:  A = {spec.leg_a}  vs  B = {spec.leg_b}")
        print(f"#   cost:  {spec.cost_bps_per_leg} bps/leg/side")
        print(f"#   ar1_filter:  {ar1_filter}")
        print("#" * 78)

        pnl = run_pair(spec, ar1_filter=ar1_filter)
        pair_pnls[spec.name] = pnl
        full_metrics = equity_metrics(pnl["ret"])
        n_years = full_metrics["n_bars"] / 252
        _print(
            f"[{spec.name}] FULL-PERIOD (default params, fixed)",
            {**full_metrics, "years": round(n_years, 2)},
        )

        _print(f"[{spec.name}] 70/30 split", split_70_30(pnl))
        _print(f"[{spec.name}] Expanding 5-fold OOS", expanding_kfold(pnl, n_folds=5))
        _print(f"[{spec.name}] Regime decomposition", regime_decomp(pnl))
        _print(f"[{spec.name}] Parameter grid", param_grid(spec, ar1_filter=ar1_filter))
        _print(f"[{spec.name}] Correlation vs existing strategies", correlation_matrix(spec, pnl))

        aggregate_rows.append(
            {
                "pair": spec.name,
                "market": spec.market,
                "n_years": round(n_years, 2),
                "sharpe": full_metrics["sharpe"],
                "sortino": full_metrics["sortino"],
                "mdd": full_metrics["max_drawdown"],
                "cagr": full_metrics["cagr"],
                "calmar": full_metrics["calmar"],
                "total_return": full_metrics["total_return"],
            }
        )

    print()
    print("#" * 78)
    print("#   AGGREGATE (default params, full sample)")
    print("#" * 78)
    print(pd.DataFrame(aggregate_rows).to_string(index=False, float_format=lambda v: f"{v: .4f}"))

    # ---- Equal-weight portfolio over traditional pairs only ---------------
    trad_names = [s.name for s in specs if s.market != "crypto"]
    if len(trad_names) >= 2:
        rets = pd.concat(
            [
                pair_pnls[n][["ts", "ret"]].rename(columns={"ret": n}).set_index("ts")
                for n in trad_names
            ],
            axis=1,
        ).fillna(0.0)
        # Equal-weight, daily-rebalanced. Volatility-equalised would be
        # more sophisticated, but equal-weight is the cleanest acceptance
        # statement: the strategy works on the unweighted average pair.
        portfolio_ret = rets.mean(axis=1)
        portfolio_eq = (1 + portfolio_ret).cumprod()
        portfolio_metrics = equity_metrics(portfolio_ret)
        print()
        print("#" * 78)
        print("#   EQUAL-WEIGHT PORTFOLIO (traditional-market pairs only)")
        print(f"#   members: {trad_names}")
        print("#" * 78)
        print(
            pd.DataFrame([portfolio_metrics]).to_string(
                index=False, float_format=lambda v: f"{v: .4f}"
            )
        )
        print()
        print("Pairwise correlation matrix (traditional pairs):")
        print(rets.corr().to_string(float_format=lambda v: f"{v: .3f}"))
        print()
        print("Portfolio regime decomposition:")
        regime_pnl = pd.DataFrame({"ts": rets.index, "ret": portfolio_ret.values})
        print(regime_decomp(regime_pnl).to_string(index=False, float_format=lambda v: f"{v: .4f}"))
        print()
        print("Portfolio expanding 5-fold OOS:")
        print(
            expanding_kfold(regime_pnl, n_folds=5).to_string(
                index=False, float_format=lambda v: f"{v: .4f}"
            )
        )
        print()
        print(f"Portfolio final equity (init=1.0): {portfolio_eq.iloc[-1]:.4f}")


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--ar1", type=float, default=None, help="AR(1) gate threshold")
    args = p.parse_args()
    run_all(PAIRS, ar1_filter=args.ar1)
