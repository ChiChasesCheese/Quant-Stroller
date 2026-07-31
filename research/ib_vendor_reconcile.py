"""Does IB's total-return history agree with the vendor the campaign's verdicts were built on?

    uv run python research/ib_vendor_reconcile.py

The tradable trend book — the campaign's best cost-paying, non-beta measurement at Sharpe **0.590**
— was computed on EODHD-derived total-return closes. That number sits close enough to its gate
(~0.60-0.64) that a vendor-sized difference in the input could move it across. Until now there was
nothing to check it against: one vendor is not a measurement, it is a source.

IB's ``ADJUSTED_LAST`` gives a genuinely independent second opinion — different vendor, different
adjustment pipeline, same instruments, 20 years — so this script asks the only question that
matters about it: **would a verdict change if we had used the other one?**

Two comparisons, because they can disagree and the disagreement is the point:

* **returns** — via the repo's existing ``cross_source_reconcile``, which compares close-to-close
  returns rather than price levels on purpose: two vendors with different dividend policies produce
  nearly identical levels and a dividend-sized return divergence on every ex-date, which is exactly
  the error that would corrupt a total-return study while looking harmless on a chart;
* **the signal** — the fraction of days on which the 12-month trend sign agrees. Returns can differ
  materially while the signal never flips, and the signal is what the strategy actually trades. A
  study can survive noisy inputs; it cannot survive inputs that disagree about direction.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.reconcile import cross_source_reconcile

IB_DIR = Path(".baseline_cache/ib/etf")
BASELINE_DIR = Path(".baseline_cache/us/stock")
OUT_JSON = Path("research/ib_vendor_reconcile.json")
LOOKBACK = 252  # the trend study's lookback — the signal comparison must use the real one


def load_ib(sym: str) -> pd.Series | None:
    p = IB_DIR / f"{sym}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["ts"], index_col="ts")
    return df["close"].astype(float).sort_index()


def load_baseline(sym: str) -> pd.Series | None:
    p = BASELINE_DIR / sym / "1d" / "bars.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["ts"], index_col="ts")
    return df["close"].astype(float).sort_index()


def main() -> None:
    syms = sorted(p.stem for p in IB_DIR.glob("*.csv"))
    print(f"{len(syms)} ETFs archived from IB; checking which the EODHD baseline also covers\n")

    rows: list[dict[str, object]] = []
    print(
        f"{'sym':5} {'overlap':>8} {'corr':>8} {'maxdiff':>9} {'ndiv':>5} {'sig agree':>10}  verdict"
    )
    for sym in syms:
        ib, base = load_ib(sym), load_baseline(sym)
        if ib is None or base is None:
            print(f"{sym:5} {'-':>8} {'-':>8} {'-':>9} {'-':>5} {'-':>10}  not in baseline")
            rows.append({"symbol": sym, "status": "not_in_baseline"})
            continue

        # tz-align: the baseline carries tz-aware UTC, IB dates are calendar days
        ib.index = pd.to_datetime(ib.index, utc=True).normalize()
        base.index = pd.to_datetime(base.index, utc=True).normalize()
        # A bare Series is read as returns already — handing it closes silently compares price
        # LEVELS, which correlate at 1.0 between any two vendors of the same instrument and so
        # reports a clean bill of health no matter how badly the adjustments disagree. Frames with
        # a ``close`` column take the intended close-to-close return path.
        rep = cross_source_reconcile(
            ib.rename_axis("ts").to_frame("close").reset_index(),
            base.rename_axis("ts").to_frame("close").reset_index(),
        )

        # signal agreement on the *shared* dates only
        common = ib.index.intersection(base.index)
        sig_ib = (ib.reindex(common).pct_change(LOOKBACK) > 0).astype(int)
        sig_bs = (base.reindex(common).pct_change(LOOKBACK) > 0).astype(int)
        valid = sig_ib.index[LOOKBACK:]
        agree = (
            float((sig_ib.loc[valid] == sig_bs.loc[valid]).mean()) if len(valid) else float("nan")
        )

        rows.append(
            {
                "symbol": sym,
                "status": "compared",
                "verdict": str(rep.verdict),
                "n_overlap": int(rep.n_overlap),
                "correlation": None
                if rep.correlation is None
                else round(float(rep.correlation), 6),
                "max_abs_diff": None
                if rep.max_abs_diff is None
                else round(float(rep.max_abs_diff), 6),
                "n_divergent": int(rep.n_divergent),
                "signal_agreement": round(agree, 4),
                "message": rep.message,
            }
        )
        corr = "n/a" if rep.correlation is None else f"{rep.correlation:8.5f}"
        mad = "n/a" if rep.max_abs_diff is None else f"{rep.max_abs_diff:9.5f}"
        print(
            f"{sym:5} {rep.n_overlap:8d} {corr} {mad} {rep.n_divergent:5d} "
            f"{agree:10.3%}  {rep.verdict}"
        )

    compared = [r for r in rows if r.get("status") == "compared"]
    if compared:
        agrees = [float(r["signal_agreement"]) for r in compared]  # type: ignore[arg-type]
        corrs = [float(r["correlation"]) for r in compared if r["correlation"] is not None]  # type: ignore[arg-type]
        print(
            f"\n{len(compared)} compared: median return correlation {pd.Series(corrs).median():.5f}, "
            f"median 12-month signal agreement {pd.Series(agrees).median():.2%}, "
            f"worst signal agreement {min(agrees):.2%}"
        )
        bad = [r for r in compared if str(r["verdict"]).lower() not in ("ok", "pass")]
        print(f"{len(bad)} of {len(compared)} do not reconcile cleanly on returns")
        for r in bad:
            print(f"   {r['symbol']}: {r['message']}")

    OUT_JSON.write_text(
        json.dumps(
            {"generated": datetime.now(tz=UTC).isoformat(), "rows": rows}, indent=2, default=str
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
