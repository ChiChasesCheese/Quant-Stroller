"""How much chain history does a sell-vol verdict actually need? (qs-y1na.8 / qs-knh4)

The forward Deribit archive crossed 39 dated observations on 2026-08-30 and the standing plan
was to wait for the simulator's 60-day floor (~2026-09-20) and then judge the book. This script
asks the question that plan never asked: **when the floor is reached, is the number it produces
worth anything?**

It does not invent statistics for that. ``quant.experiment.stats`` already prices a track
record in two ways, and both are used here as-is:

* :func:`minimum_track_record_length` — Bailey & Lopez de Prado: observations until an
  annualized Sharpe is significantly above zero, given the returns' skew and kurtosis. The most
  generous reading available: one pre-registered hypothesis, no search charged.
* :func:`minimum_gate_length` — observations until the Sharpe clears **this project's own**
  deflated-Sharpe gate at ``n_trials``. This is the bar a pod must actually pass, and its
  docstring already states the trap being tested here: a wide battery "can demand more history
  than the asset class *has*, and its REJECTs then say nothing about the signal."

What only the real chain can supply is the *shape* of a delta-hedged short straddle's daily
P&L. The moments feed both formulas and both penalise a premium-seller: negative skew and fat
tails lengthen every requirement. So the exploratory book below exists to measure sigma, skew
and kurtosis — quantities a 39-day sample estimates honestly (a dispersion estimate carries
~1/sqrt(2n), about 11% relative error at n=39) — and for nothing else. Its *mean* is not used
anywhere, because that is precisely the quantity 39 days cannot estimate. The simulator stamps
the run ``exploratory``; that flag is asserted, not assumed.

One structural point the tables cannot show. The horizon is denominated in **calendar time**,
not observations: sampling the same book more often does not sharpen the mean. The only two
ways to buy information faster are a larger effect or genuinely independent books — so the
last section measures whether a second coin is a second book, or the same bet twice.

Run:
    PYTHONPATH=src uv run python research/crypto_sellvol_sample_size.py --root <raw-root>
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.cn_option_variance import (
    VERDICT_SPAN_DAYS,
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
from quant.experiment.stats import (
    minimum_gate_length,
    minimum_track_record_length,
)

#: Sharpe levels to solve the horizon for. 0.76 is this pod's own friction-gate estimate
#: (research-log 2026-07-26); 0.67 is the midpoint of the path-replay cross-check (0.64-0.70).
SHARPE_GRID = (0.46, 0.67, 0.76, 1.00, 1.50, 2.00)

#: Confidence the record must reach before the Sharpe counts as real.
CONFIDENCE = 0.95

#: Trial counts to price the horizon at. 1 = a single pre-registered hypothesis (the most
#: generous reading anyone could ask for); 45 = the searches this pod has actually burned
#: (qs-rl86 — they were never charged to a ledger, which is its own open ticket).
TRIAL_GRID = (1, 12, 45)

#: Crypto never closes.
PPY = 365.0


def _load_chain(currency: str, root: str | None) -> tuple[pd.DataFrame, list[str]]:
    store = DeribitOptionChainStore(root)
    if not store.available(currency):
        raise SystemExit(f"no accumulated {currency} chain at {store.root}")
    days = store.days(currency)
    frames = [f for f in (store.read_day(currency, d) for d in days) if not f.empty]
    if not frames:
        raise SystemExit(f"{currency}: no snapshots readable")
    return pd.concat(frames, ignore_index=True), days


def _exploratory_book(snap: pd.DataFrame) -> tuple[pd.Series, dict[str, Any]]:
    """The real structure on the real chain, run below the verdict floor on purpose."""
    tier = measure_spread_tier(snap, name="deribit_measured")
    chain = deribit_harvest_chain(snap)
    spot = chain.groupby("date")["spot"].last().astype(float)
    config = HarvestConfig(
        legs=(LegSpec("C", 0.50, -1), LegSpec("P", -0.50, -1)),
        delta_hedge=True,
        target_ttm_days=7,
        ttm_window_days=(2, 14),
        roll_ttm_days=1,
        margin_rule=DERIBIT_MARGIN,
        hedge_lot=0.0001,
    )
    result = simulate_variance_harvest(
        chain, spot, config, tier=tier, periods_per_year=365, min_span_days=20
    )
    return result.returns, dict(result.diagnostics)


def _report(currency: str, root: str | None) -> dict[str, Any]:
    snap, days = _load_chain(currency, root)
    print(
        f"\n=== {currency}: {len(snap)} observations over {len(days)} days "
        f"({days[0]} -> {days[-1]}) ==="
    )

    rets, diag = _exploratory_book(snap)
    if rets.empty:
        print(f"  no book produced: {diag}")
        return {"currency": currency, "error": diag.get("error")}

    assert diag.get("exploratory") is True, "a sub-floor run must stamp itself exploratory"
    r = rets.to_numpy(float)
    n = len(r)
    sd = float(r.std(ddof=1))
    g3 = float(pd.Series(r).skew())
    g4 = float(pd.Series(r).kurtosis() + 3.0)  # pandas gives EXCESS kurtosis
    sigma_ann = sd * np.sqrt(365.0)
    # relative standard error of a dispersion estimate, iid-normal
    sd_rel_se = 1.0 / np.sqrt(2.0 * (n - 1))

    print(
        f"  exploratory book: n={n} daily returns, rolls={diag.get('n_rolls')}, "
        f"ruined={diag.get('ruined')}"
    )
    print(
        f"  daily sd={sd:.4%} -> annualized sigma={sigma_ann:.1%} "
        f"(+-{sd_rel_se:.0%} rel. SE at n={n})"
    )
    print(
        f"  shape: skew={g3:+.2f}  kurtosis={g4:.2f} (normal=3.00)"
        f"{'  <- short gamma, as expected' if g3 < 0 else ''}"
    )

    print(
        "\n  minimum track record (Bailey & Lopez de Prado), in YEARS of chain, for a single\n"
        f"  pre-registered hypothesis at {CONFIDENCE:.0%} confidence — measured shape vs the\n"
        "  iid-normal textbook figure the shape correction replaces:"
    )
    print("    true Sharpe    years (measured shape)    years (iid-normal)")
    need = []
    for sr in SHARPE_GRID:
        obs = minimum_track_record_length(
            sr, 0.0, prob=CONFIDENCE, skew=g3, kurt=g4, periods_per_year=PPY
        )
        ref = minimum_track_record_length(sr, 0.0, prob=CONFIDENCE, periods_per_year=PPY)
        print(f"    {sr:11.2f}    {obs / PPY:21.1f}    {ref / PPY:18.1f}")
        need.append({"sharpe": sr, "years": obs / PPY, "years_iid": ref / PPY})

    print(
        "\n  and against the gate this project actually runs (deflated Sharpe, charged at\n"
        "  n_trials) — years of chain needed to CLEAR it:"
    )
    header = "    true Sharpe" + "".join(f"   n_trials={t:<4d}" for t in TRIAL_GRID)
    print(header)
    gate = []
    for sr in SHARPE_GRID:
        cells = []
        row: dict[str, Any] = {"sharpe": sr}
        for t in TRIAL_GRID:
            obs = minimum_gate_length(
                t, sr, min_prob=CONFIDENCE, periods_per_year=int(PPY), skew=g3, kurt=g4
            )
            yrs = obs / PPY
            row[f"years_at_{t}_trials"] = yrs
            cells.append("        inf   " if not np.isfinite(yrs) else f"{yrs:11.1f}   ")
        print(f"    {sr:11.2f}" + "".join(cells))
        gate.append(row)

    print(
        f"\n  for scale: the forward archive holds {len(days) / PPY:.2f} years and the\n"
        f"  {VERDICT_SPAN_DAYS}-day simulator floor is {VERDICT_SPAN_DAYS / PPY:.2f} years."
    )

    return {
        "currency": currency,
        "returns": rets,
        "days": len(days),
        "first": days[0],
        "last": days[-1],
        "n_returns": n,
        "daily_sd": sd,
        "sigma_ann": sigma_ann,
        "sd_rel_se": sd_rel_se,
        "skew": g3,
        "kurtosis": g4,
        "gate_years": gate,
        "years_needed": need,
        "diagnostics": {
            k: (float(v) if isinstance(v, (int, float)) else str(v)) for k, v in diag.items()
        },
    }


def _breadth(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Does adding coins buy the horizon back? Only if their books are independent.

    The obvious escape from a long horizon is breadth: run the same structure on N assets and
    the estimator averages down. That only works to the extent the books are uncorrelated. With
    an average pairwise correlation ``rho`` across N equally-weighted books, the effective
    independent count is ``N / (1 + (N-1)*rho)`` — and the horizon shrinks by exactly that.
    """
    streams = {
        r["currency"]: r["returns"] for r in results if isinstance(r.get("returns"), pd.Series)
    }
    if len(streams) < 2:
        return {"note": "need >=2 books to measure breadth"}
    frame = pd.DataFrame(streams).dropna()
    corr = frame.corr()
    pairs = [float(corr.iloc[i, j]) for i in range(len(corr)) for j in range(i + 1, len(corr))]
    rho = float(np.mean(pairs))
    n = len(streams)
    n_eff = n / (1.0 + (n - 1) * rho) if (1.0 + (n - 1) * rho) > 0 else float("inf")

    print("\n=== does breadth buy the horizon back? ===")
    print(f"  overlapping days: {len(frame)}   books: {', '.join(frame.columns)}")
    print(f"  mean pairwise correlation of the daily book returns: rho={rho:+.2f}")
    print(
        f"  effective independent books: {n_eff:.2f} out of {n}"
        f"  -> horizon shrinks {n_eff:.2f}x, not {n}x"
    )
    if rho > 0.5:
        print("  These are one bet wearing two tickers: the same short-gamma exposure to the same")
        print("  crypto vol surface. Adding coins does not manufacture calendar time.")
    return {"rho": rho, "n_books": n, "n_effective": n_eff, "overlap_days": len(frame)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--currencies", default="BTC,ETH")
    parser.add_argument("--root", default=None)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    out: dict[str, Any] = {
        "generated": datetime.now(UTC).isoformat(),
        "confidence": CONFIDENCE,
        "periods_per_year": PPY,
        "verdict_span_days": VERDICT_SPAN_DAYS,
        "results": [],
    }
    for ccy in [c.strip().upper() for c in args.currencies.split(",") if c.strip()]:
        out["results"].append(_report(ccy, args.root))

    out["breadth"] = _breadth(out["results"])

    print("\n=== what this settles ===")
    print(
        "  The 60-day floor was never a statistical threshold — it is the point at which the\n"
        "  simulator consents to emit a number, and the tables above say what that number would\n"
        "  be worth. Waiting for it is not 'nearly there': it reaches a low single-digit percent\n"
        "  of the record the gate asks for.\n"
        "\n"
        "  This is not a claim that the premium is absent. It is a claim about what could be\n"
        "  PROVEN with the history that exists — Deribit's liquid options era is roughly seven\n"
        "  years old, and the requirement has to fit inside it. Three ways out, all of which are\n"
        "  decisions rather than more accumulation:\n"
        "    1. a bigger effect — the horizon falls fast in Sharpe (see the grid);\n"
        "    2. genuine pre-registration — one hypothesis, search charged honestly, which is the\n"
        "       n_trials=1 column and the only column that fits in a seven-year asset class;\n"
        "    3. an openly lower evidentiary bar for this pod than the one US equities clear,\n"
        "       stated as such rather than reached by letting the trial count go unrecorded."
    )

    if args.json_out:
        for res in out["results"]:
            res.pop("returns", None)
        Path(args.json_out).write_text(json.dumps(out, indent=2, default=str))
        print(f"\nWrote {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
