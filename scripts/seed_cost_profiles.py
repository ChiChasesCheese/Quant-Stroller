"""Audit / re-measure market_data/reference/cost_profiles.csv against fresh bar data.

NOT a blind regenerator. The recorded spread levels require judgment: Corwin-Schultz from daily
H/L OVERSTATES the spread for liquid names (it conflates spread with volatility), so we cannot
mechanically write CS-p50 as the truth — SPY's CS p50 is ~15bps while its real half-spread is
~1bp. So this script RE-MEASURES the evidence (CS spread distribution + sqrt-impact percentiles)
and prints it beside the currently-recorded profile, flagging drift, so a human/agent can decide
whether the de-biased committed numbers still hold and edit the CSV deliberately.

    uv run python -m scripts.seed_cost_profiles us          # measure US locally (market_data)
    scripts/fornax 'python -m scripts.seed_cost_profiles cn'  # measure A-share on fornax

The deterministic parts (fee schedule) ARE checked mechanically: it recomputes the amortized
one-way fee from the yaml (commission + half the sell-side stamp tax) and flags if the recorded
fee disagrees."""

from __future__ import annotations

import sys

from quant.config import market_config
from quant.core.cost_model import cost_profile
from research.cost_measurement import impact_at_clip, load_cn, load_us, spread_distribution


def amortized_fee_bps(market: str) -> float:
    """One-way fee from the yaml schedule: per-side commission + sell-side taxes amortized
    over the round-trip (a stamp/tax charged on one side only costs half per one-way leg)."""
    fees = market_config(market).get("fees", {})
    commission = float(fees.get("commission_bps", fees.get("taker_bps", 0.0)) or 0.0)
    sell_only = float(fees.get("stamp_tax_bps", 0.0) or 0.0)
    return commission + sell_only / 2.0


def audit(market: str, high, low, close, volume) -> None:
    p = cost_profile(market)
    sp = spread_distribution(high, low)
    im = impact_at_clip(close, volume, clip_usd=1e7)
    fee = amortized_fee_bps(market)
    print(f"\n===== {market} — recorded vs freshly measured =====")
    print(
        f"  recorded central: fee={p.central.fee_bps}  spread={p.central.spread_bps}  "
        f"impact={p.central.impact_bps}  total={p.central.total_bps:.1f} bps"
    )
    print(
        f"  recorded band:    aggressive={p.aggressive.total_bps:.1f}  "
        f"conservative={p.conservative.total_bps:.1f} bps"
    )
    print(
        f"  measured fee (yaml schedule, amortized): {fee:.2f} bps"
        f"{'  ⚠ DRIFT' if abs(fee - p.central.fee_bps) > 0.5 else ''}"
    )
    if sp:
        print(
            f"  measured CS half-spread p10/p50/p90: {sp['p10']:.1f}/{sp['p50']:.1f}/{sp['p90']:.1f} bps "
            f"(n={sp['n_names']}) — UPPER BOUND (vol-contaminated for liquid names)"
        )
        if p.conservative.spread_bps > sp["p90"] * 1.5:
            print(
                "    ⚠ recorded conservative spread exceeds measured CS p90 — likely too pessimistic"
            )
    if im:
        print(f"  measured sqrt-impact @$10M p50/p90: {im['p50']:.1f}/{im['p90']:.1f} bps")


def main() -> None:
    which = sys.argv[1] if len(sys.argv) > 1 else "us"
    if which == "us":
        audit("us.stock", *load_us())
    elif which == "cn":
        audit("cn.stock", *load_cn())
    else:
        print(f"unknown market {which!r} (us|cn have measurable bars; crypto/fx are dealer-quote)")


if __name__ == "__main__":
    main()
