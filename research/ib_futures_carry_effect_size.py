"""Cross-market futures carry on the IB archive — an effect size, deliberately not a verdict.

    uv run python research/ib_archive.py --tier b     # first
    uv run python research/ib_futures_carry_effect_size.py

The IB futures archive is 2.85 years deep, and at 2.85 years a single pre-registered trial has to
clear **Sharpe 1.285** — which is *above* the 1.18 that a 20%-a-year target at 15% vol implies. So
this dataset cannot confirm the thing being asked for even if the thing is true. Running a gate on
it and reporting REJECT would be theatre: the sample was never capable of a PASS at any plausible
effect size, and calling that a rejection of carry would be a claim the data cannot support.

So this script measures the **effect size** and then reports, via ``minimum_gate_length``, how long
a sample would have to be for that effect size to clear the bar. Three outcomes are informative and
none of them is a verdict on carry:

* the point estimate is around 0.2-0.4, like most things here → the required length is decades and
  the axis is closed by the same arithmetic that closed the others;
* the point estimate is above 1.2 → carry becomes the first measured candidate in the range a 20%
  target needs, and the required length says how much longer to keep collecting (the archive grows
  in real time, one contract per expiry);
* the point estimate is negative → carry is not there in this window, which is worth knowing but
  says little, because 2.85 years is short enough that a real premium can be absent from it.

**Carry** is measured the way a futures book actually earns it: the annualised slope between the
front contract and the next one out, which is the roll yield a holder of the front collects (or
pays) as it converges to spot. That is the quantity a price index structurally cannot express, and
it is the reason the archive was worth pulling despite being too short to judge.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

ARCHIVE = Path(".baseline_cache/ib/futures")
OUT_JSON = Path("research/ib_futures_carry_effect_size.json")
TOP_N = 4  # long the 4 highest-carry markets, short the 4 lowest
COST_BPS = 3.0


def load_market(sym: str) -> dict[str, pd.Series]:
    """Every archived contract for one market, keyed by its last-trade date.

    Zero-volume bars are dropped. Both ends of a contract's life carry them — a listed-but-untraded
    day prints ``open == high == low == close`` at a stale or settlement price. Carry is a
    *difference between two contracts*, so one stale leg does not produce a small error; it
    produces a slope that is entirely an artefact of the staleness, and the far leg is exactly where
    staleness lives.
    """
    out: dict[str, pd.Series] = {}
    for p in sorted((ARCHIVE / sym).glob("*.csv")):
        df = pd.read_csv(p, parse_dates=["ts"], index_col="ts")
        df = df[df["volume"] > 0]
        s = df["close"].astype(float).sort_index()
        s.index = pd.to_datetime(s.index, utc=True).normalize()
        if len(s) > 20:
            out[p.stem] = s
    return out


def carry_series(contracts: dict[str, pd.Series]) -> pd.Series:
    """Annualised front-to-next slope, per date.

    On each date the front contract is the nearest expiry still trading and the next is the one
    after it. The slope between them, annualised by the gap between their expiries, is the roll
    yield — positive in backwardation (the holder is paid to roll), negative in contango.
    """
    expiries = sorted(contracts)
    rows: dict[pd.Timestamp, float] = {}
    for i in range(len(expiries) - 1):
        front_key, next_key = expiries[i], expiries[i + 1]
        front, nxt = contracts[front_key], contracts[next_key]
        f_exp = pd.Timestamp(front_key, tz="UTC")
        n_exp = pd.Timestamp(next_key, tz="UTC")
        gap_years = (n_exp - f_exp).days / 365.25
        if gap_years <= 0:
            continue
        # This pair is genuinely front/next only between the PREVIOUS expiry and its own. Bounding
        # it by ``< f_exp`` alone is wrong in a way that is easy to miss: expiries are ascending,
        # so a later pair has a *farther* front, and letting it write the earlier dates too would
        # silently replace the correct near-dated carry with a far-dated one on every overlap.
        prev_exp = (
            pd.Timestamp(expiries[i - 1], tz="UTC") if i else pd.Timestamp.min.tz_localize("UTC")
        )
        common = front.index.intersection(nxt.index)
        common = common[(common > prev_exp) & (common < f_exp)]
        if len(common) < 5:
            continue
        slope = (front.loc[common] - nxt.loc[common]) / nxt.loc[common] / gap_years
        for ts, v in slope.items():
            rows[ts] = float(v)
    return pd.Series(rows).sort_index()


def front_returns(contracts: dict[str, pd.Series]) -> pd.Series:
    """Return of holding the front contract, rolled at expiry — no splice-induced jump."""
    expiries = sorted(contracts)
    pieces: list[pd.Series] = []
    for i, key in enumerate(expiries):
        s = contracts[key]
        exp = pd.Timestamp(key, tz="UTC")
        start = pd.Timestamp(expiries[i - 1], tz="UTC") if i else s.index[0]
        seg = s[(s.index > start) & (s.index <= exp)]
        if len(seg) > 2:
            pieces.append(seg.pct_change().dropna())  # returns within one contract only
    return pd.concat(pieces).sort_index() if pieces else pd.Series(dtype=float)


def main() -> None:
    if not ARCHIVE.exists():
        raise SystemExit(f"no archive at {ARCHIVE} — run research/ib_archive.py --tier b first")
    syms = sorted(p.name for p in ARCHIVE.iterdir() if p.is_dir())
    print(f"{len(syms)} markets archived: {' '.join(syms)}\n")

    carries, rets = {}, {}
    for sym in syms:
        contracts = load_market(sym)
        if len(contracts) < 2:
            print(f"  {sym:5} only {len(contracts)} usable contracts — skipped")
            continue
        c, r = carry_series(contracts), front_returns(contracts)
        if c.empty or r.empty:
            print(f"  {sym:5} no overlapping front/next window — skipped")
            continue
        carries[sym], rets[sym] = c, r
        print(
            f"  {sym:5} {len(contracts):3d} contracts  carry {c.index[0].date()}..{c.index[-1].date()}  mean {c.mean():+.3%}"
        )

    if len(carries) < 2 * TOP_N:
        raise SystemExit(
            f"only {len(carries)} markets usable; need >= {2 * TOP_N} for a {TOP_N}v{TOP_N} book"
        )

    carry_df = pd.DataFrame(carries).sort_index()
    ret_df = pd.DataFrame(rets).sort_index().reindex(carry_df.index)
    print(
        f"\npanel: {carry_df.shape[1]} markets x {len(carry_df)} days, "
        f"{carry_df.index[0].date()} -> {carry_df.index[-1].date()} "
        f"({len(carry_df) / 252:.2f} years)"
    )

    # cross-sectional book: long the top-N carry, short the bottom-N, equal weight, held to the
    # next rebalance. Signal is lagged one day — the carry known at close t sizes the position for t+1.
    ranks = carry_df.rank(axis=1, ascending=False)
    n_avail = carry_df.notna().sum(axis=1)
    long = (ranks.le(TOP_N)).astype(float)
    short = (ranks.gt(n_avail.values[:, None] - TOP_N)).astype(float)
    w = (long / TOP_N - short / TOP_N).where(carry_df.notna(), 0.0)
    w = w.shift(1).fillna(0.0)

    gross = (w * ret_df.fillna(0.0)).sum(axis=1)
    turnover = w.diff().abs().sum(axis=1).fillna(0.0)
    net = gross - turnover * COST_BPS / 1e4
    net = net.replace([np.inf, -np.inf], np.nan).dropna()

    ann = float(net.mean() * 252)
    vol = float(net.std(ddof=1) * np.sqrt(252))
    sharpe = ann / vol if vol > 0 else float("nan")
    years = len(net) / 252
    bar = breakeven_sharpe(n_obs=len(net), n_trials=1, periods_per_year=252)
    needed = (
        minimum_gate_length(n_trials=1, sr=sharpe, periods_per_year=252) / 252
        if sharpe > 0
        else float("inf")
    )

    print("\n--- effect size, NOT a verdict ---")
    print(
        f"  net Sharpe            {sharpe:+.3f}   (ann {ann:+.2%}, vol {vol:.2%}, turnover {turnover.mean() * 252:.1f}x)"
    )
    print(f"  sample                {years:.2f} years")
    print(f"  bar at this length    {bar:.3f}  (1 pre-registered trial)")
    print(
        f"  years this SR needs   {needed:.1f}"
        if np.isfinite(needed)
        else "  years this SR needs   never (SR<=0)"
    )
    if np.isfinite(needed):
        print(f"  shortfall             {max(0.0, needed - years):.1f} more years of archive")

    print("\nreading:")
    if sharpe <= 0:
        print("  carry is absent in this window. 2.85 years is short enough that a real premium")
        print("  can be missing from it, so this is not evidence against carry.")
    elif needed <= years:
        print("  the point estimate clears its own bar — but at 1 trial and this length that is a")
        print(
            "  fragile PASS; it should be re-asked as the archive lengthens rather than deployed."
        )
    elif sharpe >= 1.18:
        print("  the point estimate is in the range a 20% target needs. The archive grows one")
        print("  contract per expiry, so the shortfall above is a waiting time, not a wall.")
    else:
        print("  the point estimate is below what a 20% target needs, and the length it would")
        print("  require is longer than the archive will ever be. Same arithmetic that closed")
        print("  the other axes closes this one.")

    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "markets": sorted(carries),
                "years": round(years, 3),
                "net_sharpe": round(sharpe, 4),
                "ann_return": round(ann, 5),
                "ann_vol": round(vol, 5),
                "turnover_ann": round(float(turnover.mean() * 252), 2),
                "bar_at_length": round(bar, 4),
                "years_required": None if not np.isfinite(needed) else round(needed, 2),
                "cost_bps": COST_BPS,
                "top_n": TOP_N,
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
