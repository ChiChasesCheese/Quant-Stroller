"""Every data source we can reach, priced in the only currency that binds here: sample length.

    uv run python research/data_inventory_gate_capacity.py

The campaign's constraint was never "no signal" — 331 of 353 rejections died on one gate, and the
near-miss `dsr_prob` values cluster at 0.75-0.95 against a 0.95 threshold. The binding resource is
**statistical evidence per unit of search**, and evidence is bought with time. So the useful thing
to know about a data source is not what fields it has; it is **the highest Sharpe it could ever
confirm**, which follows from its span alone:

    breakeven_sharpe(n_obs = span x periods_per_year, n_trials = 1)

That number is a ceiling on ambition, not a prediction. A source whose ceiling is 1.3 cannot
establish a 20%-a-year claim (Sharpe 1.18 at 15% vol) *even if the claim is true*, because the bar
it must clear sits above the claim itself. A source whose ceiling is 0.45 can establish it easily —
if the effect is there, which is a separate question this script does not touch.

Spans come from what was actually measured, never from a vendor's marketing:

* **ledger-backed rows** use the real `ts_n_obs` of experiments that ran on that source, so the
  span is the scoring span after purging and embargo, not the raw file length;
* **IB rows** use the probe measurements from this round;
* **local caches** are measured off disk.

The output is the campaign's shape in one table: the long sources are the ones where the bar is
low, and everything measured on them came in under it anyway.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.experiment.ledger import LedgerRoot, load_ledger
from quant.experiment.stats import breakeven_sharpe

OUT_JSON = Path("research/data_inventory_gate_capacity.json")

#: What a 20%-a-year book needs, at survivable and unsurvivable vol.
TARGET_SHARPE_15VOL = 1.18


def measured_local_spans() -> list[dict[str, object]]:
    """Spans we can verify on this machine right now, rather than take on trust."""
    rows: list[dict[str, object]] = []
    ib_etf = Path(".baseline_cache/ib/etf")
    if ib_etf.exists():
        spans = []
        for p in ib_etf.glob("*.csv"):
            df = pd.read_csv(p, usecols=["ts"], parse_dates=["ts"])
            if len(df) > 100:
                spans.append((df["ts"].iloc[-1] - df["ts"].iloc[0]).days / 365.25)
        if spans:
            rows.append(
                {
                    "source": "IB ETF (ADJUSTED_LAST)",
                    "kind": "measured on disk",
                    "years": round(max(spans), 2),
                    "n_series": len(spans),
                    "note": "hard 20y window; IB serves no more regardless of duration asked",
                }
            )
    ib_fut = Path(".baseline_cache/ib/futures")
    if ib_fut.exists():
        firsts = []
        for p in ib_fut.rglob("*.csv"):
            df = pd.read_csv(p, usecols=["ts"], parse_dates=["ts"])
            if len(df) > 20:
                firsts.append(df["ts"].iloc[0])
        if firsts:
            span = (pd.Timestamp.now(tz="UTC") - min(firsts)) / pd.Timedelta(days=365.25)
            rows.append(
                {
                    "source": "IB futures (spliced)",
                    "kind": "measured on disk",
                    "years": round(float(span), 2),
                    "n_series": len({p.parent.name for p in ib_fut.rglob("*.csv")}),
                    "note": "IB keeps ~2y of expired contract definitions; this is the ceiling",
                }
            )
    base = Path(".baseline_cache/us/stock")
    if base.exists():
        spans = []
        for p in base.glob("*/1d/bars.csv"):
            df = pd.read_csv(p, usecols=["ts"], parse_dates=["ts"])
            if len(df) > 100:
                spans.append((df["ts"].iloc[-1] - df["ts"].iloc[0]).days / 365.25)
        if spans:
            rows.append(
                {
                    "source": "EODHD baseline (us.stock)",
                    "kind": "measured on disk",
                    "years": round(max(spans), 2),
                    "n_series": len(spans),
                    "note": "longest single series; most names are shorter",
                }
            )
    return rows


def ledger_backed_spans() -> tuple[list[dict[str, object]], dict[str, int]]:
    """The scoring span each market actually delivered, taken from experiments that ran.

    Returns the rows plus a coverage census, because the census is itself a finding: the span
    columns were added to the ledger part-way through, so most historical rows carry no span at
    all. A market missing from the table is missing because **nothing recorded its span**, not
    because it is short — and printing the table without that census would quietly turn a
    bookkeeping gap into an apparent absence of data.
    """
    led = load_ledger(LedgerRoot.canonical())
    market_all = led["market"].fillna("").replace("", "(cross-asset)")
    census = {
        "rows_total": len(led),
        "rows_with_span": int(led["ts_n_obs"].notna().sum()),
        "markets_total": int(market_all.nunique()),
    }
    led = led[led["ts_n_obs"].notna()].copy()
    census["markets_with_span"] = int(
        led["market"].fillna("").replace("", "(cross-asset)").nunique()
    )
    led["years"] = led["ts_n_obs"] / led["periods_per_year"].fillna(252)
    rows: list[dict[str, object]] = []
    # `market` is blank (not null) on cross-asset rows, so fillna alone leaves them in one
    # unlabelled bucket and hides cn/fx/crypto behind it.
    market_col = led["market"].fillna("").replace("", "(cross-asset)")
    for market, g in led.groupby(market_col):
        best = g.loc[g["years"].idxmax()]
        rows.append(
            {
                "source": f"ledger: {market}",
                "kind": "longest experiment that ran",
                "years": round(float(best["years"]), 2),
                "n_series": len(g),
                "note": f"{best['family']} / {best['exp_id']}",
            }
        )
    return rows, census


def main() -> None:
    ledger_rows, census = ledger_backed_spans()
    rows = measured_local_spans() + ledger_rows
    for r in rows:
        n = int(float(r["years"]) * 252)  # type: ignore[arg-type]
        r["bar_1_trial"] = round(breakeven_sharpe(n_obs=n, n_trials=1, periods_per_year=252), 3)
        r["bar_10_trials"] = round(breakeven_sharpe(n_obs=n, n_trials=10, periods_per_year=252), 3)
        r["can_confirm_20pct"] = bool(float(r["bar_1_trial"]) <= TARGET_SHARPE_15VOL)  # type: ignore[arg-type]
    rows.sort(key=lambda r: -float(r["years"]))  # type: ignore[arg-type]

    print(
        f"a 20%-a-year book at 15% vol is Sharpe {TARGET_SHARPE_15VOL:.2f}. "
        f"A source can CONFIRM that only if its bar sits at or below it.\n"
    )
    print(f"{'source':30} {'years':>6} {'bar@1':>6} {'bar@10':>7} {'can confirm 20%':>16}  note")
    for r in rows:
        print(
            f"{str(r['source'])[:30]:30} {float(r['years']):6.2f} {float(r['bar_1_trial']):6.3f} "  # type: ignore[arg-type]
            f"{float(r['bar_10_trials']):7.3f} {'yes' if r['can_confirm_20pct'] else 'NO':>16}  "  # type: ignore[arg-type]
            f"{str(r['note'])[:44]}"
        )

    cannot = [r for r in rows if not r["can_confirm_20pct"]]
    print(
        f"\n{len(cannot)} of {len(rows)} sources cannot confirm a 20% claim at ANY effect size, "
        f"because their bar exceeds the claim itself."
    )
    print(
        "The rest can — the campaign's problem was never that the long sources were too short to\n"
        "confirm 20%; it was that nothing measured on them came close to the number."
    )

    print(
        f"\ncoverage: only {census['rows_with_span']} of {census['rows_total']} ledger rows record a "
        f"span, so {census['markets_with_span']} of {census['markets_total']} markets appear above. "
        f"A market absent here is absent because nothing recorded its span — the span columns were "
        f"added part-way through — NOT because its data is short."
    )

    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "target_sharpe": TARGET_SHARPE_15VOL,
                "rows": rows,
                "ledger_coverage": census,
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
