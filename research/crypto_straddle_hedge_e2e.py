"""Short ATM straddle + perp delta hedge on the REAL Deribit chain (qs-cob4).

Why this script exists — and why it is not `research/crypto_sellvol_gate_e2e.py`.
That script charged frictions against the *variance carry* (`net_variance_carry`) and found
the premium knife-edge but alive. The chain measurement that followed (research-log
2026-07-26) then killed the instrument, not the premium:

    a variance-swap replication needs the whole strip INCLUDING the wings, and short-dated
    5-15% OTM strikes quote a ~36 vol-point half-spread. Unsellable.

What survives is a **short ATM straddle with a delta hedge** — path-dependent and
gamma-weighted, which a per-day variance difference cannot represent. The research log's own
conclusion: "回测标的与可交易标的之间存在真实 gap,必须单独回测". This is that separate backtest.

It does NOT write a second simulator. `quant.alpha.cn_option_variance.simulate_variance_harvest`
already runs a causal, daily, delta-hedged short-option book with exchange margin, rolls,
moneyness-scaled spreads and ruin reporting; `quant.alpha.deribit_variance` is the thin
Deribit adapter into it. Costs are measured off the chain's own quotes, never assumed.

Honest expectation: the historical chain is DATA-BLOCKED (Deribit's public API serves only
the current chain; we accumulate forward from 2026-07-23), so this reports the calibration it
CAN measure and states plainly how much depth the verdict still needs. It prints a verdict
only when the simulator has enough span to produce one.

Run (fornax, where the raw chain lives):
    PYTHONPATH=src python research/crypto_straddle_hedge_e2e.py
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from quant.alpha.cn_option_variance import (
    HarvestConfig,
    LegSpec,
    simulate_variance_harvest,
)
from quant.alpha.deribit_variance import (
    DERIBIT_MARGIN,
    deribit_harvest_chain,
    measure_spread_tier,
)
from quant.data.options.deribit_chain import DeribitOptionChainStore

#: The simulator needs this many dated observations before it will produce a book.
MIN_SPAN_DAYS = 60


def load_real_chain(currency: str, root: str | None = None) -> pd.DataFrame:
    store = DeribitOptionChainStore(root)
    if not store.available(currency):
        raise SystemExit(
            f"no accumulated {currency} chain on this host "
            f"({store.root}) — run scripts/deribit_chain_archive.py on fornax first"
        )
    days = store.days(currency)
    frames = [store.read_day(currency, d) for d in days]
    frames = [f for f in frames if not f.empty]
    if not frames:
        raise SystemExit(f"{currency}: no snapshots readable")
    snap = pd.concat(frames, ignore_index=True)
    print(
        f"{currency}: {len(snap)} contract-observations over {len(days)} days ({days[0]} -> {days[-1]})"
    )
    return snap


def report_spread_structure(snap: pd.DataFrame) -> None:
    """The measurement that decides which structure is even tradable."""
    q = snap.dropna(subset=["bid", "ask", "mark_price", "underlying_price"]).copy()
    q = q[(q["ask"] > q["bid"]) & (q["mark_price"] > 0)]
    if q.empty:
        print("  no two-sided quotes — cannot measure spreads")
        return
    rel = ((q["ask"] - q["bid"]) / 2.0) / q["mark_price"]
    m = np.abs(np.log(q["strike"] / q["underlying_price"]))
    ttm_d = (pd.to_datetime(q["expiry"]) - pd.to_datetime(q["ts"])).dt.total_seconds() / 86400.0

    print(f"  two-sided quotes: {len(q)} / {len(snap)} rows ({100 * len(q) / len(snap):.0f}%)")
    print("  half-spread as % of mark, by moneyness |ln(K/S)|:")
    for lo, hi, label in [
        (0.0, 0.05, "ATM +-5%"),
        (0.05, 0.15, "5-15% OTM"),
        (0.15, 9.9, ">15% OTM"),
    ]:
        sel = (m > lo) & (m <= hi) if lo > 0 else m <= hi
        if sel.any():
            print(
                f"    {label:11} n={int(sel.sum()):5d}  median={rel[sel].median():6.1%}  p90={rel[sel].quantile(0.9):6.1%}"
            )
    tradable = (m <= 0.05) & (ttm_d <= 10)
    if tradable.any():
        print(
            f"  TRADABLE subset (ATM+-5%, <=10d): n={int(tradable.sum())} "
            f"median={rel[tradable].median():.1%}  p90={rel[tradable].quantile(0.9):.1%}"
        )
    print("  ^ the wings are the variance-swap replication; the ATM band is the straddle.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--currency", default="BTC")
    parser.add_argument("--root", default=None)
    args = parser.parse_args()

    snap = load_real_chain(args.currency, args.root)

    print("\n--- measured execution cost (real quotes, not assumptions) ---")
    report_spread_structure(snap)
    tier = measure_spread_tier(snap, name=f"deribit_{args.currency.lower()}")
    print(
        f"  fitted tier: atm={tier.atm_spread_pct:.1%}  max={tier.max_spread_pct:.1%}  "
        f"slope={tier.moneyness_slope:.2f}  hedge={tier.hedge_bps:.0f}bps  "
        f"fee={tier.per_contract_fee} coin/contract"
    )

    chain = deribit_harvest_chain(snap)
    spot = (
        chain.groupby("date")["spot"].last().astype(float)
        if not chain.empty
        else pd.Series(dtype=float)
    )
    n_days = int(chain["date"].nunique()) if not chain.empty else 0
    print(
        f"\n--- book simulation ---\n  simulator-ready chain: {len(chain)} rows over {n_days} days"
    )

    # The pre-registered structure: short ATM straddle (both legs ~50 delta), delta-hedged.
    config = HarvestConfig(
        legs=(LegSpec("C", 0.50, -1), LegSpec("P", -0.50, -1)),
        delta_hedge=True,
        target_ttm_days=7,
        ttm_window_days=(2, 14),
        roll_ttm_days=1,
        margin_rule=DERIBIT_MARGIN,
        hedge_lot=0.0001,  # perps are fractional; no 100-share lot here
    )
    result = simulate_variance_harvest(chain, spot, config, tier=tier, periods_per_year=365)

    if result.diagnostics.get("error") == "short span":
        needed = MIN_SPAN_DAYS - n_days
        print(
            f"  VERDICT: **DATA-BLOCKED** — the simulator needs >= {MIN_SPAN_DAYS} dated\n"
            f"  observations and the forward archive holds {n_days}. {needed} more days of\n"
            f"  accumulation required (cron runs 07:50 + 08:30 UTC daily on fornax).\n"
            "  This is the honest state: no verdict is produced, and the 4-day sample must\n"
            "  NOT be dressed up as one. Deribit's public API has no history, so the only\n"
            "  alternatives are waiting or buying a vendor backfill (Tardis/Amberdata/Laevitas)."
        )
        return 0

    rets = result.returns
    if rets.empty:
        print(f"  no returns produced: {result.diagnostics}")
        return 0

    ann = float(rets.mean() / rets.std(ddof=0) * np.sqrt(365)) if rets.std(ddof=0) else float("nan")
    nav = result.nav
    dd = float((nav / nav.cummax() - 1).min()) if not nav.empty else float("nan")
    print(
        f"  days={len(rets)}  Sharpe={ann:+.2f}  maxDD={dd:+.1%}  ruined={result.diagnostics.get('ruined')}"
    )
    print(f"  diagnostics: {result.diagnostics}")
    print(
        "\n  Read it with the tail in view: a short straddle is short gamma — it loses on a\n"
        "  large move of EITHER sign, so linear beta is structurally blind to its risk."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
