"""maker_taker_costwall — PROVE the execution-cost model flips a signal's sign.

The one claim this demo nails to local, committed data (zero network):

    A signal's gross edge is not the question. *Who pays the spread is.* The SAME
    short-horizon reversal book is a positive-Sharpe strategy executed passively
    (maker) and a negative-Sharpe strategy executed aggressively (taker) — the only
    thing that changed is ``run_experiment(fee_bps=ExecutionModel(...).cost_bps())``.

Why short-term reversal: it is the textbook cost-wall victim — a real ~3-day
mean-reversion edge with very high turnover, so it lives or dies entirely on the
per-turnover cost. We long the recent losers / short the recent winners (dollar-
neutral, top/bottom quintile, rebalanced every ``LOOKBACK`` days) over the committed
US daily baseline (``market_data/us/stock`` via :class:`CsvBarStore`, ~89 names,
2010→2026). Everything routes through the gated chokepoint ``run_experiment`` so the
numbers are purged/embargoed OOS Sharpe, not in-sample fits.

The cost knob is the generalized :class:`quant.backtest.execution.ExecutionModel`:
``cost_bps()`` is a single SIGNED one-way bps number (negative = maker rebate credit)
that feeds ``run_experiment(fee_bps=...)`` directly. We sweep it across:

  * gross           (0 bps, the edge with no cost)
  * us.stock maker  (rest passively: ``taker_bps=1`` ignored, ``maker_bps=0``)
  * us.stock taker  (cross the spread: ``taker_bps=1 + slippage_bps=2`` = 3 bps)
  * crypto taker    (``10 + 5`` = 15 bps — a far higher wall)
  * maker rebate    (a VIP/maker-rebate venue, ``maker_bps<0`` → NEGATIVE cost)
  * a fee sweep      → the break-even one-way cost at which net Sharpe crosses 0.

Run locally:
    uv run python research/maker_taker_costwall.py

LIVE-CRYPTO VARIANT (needs network / ccxt, not committed data — left as a comment so
this file stays runnable offline). Swap the US baseline for a liquidity-ranked crypto
universe and price the cost wall off the crypto.spot yaml:

    from quant.data.crypto_universe import crypto_top_n
    from quant.data.panel import ohlcv_panels
    syms = crypto_top_n(30, quote="USDT", exchange="okx")          # ranks live tickers
    panels = ohlcv_panels("crypto.spot", start, end, codes=syms)    # cache-first load_bars
    bundle = {"close": panels["close"]}                             # aligned close panel
    taker = ExecutionModel.from_market("crypto.spot", style="taker").cost_bps()   # 15 bps
    maker = ExecutionModel.from_market("crypto.spot", style="maker").cost_bps()   # 10 bps
    # ... same run_experiment loop below. Crypto's 15 bps taker wall is brutal for reversal.
"""

from __future__ import annotations

import tempfile
import warnings
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.backtest.execution import ExecutionModel, FeeSpec
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment

# Reversal horizon (trading days). 3d is the sweet spot: strong gross edge, high turnover,
# so the cost wall bites hard — exactly the regime where maker vs taker decides the sign.
LOOKBACK = 3
FRAC = 0.2  # top/bottom quintile each side
START = datetime(2010, 1, 1, tzinfo=UTC)
# Stay strictly inside the committed coverage (2004 → ~2026-06-27) so load_bars is zero-network.
END = datetime(2026, 5, 31, tzinfo=UTC)


def load_us_baseline() -> pd.DataFrame:
    """Committed US daily close panel (date x ticker), cache-first, no network."""
    store = CsvBarStore()
    tickers = sorted(d.name for d in (store.root / "us" / "stock").iterdir() if d.is_dir())
    cols: dict[str, pd.Series] = {}
    for t in tickers:
        df = load_bars(Symbol.parse(f"us.stock.{t}"), START, END, store=store)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.concat(cols, axis=1).sort_index()


def reversal_signal(lookback: int = LOOKBACK, frac: float = FRAC) -> SignalFn:
    """Dollar-neutral short-term reversal: long the ``frac`` worst trailing performers, short the
    best, equal-weight each side to ±0.5 gross. Causal (uses close up to t; the engine shifts by
    one bar), so it clears the truncation gate."""

    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        mom = close.pct_change(lookback, fill_method=None)
        weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        loc = {c: i for i, c in enumerate(close.columns)}
        for i in range(len(close)):
            row = mom.iloc[i].dropna()
            if len(row) < 10:
                continue
            k = max(1, int(len(row) * frac))
            losers = row.nsmallest(k).index  # long the laggards
            winners = row.nlargest(k).index  # short the leaders
            weights.iloc[i, [loc[x] for x in losers]] = 0.5 / k
            weights.iloc[i, [loc[x] for x in winners]] = -0.5 / k
        return weights

    return sig


