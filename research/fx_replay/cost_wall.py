"""The FX cost wall — what predictive skill each frequency *requires*, vs what is there.

This runs before any model, and it can only be run now because we finally have both sides
of the book from the same file (``m1q`` quote bars carry a measured ``spread_bps_median``
next to ``close``).

The arithmetic, stated once so the result cannot be argued with later. A strategy that
rebalances every ``h`` with a unit-variance signal of information coefficient ``rho`` earns,
per period, ``rho * sigma_h`` gross, and pays ``c`` for the round trip. Its net annualized
Sharpe is::

    SR(h) = (rho - c / sigma_h) * sqrt(N_h)          N_h = periods per year

Two consequences drive everything below:

* The **break-even IC** is ``rho* = c / sigma_h``. Since ``sigma_h`` scales like ``sqrt(h)``
  and ``c`` does not scale at all, ``rho*`` grows like ``1/sqrt(h)`` — every step up in
  frequency demands proportionally more skill, forever.
* The **cost drag on Sharpe** is ``(c / sigma_h) * sqrt(N_h)``, which grows like ``1/h``.
  Trading ten times faster does not need ten times the skill; it needs ten times the
  *Sharpe headroom*, and headroom is what nobody has.

So we report, per pair per horizon: measured spread, realized volatility, break-even IC, the
IC actually available from a **pre-registered, zero-search** predictor (lag-1 autocorrelation
for the time-series arm; cross-sectional rank IC for the panel arm), and the implied net
Sharpe. No fitting happens anywhere in this file — a REJECT here is structural, and no model
of any capacity can overturn it, because the number it would have to beat is set by the
spread and the volatility alone.

Usage (fornax)::

    python research/fx_replay/cost_wall.py --years 2010 2026 --out research/logs/fx_cost_wall.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from quant.data.fx import foreign_currency, fx_tradeable_universe, usd_per_unit
from quant.data.tick.histdata import default_root
from quant.data.tick.quotes import resample_quote_bars

#: Horizons and their periods-per-year, on the FX 24x5 calendar (~252 trading days,
#: ~24h each — the vendor stream is continuous Sunday 17:00 ET → Friday 17:00 ET).
HORIZONS: dict[str, tuple[str, float]] = {
    "1min": ("1min", 252 * 24 * 60),
    "5min": ("5min", 252 * 24 * 12),
    "15min": ("15min", 252 * 24 * 4),
    "1h": ("1h", 252 * 24),
    "4h": ("4h", 252 * 6),
    "1d": ("1D", 252),
}


def load_m1q(root: Path, pair: str, y0: int, y1: int) -> pd.DataFrame:
    files = sorted((root / pair / "m1q").glob("*.parquet"))
    files = [f for f in files if y0 <= int(f.stem[:4]) <= y1]
    if not files:
        return pd.DataFrame()
    out = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    return out.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)


def ts_arm(bars: pd.DataFrame, ppy: float) -> dict[str, float]:
    """Time-series arm: the only zero-search predictor is the previous bar's return."""
    px = bars.set_index("ts")["close"].astype(float)
    ret = px.pct_change(fill_method=None).dropna()
    if len(ret) < 500:
        return {}
    sigma_bps = float(ret.std() * 1e4)
    # Round-trip cost = one full spread (cross to enter, cross to exit), quote-weighted.
    spread = bars["spread_bps_median"].astype(float)
    weights = bars["n_quotes"].astype(float)
    c_bps = float((spread * weights).sum() / weights.sum())
    rho = float(ret.autocorr(1))
    breakeven = c_bps / sigma_bps if sigma_bps > 0 else float("inf")
    return {
        "n_bars": len(ret),
        "sigma_bps": sigma_bps,
        "spread_bps": c_bps,
        "breakeven_ic": breakeven,
        "available_ic": abs(rho),
        "signed_lag1": rho,
        "headroom": abs(rho) - breakeven,
        "net_sharpe": (abs(rho) - breakeven) * float(np.sqrt(ppy)),
        "gross_sharpe": abs(rho) * float(np.sqrt(ppy)),
    }


