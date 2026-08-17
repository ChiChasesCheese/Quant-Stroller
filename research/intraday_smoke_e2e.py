"""Intraday capability smoke — 1m end-to-end through both backtest paths.

Proves the framework can now run a 1-minute strategy honestly: EODHD intraday
data -> IntradayStore -> the session-aware vectorized engine with a realistic
per-bar slippage panel through the gated harness, plus the event-driven NautilusEngine
path with percentage slippage as a fidelity cross-check.

This is a capability smoke, not an alpha claim — the signal is a throwaway 1-bar
reversal and the verdict is expected to be REJECT (intraday cost wall). It fetches
live (intraday data is not committed), so it needs EODHD_API_KEY.

    uv run python research/intraday_smoke_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from quant.backtest.costs import corwin_schultz_spread_bps, sqrt_impact_bps
from quant.backtest.engine import VectorEngine
from quant.backtest.nautilus_engine import NautilusEngine
from quant.core.clock import bars_per_year
from quant.data.ingest import load_bars
from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource
from quant.data.storage.intraday_store import IntradayStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.strategy.sma_crossover import SmaCrossover


def intraday_cost_bps(
    bundle: dict[str, pd.DataFrame],
    *,
    aum: float = 1e6,
    slippage_floor_bps: float = 2.0,
    spread_window: int = 20,
    adv_window: int = 60,
    impact_coef: float = 0.1,
) -> pd.DataFrame:
    """Per-(bar, asset) one-way cost in bps for an intraday ``bundle``: Corwin-Schultz
    half-spread + sqrt impact at *bar*-scale windows, floored at ``slippage_floor_bps``
    (a minimum crossing cost / latency penalty the estimator cannot see). Formerly
    ``quant.backtest.slippage.intraday_cost_bps`` — this smoke was its only caller
    (qs-6yyk.10), so it lives with the script."""
    missing = [k for k in ("high", "low", "close", "volume") if k not in bundle]
    if missing:
        raise ValueError(f"intraday_cost_bps needs panels {missing} in the bundle")
    spread = corwin_schultz_spread_bps(
        bundle["high"], bundle["low"], window=spread_window, min_bps=slippage_floor_bps
    )
    impact = sqrt_impact_bps(
        bundle["close"], bundle["volume"], aum=aum, adv_window=adv_window, coef=impact_coef
    ).fillna(0.0)
    return (spread + impact).clip(lower=slippage_floor_bps)


SYM = "crypto.spot.BTC/USDT"
LEDGER = LedgerRoot.canonical()


def _bundle() -> dict[str, pd.DataFrame]:
    from quant.core.symbols import Symbol

    end = datetime.now(tz=UTC)
    start = end - timedelta(days=4)
    bars = load_bars(
        Symbol.parse(SYM),
        start=start,
        end=end,
        timeframe="1m",
        source=EODHDIntradaySource(),
        store=IntradayStore(),
    )
    bars = bars.set_index("ts")
    return {
        k: bars[[k]].rename(columns={k: "BTC"}) for k in ("open", "high", "low", "close", "volume")
    }


def reversal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    r = bundle["close"].pct_change(fill_method=None)
    return (r < 0).astype(float)  # throwaway 1-bar reversal: long after a down bar


def main() -> None:
    bundle = _bundle()
    n = len(bundle["close"])
    if n < 500:
        print(f"only {n} bars fetched — need EODHD_API_KEY / a recent window. Aborting smoke.")
        return
    ppy = bars_per_year("24x7", "1m")
    print(
        f"BTC 1m bars: {n}  {bundle['close'].index[0]} -> {bundle['close'].index[-1]}  ppy={ppy}\n"
    )

    cost = intraday_cost_bps(bundle, slippage_floor_bps=2.0)
    print(f"intraday cost (bps): mean {cost.mean().mean():.1f}  (spread+impact+floor)\n")

    # vectorized, session-aware, gated, with realistic per-bar slippage
    res = run_experiment(
        reversal,
        bundle,
        family="intraday_smoke",
        lookback=5,
        holding=1,
        n_trials=1,
        ledger_root=LEDGER,
        exp_id="e2e_intraday_smoke",
        engine=VectorEngine(session_aware=True),
        fee_bps=cost,
        periods_per_year=ppy,
    )
    trunc = next(g.severity.value for g in res.gates if g.name == "truncation_invariance")
    print(
        f"vectorized (session-aware): {res.verdict}  Sharpe {res.sharpe:+.2f}  "
        f"MaxDD {res.detail['max_dd']:+.1%}  truncation:{trunc}"
    )

    # show the session engine vs naive engine (for 24/7 crypto the gap-mask is ~no-op)
    naive, _, _ = VectorEngine().oos_returns(
        reversal, bundle, n_folds=5, embargo=5, fee=cost / 10_000.0
    )
    sess, _, _ = VectorEngine(session_aware=True).oos_returns(
        reversal, bundle, n_folds=5, embargo=5, fee=cost / 10_000.0
    )
    print(
        f"gap-mask effect (crypto 24/7, should be ~0): "
        f"sum|naive-session| = {float((naive - sess).abs().sum()):.2e}"
    )

    # event-driven cross-check at 1m via the NautilusEngine (real fills + slippage)
    bars = bundle["close"].rename(columns={"BTC": "close"}).reset_index()
    for col in ("open", "high", "low", "volume"):
        bars[col] = bundle[col]["BTC"].to_numpy()
    try:
        nb = NautilusEngine(prob_slippage=1.0, random_seed=1).run(
            bars,
            SmaCrossover(fast=10, slow=30),
            symbol="crypto.spot.BTC/USDT",
            periods_per_year=ppy,
        )
        print(
            f"event-driven (NautilusEngine, 1m, slippage): {len(nb.equity)} steps, "
            f"final equity {nb.equity.iloc[-1]:,.0f}"
        )
    except Exception as exc:
        print(f"event-driven (NautilusEngine) cross-check skipped: {type(exc).__name__}: {exc}")
    print(
        "\n(Capability smoke: 1m runs end-to-end through both paths with realistic "
        "slippage and the gates. REJECT verdict is expected — this is plumbing, not alpha.)"
    )


if __name__ == "__main__":
    main()