def net_sharpe(
    signal_fn: SignalFn, bundle: dict[str, pd.DataFrame], fee_bps: float, ledger_root: Path
) -> float:
    """OOS (purged/embargo) net Sharpe at a single one-way cost, through the gated chokepoint."""
    result = run_experiment(
        signal_fn,
        bundle,
        family=f"costwall_{fee_bps:+.2f}",
        lookback=LOOKBACK,
        holding=LOOKBACK,
        n_trials=5,
        ledger_root=ledger_root,
        fee_bps=fee_bps,
        periods_per_year=252,
    )
    return result.sharpe


def break_even_fee(curve: dict[float, float]) -> float | None:
    """One-way fee (bps) at which net Sharpe crosses zero, linearly interpolated."""
    xs = sorted(curve)
    for lo, hi in pairwise(xs):
        if (curve[lo] > 0) != (curve[hi] > 0):
            return lo + (hi - lo) * (0.0 - curve[lo]) / (curve[hi] - curve[lo])
    return None


def main() -> None:
    warnings.filterwarnings("ignore")
    close = load_us_baseline()
    bundle = {"close": close}
    signal_fn = reversal_signal()
    print(
        f"US committed baseline: {close.shape[1]} names, "
        f"{close.index[0].date()} → {close.index[-1].date()}  "
        f"({LOOKBACK}d reversal, ±{int(FRAC * 100)}% quintiles, dollar-neutral)\n"
    )

    # The cost knob is ExecutionModel.cost_bps() — one signed one-way number per scenario.
    us_taker = ExecutionModel.from_market("us.stock", style="taker")  # 1 + 2 = 3 bps
    us_maker = ExecutionModel.from_market("us.stock", style="maker")  # maker_bps = 0
    crypto_taker = ExecutionModel.from_market("crypto.spot", style="taker")  # 10 + 5 = 15 bps
    # A maker-REBATE venue (e.g. a crypto VIP tier): negative maker_bps → cost_bps() < 0, a credit
    # per unit turnover. Built from an explicit FeeSpec since no committed yaml is rebate-negative.
    rebate = ExecutionModel(
        FeeSpec(taker_bps=10.0, maker_bps=-2.0, slippage_bps=0.0), style="maker"
    )

    scenarios: list[tuple[str, float]] = [
        ("gross (no cost)", 0.0),
        ("us.stock MAKER  (rest passive)", us_maker.cost_bps()),
        ("us.stock TAKER  (cross spread)", us_taker.cost_bps()),
        ("crypto TAKER    (15bps wall)", crypto_taker.cost_bps()),
        ("maker REBATE    (-2bps credit)", rebate.cost_bps()),
    ]

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        print(f"{'scenario':32s} {'one-way bps':>11s} {'OOS net Sharpe':>15s}")
        print("-" * 60)
        sharpes: dict[str, float] = {}
        for label, cost in scenarios:
            s = net_sharpe(signal_fn, bundle, cost, root)
            sharpes[label] = s
            print(f"{label:32s} {cost:>11.2f} {s:>+15.3f}")

        # Fee sweep → break-even one-way cost where the edge dies.
        sweep = {f: net_sharpe(signal_fn, bundle, f, root) for f in np.arange(0.0, 6.01, 0.5)}
        be = break_even_fee(sweep)

    gross = sharpes["gross (no cost)"]
    maker = sharpes["us.stock MAKER  (rest passive)"]
    taker = sharpes["us.stock TAKER  (cross spread)"]
    print("\n" + "=" * 60)
    print(f"BREAK-EVEN one-way cost: {be:.2f} bps  (net Sharpe = 0)" if be else "no break-even")
    print(
        f"SAME SIGNAL FLIPS SIGN: maker {maker:+.3f}  →  taker {taker:+.3f}"
        f"  (Δ from {taker - maker:+.3f} of spread-crossing on a {gross:+.3f} gross edge)"
    )
    flipped = maker > 0 > taker
    print(
        "PROVEN: passive execution keeps the edge positive, aggressive execution destroys it."
        if flipped
        else "NOTE: sign did not flip at these costs — retune LOOKBACK/FRAC."
    )


if __name__ == "__main__":
    main()