def _row_rank_ic(a: pd.DataFrame, b: pd.DataFrame) -> pd.Series:
    """Per-row Spearman IC, vectorized.

    ``DataFrame.corrwith(..., method="spearman")`` calls scipy once per row; at 1-minute
    frequency that is 3.6M scipy calls and the job never finishes. Ranking both frames along
    the row axis and taking a per-row Pearson is the same statistic in two matrix ops."""
    ra = a.rank(axis=1)
    rb = b.rank(axis=1)
    mask = ra.notna() & rb.notna()
    ra, rb = ra.where(mask), rb.where(mask)
    ca = ra.sub(ra.mean(axis=1), axis=0)
    cb = rb.sub(rb.mean(axis=1), axis=0)
    num = (ca * cb).sum(axis=1)
    den = np.sqrt((ca**2).sum(axis=1) * (cb**2).sum(axis=1))
    out = num / den.replace(0.0, np.nan)
    return out.where(mask.sum(axis=1) >= 4)


def xs_arm(panel: pd.DataFrame, cost: pd.Series, ppy: float) -> dict[str, float]:
    """Cross-sectional arm: rank the majors on the previous bar's return, hold one bar.

    Rank IC is computed per timestamp and then averaged — never pooled. A pooled IC over
    (pairs x periods) treats redundant, highly correlated pairs as independent observations,
    which is how the original FX Perceiver adjudication reported an IC of 0.43."""
    # fill_method=None: the default pads NaNs forward, which on an unbalanced panel
    # manufactures runs of exactly-zero returns where a pair simply had no data. That is
    # the same defect PR #502 fixed for the CN panel — a fake-flat return is not a return.
    ret = panel.pct_change(fill_method=None)
    if len(ret) < 500 or ret.shape[1] < 4:
        return {}
    ics = _row_rank_ic(ret.shift(1), ret).dropna()
    if len(ics) < 100:
        return {}
    sigma_bps = float(ret.stack().std() * 1e4)
    c_bps = float(cost.mean())
    rho = float(ics.mean())
    se = float(ics.std() / np.sqrt(len(ics)))
    breakeven = c_bps / sigma_bps if sigma_bps > 0 else float("inf")
    return {
        "n_periods": len(ics),
        "n_pairs": int(ret.shape[1]),
        "sigma_bps": sigma_bps,
        "spread_bps": c_bps,
        "ic_mean": rho,
        "ic_t": rho / se if se > 0 else 0.0,
        "breakeven_ic": breakeven,
        "headroom": abs(rho) - breakeven,
        "net_sharpe": (abs(rho) - breakeven) * float(np.sqrt(ppy)),
        "gross_sharpe": abs(rho) * float(np.sqrt(ppy)),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--years", nargs=2, type=int, default=[2010, 2026])
    ap.add_argument("--out", default="research/logs/fx_cost_wall.json")
    args = ap.parse_args()
    root = Path(args.root) if args.root else default_root()
    y0, y1 = args.years

    pairs = fx_tradeable_universe("g10_major")
    minute: dict[str, pd.DataFrame] = {}
    for p in pairs:
        bars = load_m1q(root, p, y0, y1)
        if bars.empty:
            print(f"  {p}: no data", flush=True)
            continue
        minute[p] = bars
        print(f"  {p}: {len(bars):,} 1-min bars {bars.ts.iloc[0]} → {bars.ts.iloc[-1]}", flush=True)
    if not minute:
        print("no data at all — has fetch_histdata.py run?")
        return 1

    report: dict[str, dict] = {"meta": {"years": [y0, y1], "pairs": sorted(minute)}}
    for name, (freq, ppy) in HORIZONS.items():
        per_pair = {}
        wide: dict[str, pd.Series] = {}
        costs: list[float] = []
        for pair, bars in minute.items():
            agg = resample_quote_bars(bars, freq) if freq != "1min" else bars
            stats = ts_arm(agg, ppy)
            if stats:
                per_pair[pair] = stats
                costs.append(stats["spread_bps"])
            s = agg.set_index("ts")["close"].astype(float)
            wide[foreign_currency(pair)] = usd_per_unit(pair, s)
        panel = pd.DataFrame(wide).sort_index()
        xs = xs_arm(panel, pd.Series(costs), ppy) if costs else {}
        report[name] = {"ts": per_pair, "xs": xs}

        print(f"\n=== {name} (N/yr = {ppy:,.0f}) ===")
        if per_pair:
            df = pd.DataFrame(per_pair).T
            cols = ["n_bars", "sigma_bps", "spread_bps", "breakeven_ic",
                    "available_ic", "headroom", "net_sharpe"]  # fmt: skip
            print(df[cols].round(4).to_string())
        if xs:
            print(f"  XS: IC={xs['ic_mean']:+.4f} (t={xs['ic_t']:.1f}) "
                  f"breakeven={xs['breakeven_ic']:.4f} "
                  f"headroom={xs['headroom']:+.4f} net_SR={xs['net_sharpe']:+.2f}")  # fmt: skip

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=float))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
