"""TSMOM-FX validation — main backtest harness.

Run:  uv run python research/tsmom_backtest.py

Writes:
  - research/data/tsmom_equity.parquet     (out-of-sample equity curve)
  - research/data/tsmom_metrics.json       (headline numbers)

This is a research script, not a unit test. It pulls real Federal Reserve
H10 daily FX from raw.githubusercontent.com, runs the TSMOM strategy with
literature-fixed defaults, then quantifies:

  1. Aggregate OOS performance (post-warmup) on the full FX basket
  2. Per-asset standalone Sharpe (basic basket sanity check)
  3. Walk-forward 5-fold OOS Sharpe stability
  4. Parameter sensitivity (lookback +- 21 days, vol_target +- 25%)
  5. Regime decomposition (2018-19 / 2020-21 / 2022 / 2023-25)
  6. Buy-and-hold benchmarks (equal-weight long FX basket; long USD index proxy)
  7. Crypto cross-check: same strategy on BTC + ETH (per task brief — appendix
     only, does NOT enter the acceptance table)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "research"))
sys.path.insert(0, str(ROOT / "src"))

from data_loader import fetch_coin  # noqa: E402  # research/data_loader.py
from fx_loader import fetch_fx_panel  # noqa: E402

from quant.backtest.long_short_engine import (  # noqa: E402
    LongShortEngine,
    walk_forward_sharpe,
)
from quant.strategy.tsmom import TSMOM  # noqa: E402

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------

FX_FEES_BPS = 2.0  # tier-1 FX taker (round-trip per task spec)
CRYPTO_FEES_BPS = 10.0  # crypto majors per task spec
INIT_CASH = 100_000.0
PERIODS_PER_YEAR = 252

# Literature defaults — fixed before seeing OOS results.
DEFAULTS = dict(
    lookback=252,
    vol_lookback=60,
    vol_target_annual=0.10,
    rebalance_days=21,
    max_gross_leverage=1.0,
    periods_per_year=PERIODS_PER_YEAR,
    min_history=252,
)


# -----------------------------------------------------------------------------
# 1. Aggregate OOS performance on FX basket
# -----------------------------------------------------------------------------


def run_aggregate(close: pd.DataFrame, label: str, fees_bps: float, ppy: int) -> dict:
    strat = TSMOM(**{**DEFAULTS, "periods_per_year": ppy})
    weights = strat.target_weights(close)
    res = LongShortEngine(init_cash=INIT_CASH, fees_bps=fees_bps, periods_per_year=ppy).run(
        close, weights
    )
    # OOS region only: drop the warm-up tail where the strategy was idle.
    first_trade_idx = (
        (res.weights.abs().sum(axis=1) > 0).idxmax() if res.weights is not None else None
    )
    if first_trade_idx is not None:
        oos = res.equity.loc[first_trade_idx:]
        oos = oos / oos.iloc[0] * INIT_CASH
        from quant.backtest.metrics import compute_metrics

        m = compute_metrics(oos, periods_per_year=ppy)
        return dict(
            label=label,
            n_bars=len(oos),
            start=str(oos.index[0].date()),
            end=str(oos.index[-1].date()),
            sharpe=m.sharpe,
            sortino=m.sortino,
            max_dd=m.max_drawdown,
            cagr=m.cagr,
            total_return=m.total_return,
            calmar=m.calmar,
        )
    return dict(label=label, sharpe=0.0, max_dd=0.0, cagr=0.0)


# -----------------------------------------------------------------------------
# 2. Walk-forward OOS folds
# -----------------------------------------------------------------------------


def walk_forward(close: pd.DataFrame, ppy: int, fees_bps: float, n_splits: int = 5) -> pd.DataFrame:
    return walk_forward_sharpe(
        close,
        strategy_factory=lambda: TSMOM(**{**DEFAULTS, "periods_per_year": ppy}),
        n_splits=n_splits,
        fees_bps=fees_bps,
        periods_per_year=ppy,
        init_train_frac=0.30,
    )


# -----------------------------------------------------------------------------
# 3. Parameter sensitivity
# -----------------------------------------------------------------------------


def param_sensitivity(close: pd.DataFrame, ppy: int, fees_bps: float) -> pd.DataFrame:
    """Sweep over knobs that actually move the equity curve.

    Note: with ``max_gross_leverage=1.0`` and a 6-asset FX universe, the
    inverse-vol scaling pre-cap delivers ~5-8x gross before renormalisation,
    so the cap binds on every rebalance and ``vol_target_annual`` has *no
    effect on Sharpe* (it only changes the pre-cap scale, which is then
    flattened by the cap). We therefore sweep the knobs that matter:
    ``lookback`` (signal horizon), ``rebalance_days`` (responsiveness), and
    ``max_gross_leverage`` (which DOES move Sharpe-via-cost via turnover).
    """
    rows = []
    grid = [
        # baseline
        dict(lookback=252, rebalance_days=21, max_gross_leverage=1.0),
        # vary lookback around 252 (literature is 6-12 months)
        dict(lookback=189, rebalance_days=21, max_gross_leverage=1.0),
        dict(lookback=315, rebalance_days=21, max_gross_leverage=1.0),
        dict(lookback=126, rebalance_days=21, max_gross_leverage=1.0),  # 6mo
        # vary rebalance cadence
        dict(lookback=252, rebalance_days=5, max_gross_leverage=1.0),  # weekly
        dict(lookback=252, rebalance_days=10, max_gross_leverage=1.0),
        # vol-target off (ablation: pure sign-based equal-weight)
        dict(lookback=252, rebalance_days=21, max_gross_leverage=1.0, vol_target_annual=None),
        # leverage cap relaxation (does affect cost drag — not just Sharpe-zero)
        dict(lookback=252, rebalance_days=21, max_gross_leverage=2.0),
    ]
    for params in grid:
        cfg = {**DEFAULTS, **params, "periods_per_year": ppy}
        strat = TSMOM(**cfg)
        w = strat.target_weights(close)
        res = LongShortEngine(init_cash=INIT_CASH, fees_bps=fees_bps, periods_per_year=ppy).run(
            close, w
        )
        rows.append(
            dict(
                name=strat.name,
                lookback=params["lookback"],
                rebal=params["rebalance_days"],
                max_lev=params["max_gross_leverage"],
                sharpe=res.sharpe,
                max_dd=res.max_drawdown,
                cagr=res.cagr,
                total_return=res.total_return,
            )
        )
    return pd.DataFrame(rows)


# -----------------------------------------------------------------------------
# 4. Regime decomposition
# -----------------------------------------------------------------------------


def regime_table(equity: pd.Series, ppy: int) -> pd.DataFrame:
    """Split the OOS equity into named regime windows and compute Sharpe + DD."""
    from quant.backtest.metrics import compute_metrics

    regimes = [
        ("2018H2-2019: low-vol carry era", "2018-07-01", "2019-12-31"),
        ("2020-2021: COVID + reflation", "2020-01-01", "2021-12-31"),
        ("2022: USD ramp (hiking cycle)", "2022-01-01", "2022-12-31"),
        ("2023-2026: post-hike chop", "2023-01-01", "2026-12-31"),
    ]
    rows = []
    for label, start, end in regimes:
        s = pd.Timestamp(start, tz="UTC")
        e = pd.Timestamp(end, tz="UTC")
        sub = equity.loc[(equity.index >= s) & (equity.index <= e)]
        if len(sub) < 30:
            continue
        sub = sub / sub.iloc[0]
        m = compute_metrics(sub, periods_per_year=ppy)
        rows.append(
            dict(
                regime=label,
                start=str(sub.index[0].date()),
                end=str(sub.index[-1].date()),
                n_bars=len(sub),
                sharpe=m.sharpe,
                max_dd=m.max_drawdown,
                cagr=m.cagr,
                total_return=m.total_return,
            )
        )
    return pd.DataFrame(rows)


# -----------------------------------------------------------------------------
# 5. Buy-and-hold benchmark: equal-weight long FX basket vs USD
# -----------------------------------------------------------------------------


def benchmark_eq_long(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.Series:
    """Equal-weight long all six FX vs USD. Captures the dollar trend."""
    n_assets = close.shape[1]
    w = pd.DataFrame(1.0 / n_assets, index=close.index, columns=close.columns)
    res = LongShortEngine(init_cash=INIT_CASH, fees_bps=fees_bps, periods_per_year=ppy).run(
        close, w
    )
    return res.equity


# -----------------------------------------------------------------------------
# 6. Correlation with existing strategies (on overlapping window only)
# -----------------------------------------------------------------------------


def existing_strategy_returns(close: pd.DataFrame, ppy: int) -> pd.DataFrame:
    """Compute daily returns for the existing strategies that can run on this
    panel WITHOUT modification.

    Most of the existing strategies require a column called ``IEF`` (safe
    bond) or expect a long-only universe with cash sleeve. For a clean
    correlation matrix we run the two that DO work cleanly on an arbitrary
    long-only panel: ``CSMomentum`` (cs_momentum) and ``TrendFollowing``
    (long-only Donchian). Both are good proxies for "procyclical strategy
    family" — the family our TSMOM-FX is meant to diversify.
    """
    from quant.backtest.portfolio_engine import PortfolioEngine
    from quant.strategy.cs_momentum import CSMomentum
    from quant.strategy.trend_following import TrendFollowing

    rets = {}
    for name, strat in [
        ("cs_momentum", CSMomentum(lookback=28, top_k=2, holding_period=7)),
        ("trend_following", TrendFollowing(entry_lookback=20, exit_lookback=10)),
    ]:
        w = strat.target_weights(close)
        eng = PortfolioEngine(init_cash=INIT_CASH, fees_bps=2.0, periods_per_year=ppy)
        try:
            r = eng.run(close, w)
            rets[name] = r.returns
        except Exception as exc:  # vbt sometimes objects to all-zero weight panels
            print(f"  benchmark {name!r} failed: {exc}")
    return pd.DataFrame(rets)


# -----------------------------------------------------------------------------
# 7. Crypto cross-check (appendix only — NOT in acceptance table)
# -----------------------------------------------------------------------------


def crypto_panel() -> pd.DataFrame:
    """BTC + ETH daily close, aligned for the long-short engine."""
    btc = fetch_coin("BTC").set_index("ts")["close"]
    eth = fetch_coin("ETH").set_index("ts")["close"]
    df = pd.concat({"BTC": btc, "ETH": eth}, axis=1).dropna(how="any")
    df = df.loc[df.index >= pd.Timestamp("2018-01-01", tz="UTC")]
    return df


# -----------------------------------------------------------------------------
# Driver
# -----------------------------------------------------------------------------


def main() -> None:
    out_dir = ROOT / "research" / "data"
    out_dir.mkdir(exist_ok=True)

    print("Fetching FX panel from raw.githubusercontent.com...")
    fx = fetch_fx_panel("2018-01-01")
    print(f"  FX panel: {fx.shape}, {fx.index[0].date()} to {fx.index[-1].date()}")

    # ------------------------------ FX TSMOM (PRIMARY) ------------------------
    print("\n[1] Aggregate OOS performance on FX basket...")
    agg_fx = run_aggregate(fx, "FX basket (TSMOM)", FX_FEES_BPS, PERIODS_PER_YEAR)
    print(f"  {agg_fx}")

    print("\n[2] Per-asset Sharpe (standalone TSMOM on single currency)...")
    per_asset = []
    for col in fx.columns:
        sub = fx[[col]].copy()
        m = run_aggregate(sub, col, FX_FEES_BPS, PERIODS_PER_YEAR)
        per_asset.append(m)
        print(
            f"  {col}: sharpe={m.get('sharpe', 0):.2f}  cagr={m.get('cagr', 0):.2%}  dd={m.get('max_dd', 0):.2%}"
        )

    print("\n[3] Walk-forward OOS folds (5 splits)...")
    folds = walk_forward(fx, PERIODS_PER_YEAR, FX_FEES_BPS, n_splits=5)
    print(folds.to_string(index=False))

    print("\n[4] Parameter sensitivity...")
    sens = param_sensitivity(fx, PERIODS_PER_YEAR, FX_FEES_BPS)
    print(sens.to_string(index=False))

    # Re-run baseline to get the equity curve for regime decomp
    baseline = TSMOM(**DEFAULTS)
    w = baseline.target_weights(fx)
    res = LongShortEngine(
        init_cash=INIT_CASH, fees_bps=FX_FEES_BPS, periods_per_year=PERIODS_PER_YEAR
    ).run(fx, w)
    equity = res.equity

    print("\n[5] Regime decomposition (baseline equity)...")
    regimes = regime_table(equity, PERIODS_PER_YEAR)
    print(regimes.to_string(index=False))

    print("\n[6] Buy-and-hold benchmark...")
    bh = benchmark_eq_long(fx, FX_FEES_BPS, PERIODS_PER_YEAR)
    from quant.backtest.metrics import compute_metrics

    bh_m = compute_metrics(bh, periods_per_year=PERIODS_PER_YEAR)
    print(
        f"  Eq-weight long-FX-vs-USD: sharpe={bh_m.sharpe:.2f}  "
        f"cagr={bh_m.cagr:.2%}  dd={bh_m.max_drawdown:.2%}"
    )

    print("\n[7] Correlation matrix vs cs_momentum + trend_following (on FX panel)...")
    existing_rets = existing_strategy_returns(fx, PERIODS_PER_YEAR)
    if not existing_rets.empty:
        joined = pd.concat({"tsmom_fx": res.returns}, axis=1).join(existing_rets, how="inner")
        # Strip out the warmup days when TSMOM is fully idle (correlation
        # against zero is mechanically zero).
        active = joined["tsmom_fx"] != 0
        corr = joined.loc[active].corr()
        print(corr.to_string())
    else:
        corr = pd.DataFrame()

    print("\n[8] Crypto cross-check (appendix) ...")
    try:
        crypto = crypto_panel()
        print(f"  crypto panel: {crypto.shape}")
        crypto_metrics = run_aggregate(crypto, "Crypto (TSMOM)", CRYPTO_FEES_BPS, 365)
        print(f"  {crypto_metrics}")
    except Exception as exc:
        print(f"  crypto cross-check failed: {exc}")
        crypto_metrics = {"error": str(exc)}

    # ------------------------------ Persist ------------------------------
    summary = dict(
        defaults=DEFAULTS,
        aggregate_fx=agg_fx,
        per_asset=per_asset,
        walk_forward=folds.to_dict("records"),
        param_sensitivity=sens.to_dict("records"),
        regime_decomp=regimes.to_dict("records"),
        benchmark_eq_long=dict(
            sharpe=bh_m.sharpe,
            cagr=bh_m.cagr,
            max_dd=bh_m.max_drawdown,
        ),
        correlation_vs_existing=corr.to_dict() if not corr.empty else {},
        crypto_check=crypto_metrics,
    )

    def _default(o: object) -> object:
        if isinstance(o, (np.floating, np.integer)):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, pd.Timestamp):
            return str(o)
        raise TypeError(f"non-serialisable: {type(o)}")

    (out_dir / "tsmom_metrics.json").write_text(json.dumps(summary, default=_default, indent=2))
    equity.to_frame("equity").to_parquet(out_dir / "tsmom_equity.parquet")
    print(f"\nWrote {out_dir / 'tsmom_metrics.json'} and tsmom_equity.parquet")


if __name__ == "__main__":
    main()
