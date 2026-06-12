"""Validation harness for TSMomentum.

Runs the strategy on SPY + EUR/USD + USD/JPY (primary, traditional markets)
with BTC + GBP/USD as robustness cross-checks. Reports full-sample,
70/30 train/test, 5-fold expanding walk-forward, parameter grid, regime
breakdown, and correlation against the repo's existing trend strategies.

The harness consumes ``TSMomentum.compute_position`` directly so the
per-bar vol-scaled magnitude survives into the equity curve. The ``Signal``
interface drops the position size; using it instead would understate the
strategy's economic content.

Reproduce
---------
    uv run python research/tsmom_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))

from data_loader import fetch_coin, fetch_fx, fetch_spy, slice_window  # noqa: E402

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from quant.strategy.tsmom import TSMomentum  # noqa: E402


@dataclass
class MarketSpec:
    """One symbol's data + backtest configuration."""

    name: str
    bars: pd.DataFrame
    fees_bps: float  # per-side trading cost (10000 = 100%)
    periods_per_year: int


# ---------------------------------------------------------------------------
#                               Loaders
# ---------------------------------------------------------------------------


def load_universe(start: str = "2010-01-01", end: str = "2026-04-30") -> dict[str, MarketSpec]:
    """Build the validation universe.

    Primary (traditional): SPY, EUR/USD, USD/JPY.
    Robustness: BTC (crypto), GBP/USD (extra FX leg).
    """
    out: dict[str, MarketSpec] = {}

    # fees_bps below is per-side. The brief specifies round-trip costs of
    # US=5, FX=2, crypto=10 bps; per-side is half each (a full reversal
    # buys + sells, generating 2 units of turnover at the per-side rate).
    spy = slice_window(fetch_spy(), start, end)
    out["SPY"] = MarketSpec("SPY", spy, fees_bps=2.5, periods_per_year=252)

    eurusd = slice_window(fetch_fx("EURUSD"), start, end)
    out["EURUSD"] = MarketSpec("EURUSD", eurusd, fees_bps=1.0, periods_per_year=252)

    usdjpy = slice_window(fetch_fx("USDJPY"), start, end)
    out["USDJPY"] = MarketSpec("USDJPY", usdjpy, fees_bps=1.0, periods_per_year=252)

    gbpusd = slice_window(fetch_fx("GBPUSD"), start, end)
    out["GBPUSD"] = MarketSpec("GBPUSD", gbpusd, fees_bps=1.0, periods_per_year=252)

    btc = slice_window(fetch_coin("btc"), start, end)
    out["BTC"] = MarketSpec("BTC", btc, fees_bps=5.0, periods_per_year=365)

    return out


# ---------------------------------------------------------------------------
#                          Position-driven backtest
# ---------------------------------------------------------------------------


def positions_to_equity(
    bars: pd.DataFrame,
    position: pd.Series,
    fees_bps: float,
    init_equity: float = 1.0,
) -> pd.Series:
    """Compound a sized long/short position into an equity curve.

    Convention: position decided at end of bar t executes at close of t+1
    (one-bar lag). PnL between bars t and t+1 = position[t] * ret[t+1].
    Fees are a constant ``fees_bps / 10_000`` per unit of L1 turnover.

    Args:
        bars: DataFrame with ``ts`` and ``close``.
        position: desired position vector aligned with ``bars`` index, in
            units of *fraction of equity*. -1.0 = full short, +1.0 = full long.
        fees_bps: round-trip basis points. ``fees_bps = 5`` means each
            unit of position change (e.g. flip from -1 to +1 = 2 units of
            turnover) costs 10 bps.
        init_equity: starting equity (cosmetic).

    Returns:
        Equity Series indexed by ``ts`` (post-warmup zeros stripped).
    """
    close = bars["close"].astype(float).reset_index(drop=True)
    pos = position.reset_index(drop=True).astype(float)
    # Execution lag: today's position decided at t executes at t+1.
    pos_exec = pos.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    gross_ret = pos_exec * rets

    # L1 turnover at bar t = |pos_exec[t] - pos_exec[t-1]| .
    turnover = pos_exec.diff().abs().fillna(pos_exec.abs())
    cost = turnover * (fees_bps / 10_000.0)

    net_ret = gross_ret - cost
    equity = (1.0 + net_ret).cumprod() * init_equity
    equity.index = pd.to_datetime(bars["ts"].values, utc=True)
    return equity


