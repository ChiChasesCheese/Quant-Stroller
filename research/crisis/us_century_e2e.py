"""A century of US crises: does the Fisher indicator set actually lead the tops?

    uv run python research/crisis/us_century_e2e.py --stack french
    uv run python research/crisis/us_century_e2e.py --stack full

Why this exists. The previous 逃顶 campaign scored its states on a 2004-2026 US
panel and, because the repo's purged split only tests the back half of a
sequence, never scored 2008 at all. A study of crisis timing that does not
contain the crisis is not a study of crisis timing. Ken French's library is free
and starts in 1926-07, which puts sixteen mechanically-identified crashes in one
sample and makes the question answerable.

Two measurement decisions carry the whole result and were fixed before it:

* **Scoring starts when every axis is warm** (:func:`axes.warm_start`). A
  sample-wide max drawdown on a 1926 series is decided entirely by 1929-32,
  which sits inside the warmup of any slow-moving state; comparing a 200-day
  average against an expanding percentile there measures warmup length, not skill.
* **Drawdown is reported per event, not once.** Sixteen crises are sixteen
  observations; one global maximum is one observation and it is always 1929.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from axes import build_stack, lake_root, warm_start

from quant.alpha.crisis import crisis_state, latched_state
from quant.alpha.crisis.composite import cash_ratio
from quant.alpha.crisis.exposure import (
    compare,
    ma200_exposure,
    near_high_exposure,
    per_event_drawdown,
    vol_target_exposure,
)
from quant.alpha.crisis.forensics import find_events, lead_times, pain_lift

OUT_DIR = Path(__file__).resolve().parent

#: Crashes every account of US market history names. Used **only** to check the
#: mechanical finder found them — never to select, filter or weight events.
FAMOUS_TOPS = {
    "1929 Wall Street": "1929-09",
    "1937 recession": "1937-03",
    "1946 post-war": "1946-05",
    "1962 Kennedy slide": "1961-12",
    "1968-70 bear": "1968-11",
    "1973-74 oil/Nifty Fifty": "1973-01",
    "1980-82 Volcker": "1981-08",
    "1987 Black Monday": "1987-08",
    "2000 dot-com": "2000-03",
    "2007-09 GFC": "2007-10",
    "2020 COVID": "2020-02",
    "2022 inflation": "2022-01",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stack", choices=("french", "macro", "full"), default="french")
    parser.add_argument("--cost-bps", type=float, default=5.0)
    args = parser.parse_args()

    root = lake_root()
    close, components = build_stack(root, args.stack)
    start = warm_start(components, close.index)
    close = close.loc[start:]
    returns = close.pct_change(fill_method=None)
    events = find_events(close, "us", min_depth=0.20)

    memoryless = crisis_state(components, close.index)
    latched = latched_state(components, close.index)
    policies = {
        "ma200": ma200_exposure(close),
        "vol_target": vol_target_exposure(close),
        "near_high": near_high_exposure(close),
        "memoryless": 1.0 - cash_ratio(memoryless, cap=0.6),
        "latched": 1.0 - cash_ratio(latched, cap=0.6),
    }
    # The decisive test. The axes are only worth carrying if they add something
    # the mechanical rule does not already contain, so stack them ON TOP of the
    # best baseline rather than against it. If this does not beat plain ma200,
    # the information is redundant and the honest answer is REJECT.
    policies["ma200_x_latched"] = ma200_exposure(close) * (1.0 - cash_ratio(latched, cap=0.6))

    print(f"stack={args.stack}  axes={len(components.top)}top/{len(components.bottom)}bottom")
    print(f"scoring window {close.index[0].date()} → {close.index[-1].date()}  n={len(close)}")
    print("(states warm up on the full history back to 1926; scoring starts once all are ready)")
    print(f"mechanically-found >=20% drawdowns inside the window: {len(events)}\n")

    found = {e.peak.strftime("%Y-%m") for e in events}
    in_window = {
        k: v for k, v in FAMOUS_TOPS.items() if pd.Period(v).to_timestamp() >= close.index[0]
    }
    missed = [
        name
        for name, month in in_window.items()
        if not any(abs((pd.Period(month) - pd.Period(f, "M")).n) <= 6 for f in found)
    ]
    print(f"famous tops in window: {len(in_window)}; missed by the finder: {missed or 'none'}\n")

    rows = []
    named = {
        **{f"top.{k}": v for k, v in components.top.items()},
        **{f"bottom.{k}": v for k, v in components.bottom.items()},
        "net.memoryless": memoryless,
        "net.latched": latched,
    }
    for name, series in named.items():
        aligned = series.reindex(close.index)
        _, lift_loss = pain_lift(aligned, returns, basis="loss")
        _, lift_dd = pain_lift(aligned, returns, basis="drawdown")
        leads = lead_times(aligned, events)
        rows.append(
            {
                "axis": name,
                "lift_loss": lift_loss,
                "lift_dd": lift_dd,
                "median_lead_d": float(leads["lead_days"].median()) if len(leads) else np.nan,
                "pct_before": float(leads["fired_before_peak"].mean()) if len(leads) else np.nan,
                "on_rate": float((aligned.dropna() > 0).mean()),
            }
        )
    axis_table = pd.DataFrame(rows)
    print("--- forensics: does it fire before the pain? (lift 1.0 = no information) ---")
    print(axis_table.to_string(index=False, float_format=lambda v: f"{v:.2f}"))

    print(f"\n--- exposure over the scoring window ({args.cost_bps:.0f}bps on turnover) ---")
    scores = compare(close, policies["latched"], cost_bps=args.cost_bps, label="latched")
    scores = pd.concat(
        [
            scores,
            compare(close, policies["memoryless"], cost_bps=args.cost_bps, label="memoryless").loc[
                ["memoryless"]
            ],
        ]
    )
    print(
        scores[
            ["cagr", "sharpe", "max_dd", "cvar05", "ulcer", "avg_exposure", "d_max_dd", "d_sharpe"]
        ].to_string(float_format=lambda v: f"{v:.3f}")
    )

    print("\n--- drawdown through each crisis, per policy (this is the real sample) ---")
    per_event = per_event_drawdown(close, policies, events, cost_bps=args.cost_bps)
    print(per_event.to_string(index=False, float_format=lambda v: f"{v:.1%}"))

    wins = {}
    for name in policies:
        better = (per_event[name] > per_event["depth"]).sum()
        wins[name] = (
            int(better),
            len(per_event),
            float((per_event[name] - per_event["depth"]).mean()),
        )
    print("\n--- per-event scorecard: events with a shallower drawdown than buy-and-hold ---")
    for name, (better, total, mean_gain) in wins.items():
        print(f"  {name:<12} {better}/{total} events   mean drawdown reduction {mean_gain:+.1%}")

    payload = {
        "stack": args.stack,
        "scoring_window": [str(close.index[0].date()), str(close.index[-1].date())],
        "n_obs": len(close),
        "n_events": len(events),
        "n_axes": len(components.top) + len(components.bottom),
        "n_trials": len(rows),
        "famous_missed": missed,
        "events": [
            {"peak": str(e.peak.date()), "trough": str(e.trough.date()), "depth": e.depth}
            for e in events
        ],
        "axes": axis_table.replace({np.nan: None}).to_dict(orient="records"),
        "exposure": scores.reset_index().replace({np.nan: None}).to_dict(orient="records"),
        "per_event": per_event.replace({np.nan: None}).to_dict(orient="records"),
        "scorecard": {
            k: {"better": v[0], "total": v[1], "mean_gain": v[2]} for k, v in wins.items()
        },
    }
    out = OUT_DIR / f"us_century_{args.stack}_results.json"
    out.write_text(json.dumps(payload, indent=1, default=str))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