def run_full_sample(
    spec: MarketSpec, strat: TSMomentum, init_equity: float = 1.0
) -> dict[str, float]:
    pos = strat.compute_position(spec.bars)
    eq = positions_to_equity(spec.bars, pos, spec.fees_bps, init_equity=init_equity)
    res = compute_metrics(eq, periods_per_year=spec.periods_per_year)
    return res.summary()


# ---------------------------------------------------------------------------
#                          Walk-forward evaluation
# ---------------------------------------------------------------------------


def train_test_split(
    spec: MarketSpec, strat: TSMomentum, train_frac: float = 0.7
) -> dict[str, dict[str, float]]:
    """70/30 split. TSMOM has no parameters to fit *on training* — we just
    cut the equity curve at the split point and report metrics on each
    half. (The brief asks for an OOS Sharpe; for an unfit signal the OOS
    half is the holdout regardless.)
    """
    bars = spec.bars
    n = len(bars)
    cut = int(n * train_frac)
    pos = strat.compute_position(bars)

    train_bars = bars.iloc[:cut].reset_index(drop=True)
    train_pos = pos.iloc[:cut].reset_index(drop=True)
    test_bars = bars.iloc[cut:].reset_index(drop=True)
    test_pos = pos.iloc[cut:].reset_index(drop=True)

    train_eq = positions_to_equity(train_bars, train_pos, spec.fees_bps)
    test_eq = positions_to_equity(test_bars, test_pos, spec.fees_bps)
    return {
        "train": compute_metrics(train_eq, periods_per_year=spec.periods_per_year).summary(),
        "test": compute_metrics(test_eq, periods_per_year=spec.periods_per_year).summary(),
    }


def expanding_walk_forward(spec: MarketSpec, strat: TSMomentum, n_folds: int = 5) -> pd.DataFrame:
    """Expanding-window walk-forward: split the *test* portion of the
    series into ``n_folds`` contiguous OOS folds. The strategy is
    parameter-free in this design, so we simply report per-fold metrics
    on each contiguous slice — analogous to walk-forward with no inner
    refit.
    """
    bars = spec.bars
    n = len(bars)
    # Reserve the first 30% as warmup so the rolling stats are mature
    # going into fold 1. The remaining 70% is split into ``n_folds``.
    warmup = int(n * 0.30)
    pos = strat.compute_position(bars)
    fold_size = (n - warmup) // n_folds
    rows: list[dict[str, float | str]] = []
    for k in range(n_folds):
        lo = warmup + k * fold_size
        hi = warmup + (k + 1) * fold_size if k < n_folds - 1 else n
        seg_bars = bars.iloc[lo:hi].reset_index(drop=True)
        seg_pos = pos.iloc[lo:hi].reset_index(drop=True)
        eq = positions_to_equity(seg_bars, seg_pos, spec.fees_bps)
        m = compute_metrics(eq, periods_per_year=spec.periods_per_year)
        rows.append(
            {
                "fold": k + 1,
                "start": str(seg_bars["ts"].iloc[0].date()) if len(seg_bars) else "",
                "end": str(seg_bars["ts"].iloc[-1].date()) if len(seg_bars) else "",
                "sharpe": m.sharpe,
                "max_dd": m.max_drawdown,
                "cagr": m.cagr,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
#                          Param grid & robustness
# ---------------------------------------------------------------------------


def param_grid(
    spec: MarketSpec,
    lookbacks: tuple[int, ...] = (63, 126, 189, 252, 315),
    vol_windows: tuple[int, ...] = (30, 60, 90),
    target_vol: float = 0.15,
    allow_short: bool = True,
) -> pd.DataFrame:
    rows = []
    for lb in lookbacks:
        for vw in vol_windows:
            strat = TSMomentum(
                lookback=lb,
                vol_window=vw,
                target_vol=target_vol,
                allow_short=allow_short,
                periods_per_year=spec.periods_per_year,
            )
            pos = strat.compute_position(spec.bars)
            eq = positions_to_equity(spec.bars, pos, spec.fees_bps)
            m = compute_metrics(eq, periods_per_year=spec.periods_per_year)
            rows.append(
                {
                    "lookback": lb,
                    "vol_window": vw,
                    "sharpe": m.sharpe,
                    "max_dd": m.max_drawdown,
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
#                          Regime breakdown
# ---------------------------------------------------------------------------

REGIMES = {
    "2011 euro crisis": ("2011-01-01", "2012-12-31"),
    "2013-2014 risk-on": ("2013-01-01", "2014-12-31"),
    "2015-2016 China/oil": ("2015-01-01", "2016-12-31"),
    "2017-2018 vol spike": ("2017-01-01", "2018-12-31"),
    "2019 calm bull": ("2019-01-01", "2019-12-31"),
    "2020 covid + recovery": ("2020-01-01", "2020-12-31"),
    "2021 melt-up": ("2021-01-01", "2021-12-31"),
    "2022 hike bear": ("2022-01-01", "2022-12-31"),
    "2023 disinflation": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025-2026 cycle high": ("2025-01-01", "2026-12-31"),
}


def regime_breakdown(spec: MarketSpec, strat: TSMomentum) -> pd.DataFrame:
    pos = strat.compute_position(spec.bars)
    bars_idx = pd.to_datetime(spec.bars["ts"].values, utc=True)
    rows = []
    for regime, (lo, hi) in REGIMES.items():
        mask = (bars_idx >= pd.Timestamp(lo, tz="UTC")) & (bars_idx <= pd.Timestamp(hi, tz="UTC"))
        if not mask.any():
            continue
        seg_bars = spec.bars.loc[mask].reset_index(drop=True)
        seg_pos = pos.loc[mask].reset_index(drop=True)
        if len(seg_bars) < 5:
            continue
        eq = positions_to_equity(seg_bars, seg_pos, spec.fees_bps)
        m = compute_metrics(eq, periods_per_year=spec.periods_per_year)
        rows.append(
            {
                "regime": regime,
                "sharpe": m.sharpe,
                "tot_return": m.total_return,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
#                          Correlation against existing strategies
# ---------------------------------------------------------------------------


def strategy_to_equity(spec: MarketSpec, strat_obj) -> pd.Series:  # type: ignore[no-untyped-def]
    """Run a Signal-based Strategy long-only and return an equity curve."""
    sig = strat_obj.signals(spec.bars)
    close = spec.bars["close"].astype(float).reset_index(drop=True)
    state = (
        pd.Series(np.nan, index=close.index, dtype=float)
        .mask(sig.long_entries.reset_index(drop=True), 1.0)
        .mask(sig.long_exits.reset_index(drop=True), 0.0)
        .ffill()
        .fillna(0.0)
    )
    eq = positions_to_equity(spec.bars, state, spec.fees_bps)
    return eq


def buyhold_equity(spec: MarketSpec) -> pd.Series:
    close = spec.bars["close"].astype(float).reset_index(drop=True)
    rets = close.pct_change().fillna(0.0)
    eq = (1.0 + rets).cumprod()
    eq.index = pd.to_datetime(spec.bars["ts"].values, utc=True)
    return eq


def correlation_matrix(spec: MarketSpec, tsmom_strat: TSMomentum) -> pd.DataFrame:
    """Daily-return correlation matrix between TSMOM and existing
    strategies on the same instrument. Trend strategies the repo already
    ships: SMA crossover, Donchian trend-following. Plus buy-and-hold
    as a passive baseline."""
    tsmom_pos = tsmom_strat.compute_position(spec.bars)
    tsmom_eq = positions_to_equity(spec.bars, tsmom_pos, spec.fees_bps)
    sma_eq = strategy_to_equity(spec, SmaCrossover(fast=20, slow=50))

    # Donchian's TrendFollowing is a PortfolioStrategy. We adapt it to a
    # single-asset close panel.
    tf = TrendFollowing(entry_lookback=20, exit_lookback=10, regime_filter=True)
    close_panel = pd.DataFrame({spec.name: spec.bars["close"].values})
    close_panel.index = pd.to_datetime(spec.bars["ts"].values, utc=True)
    weights = tf.target_weights(close_panel)
    # Pad bars frame for execution helper
    don_pos = pd.Series(weights[spec.name].values, index=close_panel.index)
    don_eq = positions_to_equity(spec.bars, don_pos, spec.fees_bps)

    bh_eq = buyhold_equity(spec)

    curves = pd.DataFrame(
        {
            "TSMomentum": tsmom_eq,
            "SmaCrossover": sma_eq,
            "Donchian": don_eq,
            "BuyHold": bh_eq,
        }
    )
    rets = curves.pct_change().fillna(0.0)
    return rets.corr()


# ---------------------------------------------------------------------------
#                                  Main
# ---------------------------------------------------------------------------


def basket_equity(
    specs: list[MarketSpec],
    strat_factory,  # type: ignore[no-untyped-def]
) -> pd.Series:
    """Equal-weight basket of per-asset TSMOM positions on a common date grid.

    This is the construction Moskowitz et al. (2012) and Hurst et al. (2017)
    used. Per-asset Sharpe is typically 0.3-0.7; the basket Sharpe approaches
    1.0+ thanks to cross-asset diversification of independent signals.

    Args:
        specs: list of MarketSpec.
        strat_factory: callable(spec) -> TSMomentum, so each leg uses its
            own per-asset periods_per_year.

    Returns:
        Equity Series on the union of dates across all assets.
    """
    leg_returns = []
    for spec in specs:
        strat = strat_factory(spec)
        pos = strat.compute_position(spec.bars)
        eq = positions_to_equity(spec.bars, pos, spec.fees_bps)
        leg_returns.append(eq.pct_change().rename(spec.name))
    rets = pd.concat(leg_returns, axis=1).sort_index()
    # Equal weight across the legs that have a finite return at each bar.
    n_active = rets.notna().sum(axis=1).replace(0, np.nan)
    basket_ret = rets.fillna(0.0).sum(axis=1) / n_active
    basket_ret = basket_ret.fillna(0.0)
    return (1.0 + basket_ret).cumprod()


def _fmt(df: pd.DataFrame, fmt: str = "{:.3f}") -> str:
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_numeric_dtype(out[c]):
            out[c] = out[c].map(lambda v: fmt.format(v) if pd.notna(v) else "")
    return out.to_string(index=False)


def main() -> None:
    pd.set_option("display.width", 160)
    pd.set_option("display.max_columns", 20)

    print("Loading universe...")
    # Backtest window. The brief asks for ≥5 years; we use 16 years for
    # SPY/FX (2010-01 → 2026-04) so the OOS holdout includes the COVID
    # crash, the 2022 rate-hike bear, and the 2024-2025 recovery. BTC
    # data starts in 2010 too but is illiquid before 2014; we let
    # ``positions_to_equity`` warm up the rolling stats naturally.
    universe = load_universe("2010-01-01", "2026-04-30")
    for name, spec in universe.items():
        print(
            f"  {name}: {spec.bars['ts'].min().date()} -> "
            f"{spec.bars['ts'].max().date()}  (n={len(spec.bars)}, fees={spec.fees_bps}bps)"
        )

    base_kwargs = dict(lookback=252, vol_window=60, target_vol=0.15, max_leverage=1.0)
    print(f"\nDefault strategy params: {base_kwargs}")

    # ----- full-sample headline + 70/30 split -----
    print("\n" + "=" * 78)
    print("§1  Headline performance (default params; long/short)")
    print("=" * 78)
    headline = []
    for name, spec in universe.items():
        strat = TSMomentum(
            **base_kwargs,
            allow_short=True,
            periods_per_year=spec.periods_per_year,
        )
        full = run_full_sample(spec, strat)
        split = train_test_split(spec, strat, train_frac=0.7)
        headline.append(
            {
                "market": name,
                "full_sharpe": full["sharpe"],
                "full_cagr": full["cagr"],
                "full_maxdd": full["max_drawdown"],
                "is_sharpe": split["train"]["sharpe"],
                "oos_sharpe": split["test"]["sharpe"],
                "oos_cagr": split["test"]["cagr"],
                "oos_maxdd": split["test"]["max_drawdown"],
            }
        )
    print(_fmt(pd.DataFrame(headline)))

    # ----- expanding walk-forward (5 folds) -----
    print("\n" + "=" * 78)
    print("§2  Expanding walk-forward, 5 contiguous OOS folds")
    print("=" * 78)
    for name, spec in universe.items():
        strat = TSMomentum(
            **base_kwargs,
            allow_short=True,
            periods_per_year=spec.periods_per_year,
        )
        wf = expanding_walk_forward(spec, strat, n_folds=5)
        print(f"\n  {name}")
        print("  " + _fmt(wf).replace("\n", "\n  "))

    # ----- param grid (stability) -----
    print("\n" + "=" * 78)
    print("§3  Parameter grid (lookback x vol_window, default target_vol=0.15)")
    print("=" * 78)
    for name in ["SPY", "EURUSD", "USDJPY"]:
        spec = universe[name]
        g = param_grid(spec)
        pivot = g.pivot(index="lookback", columns="vol_window", values="sharpe")
        print(f"\n  {name} — Sharpe across grid")
        print("  " + pivot.round(3).to_string().replace("\n", "\n  "))

    # ----- regime breakdown -----
    print("\n" + "=" * 78)
    print("§4  Regime breakdown (default params, long/short)")
    print("=" * 78)
    for name in ["SPY", "EURUSD", "USDJPY"]:
        spec = universe[name]
        strat = TSMomentum(
            **base_kwargs,
            allow_short=True,
            periods_per_year=spec.periods_per_year,
        )
        rb = regime_breakdown(spec, strat)
        print(f"\n  {name}")
        print("  " + _fmt(rb).replace("\n", "\n  "))

    # ----- correlation matrix -----
    print("\n" + "=" * 78)
    print("§5  Daily-return correlation vs existing trend strategies")
    print("=" * 78)
    for name in ["SPY", "EURUSD", "USDJPY"]:
        spec = universe[name]
        strat = TSMomentum(
            **base_kwargs,
            allow_short=True,
            periods_per_year=spec.periods_per_year,
        )
        cm = correlation_matrix(spec, strat)
        print(f"\n  {name}")
        print("  " + cm.round(3).to_string().replace("\n", "\n  "))

    # ----- robustness appendix: long-only ablation + crypto -----
    print("\n" + "=" * 78)
    print("§6  Robustness appendix")
    print("=" * 78)
    print("\n  Long-only (allow_short=False) on the primary universe:")
    rows = []
    for name in ["SPY", "EURUSD", "USDJPY"]:
        spec = universe[name]
        strat = TSMomentum(
            **base_kwargs,
            allow_short=False,
            periods_per_year=spec.periods_per_year,
        )
        full = run_full_sample(spec, strat)
        split = train_test_split(spec, strat, train_frac=0.7)
        rows.append(
            {
                "market": name,
                "oos_sharpe": split["test"]["sharpe"],
                "oos_maxdd": split["test"]["max_drawdown"],
                "full_sharpe": full["sharpe"],
            }
        )
    print("  " + _fmt(pd.DataFrame(rows)).replace("\n", "\n  "))

    print("\n  Equal-weight traditional basket (SPY+EURUSD+USDJPY+GBPUSD):")
    basket_specs = [universe[k] for k in ["SPY", "EURUSD", "USDJPY", "GBPUSD"]]

    def _factory(spec: MarketSpec) -> TSMomentum:
        return TSMomentum(
            **base_kwargs,
            allow_short=True,
            periods_per_year=spec.periods_per_year,
        )

    basket_eq = basket_equity(basket_specs, _factory)
    m_full = compute_metrics(basket_eq, periods_per_year=252)
    cut = int(len(basket_eq) * 0.7)
    m_oos = compute_metrics(basket_eq.iloc[cut:], periods_per_year=252)
    print(
        f"  full Sharpe={m_full.sharpe:.3f}  CAGR={m_full.cagr:.3f}  "
        f"MaxDD={m_full.max_drawdown:.3f}"
    )
    print(
        f"  70/30 OOS Sharpe={m_oos.sharpe:.3f}  CAGR={m_oos.cagr:.3f}  "
        f"MaxDD={m_oos.max_drawdown:.3f}"
    )

    print("\n  BTC (crypto cross-check, allow_short=True):")
    spec = universe["BTC"]
    strat = TSMomentum(**base_kwargs, allow_short=True, periods_per_year=spec.periods_per_year)
    full = run_full_sample(spec, strat)
    split = train_test_split(spec, strat, train_frac=0.7)
    btc = pd.DataFrame(
        [
            {
                "market": "BTC",
                "oos_sharpe": split["test"]["sharpe"],
                "oos_maxdd": split["test"]["max_drawdown"],
                "full_sharpe": full["sharpe"],
            }
        ]
    )
    print("  " + _fmt(btc).replace("\n", "\n  "))


if __name__ == "__main__":
    main()
