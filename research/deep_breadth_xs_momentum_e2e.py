"""Cross-sectional momentum with BREADTH — 3 asset-class blocks, ~36 names, pre-registered.

    scripts/fornax 'PYTHONPATH=src python research/deep_breadth_xs_momentum_e2e.py'

The axis this tests, and why it was missed
------------------------------------------
`research/deep_country_xs_momentum_e2e.py` ran 12-1 cross-sectional momentum on **11 names**, so
each leg held about four markets. It landed at Sharpe 0.287 against a 0.297 bar — a miss by 0.01.
That study explored the *signal* axis (time-series vs cross-sectional) but never the **breadth**
axis, and Grinold's fundamental law says breadth is not a detail: ``IR ~ IC * sqrt(N)``. Four names
a leg is an enormous amount of idiosyncratic noise on top of whatever edge exists.

The raw zone has **244 INDX series with >=30 years**, not 11. Three of the blocks inside it are
canonical cross-sections that this repo has never tested:

* **18 single-commodity BCOM sub-indices** (natural gas, coffee, wheat, live hogs, soybeans, ...) —
  the Erb-Harvey / Miffre-Rallis universe, where cross-sectional momentum is documented at
  Sharpe 0.5-0.9, the highest of the three;
* **9 S&P 500 GICS sector indices** — a sector-rotation cross-section;
* **9 country equity indices** — the block the previous study used alone.

Why run it at all (the bar was computed first, per the playbook)
---------------------------------------------------------------
Charged conservatively — same family, so 13 cumulative trials — the gate wants Sharpe **0.57-0.58**
on a 33-35 year record (and ~0.60-0.65 if the realized OOS slice is shorter than the panel, as it
was in the trend study). The documented commodity effect is 0.5-0.9. **The ranges overlap, so this
is worth exactly one honest shot** — which is the whole test the playbook prescribes before
spending a trial.

The pre-registration (fixed before the first run; no sweep)
----------------------------------------------------------
**Universe** — three blocks, each defined mechanically, each member needing >=30 years:
``^BCOM[A-Z]{2}$`` / ``^SP500-\\d{2}$`` / the nine country equity indices already declared by the
trend study. Total-return duplicates (``*TR``), aggregates and rates/vol indices are excluded by
those patterns rather than by hand. **Disclosed impurity**: ``BCOMPR`` is Bloomberg's *precious
metals* sub-index — a two-metal aggregate, not a single commodity — and the regex catches it. It is
left in because the rule is mechanical; its effect is one extra name correlated with ``BCOMGO``.

**Signal** — 12-1 momentum ranked **within each block**, long the top third and short the bottom
third of that block, inverse-vol weighted inside each leg; the three blocks then combined at equal
gross. Ranking within asset class and combining across is the Asness-Moskowitz-Pedersen
construction; ranking commodities against equities in one pooled list would compare a natural-gas
return to an S&P sector return, which is a different (and worse-motivated) bet.

**Trial accounting** — one specification, recorded under the existing family ``xs_momentum`` and
charged its full prior history. Widening a universe *after* seeing a near-miss is itself search,
and it is charged as such: this is trial 13, not trial 1.

**Costs** — 3 bps per unit turnover (liquid futures round trip).

What the numbers are NOT
-----------------------
Index levels, not instruments: commodity sub-indices are investable through futures whose roll
yield this series already embeds, while equity sector/country indices are price series without
dividends. Local currency throughout. Closed-market days are held flat and never counted into a
volatility estimate. A PASS here would measure that the premium exists across a broad
cross-section; harvesting it needs the tradable-window check the trend study also owes.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.panel import cross_market_close_panel
from quant.data.raw import raw_exchange_codes
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history
from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

FAMILY = "xs_momentum"
LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/deep_breadth_xs_momentum_results.json")

#: The nine country equity indices the trend study already declared (SPGSCI / NYICDX are not
#: equities and belong to no block here).
COUNTRY = ["GSPC", "N225", "GDAXI", "HSI", "KS11", "TWII", "AORD", "GSPTSE", "AEX"]
#: Mechanical block patterns — no hand-picking inside a block.
BLOCK_PATTERNS = {"commodity": r"BCOM[A-Z]{2}", "sector": r"SP500-\d{2}"}
MIN_YEARS = 30.0
LOOKBACK, SKIP, VOL_WINDOW, HOLDING = 252, 21, 63, 21
FEE_BPS = 3.0


def _block_members(root: Path | str | None = None) -> dict[str, list[str]]:
    """The three blocks, resolved from what the host has actually archived.

    Enumerated with :func:`quant.data.raw.raw_exchange_codes`, not from a symbol list:
    ``raw/eodhd/symbol_lists`` only covers ``US``, so an INDX study has no manifest and the first
    draft of this script silently produced two empty blocks.
    """
    codes = raw_exchange_codes("INDX", root=root)
    blocks: dict[str, list[str]] = {"country": list(COUNTRY)}
    for name, pat in BLOCK_PATTERNS.items():
        rx = re.compile(rf"^{pat}$")
        blocks[name] = sorted(c for c in codes if rx.match(c))
    return blocks


def _leg(score: pd.DataFrame, vol: pd.DataFrame) -> pd.DataFrame:
    """Long top third / short bottom third of one block, inverse-vol inside each leg."""
    valid = score.notna() & vol.notna() & (vol > 0)
    s = score.where(valid)
    n = s.notna().sum(axis=1)
    k = (n / 3.0).clip(lower=1).round()
    rank = s.rank(axis=1, ascending=False)
    longs = rank.le(k, axis=0) & valid
    shorts = rank.gt(n.sub(k), axis=0) & valid
    raw = (longs.astype(float) - shorts.astype(float)) / vol
    raw = raw.where(np.isfinite(raw))
    gross = raw.abs().sum(axis=1).replace(0.0, np.nan)
    return raw.div(gross, axis=0).fillna(0.0)


def make_signal(blocks: dict[str, list[str]]):
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        traded = bundle["traded"].astype(bool)
        rets = close.pct_change(fill_method=None)
        vol = rets.where(traded).rolling(VOL_WINDOW, min_periods=VOL_WINDOW // 2).std().shift(1)
        formation = close.shift(1 + SKIP) / close.shift(1 + SKIP + LOOKBACK) - 1.0

        out = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        live = [b for b, m in blocks.items() if [c for c in m if c in close.columns]]
        for b in live:
            cols = [c for c in blocks[b] if c in close.columns]
            w = _leg(formation[cols], vol[cols]) / float(len(live))  # blocks at equal gross
            out[cols] = out[cols].add(w, fill_value=0.0)
        return out

    return signal


def _decade_table(returns: pd.Series) -> pd.DataFrame:
    rows = []
    for decade, grp in returns.groupby((returns.index.year // 10) * 10):
        sd = float(grp.std())
        rows.append(
            {
                "decade": f"{int(decade)}s",
                "n_days": len(grp),
                "sharpe": float(grp.mean() / sd * np.sqrt(252)) if sd > 0 else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    blocks = _block_members()
    wanted = [c for m in blocks.values() for c in m]
    print("=== blocks (mechanical patterns; >=30y filter applied by the panel builder) ===")
    for b, m in blocks.items():
        print(f"  {b:10} {len(m):3d} declared: {', '.join(m)}")
    if sum(len(m) for m in blocks.values()) < 20:
        raise SystemExit(
            "the INDX exchange is not archived on this host — this study reads the fornax data zone"
        )

    close, traded, audit = cross_market_close_panel(wanted, min_years=MIN_YEARS)
    if close.empty:
        raise SystemExit("no INDX series available on this host")
    kept = {b: [c for c in m if c in close.columns] for b, m in blocks.items()}
    print("\n=== kept after the 30y filter ===")
    for b, m in kept.items():
        print(f"  {b:10} {len(m):3d}: {', '.join(m)}")
    n_names = close.shape[1]
    print(
        f"\npanel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}  "
        f"({len(close) / 252:.1f}y)  breadth {n_names} names vs 11 in the country-only study"
    )

    prior, sr_std = family_history(LEDGER, FAMILY)
    charged = prior + 1
    print(f"\nfamily {FAMILY!r} prior charge: {prior} trials (realized SR std {sr_std})")
    print(
        f"PLANNING estimate — at {charged} cumulative trials and the FULL PANEL "
        f"({len(close) / 252:.1f}y) the bar would be {breakeven_sharpe(charged, len(close)):.3f}; "
        "the gate scores the shorter OOS slice, so the real bar is higher and is reported after "
        "the run\n"
    )

    res = run_experiment(
        make_signal(kept),
        {"close": close, "traded": traded.astype(float)},
        family=FAMILY,
        arm="strategy",
        lookback=LOOKBACK + SKIP + VOL_WINDOW,
        holding=HOLDING,
        n_trials=1,
        fee_bps=FEE_BPS,
        periods_per_year=252,
        ledger_root=LEDGER,
        exp_id="deep_breadth_xs_mom_3block",
        use_ledger_trials=True,
    )
    print(f"verdict {res.verdict}  Sharpe {res.sharpe:+.3f}  MaxDD {res.detail['max_dd']:+.1%}")
    for g in res.gates:
        print(f"  {g.name:26} {g.severity.value:5} {g.message}")

    oos = res.detail["oos_returns"]
    print(f"\nOOS record: {len(oos)} obs ({len(oos) / 252:.1f}y)")
    print(
        f"real bar at {charged} trials x {len(oos) / 252:.1f}y OOS: "
        f"{breakeven_sharpe(charged, len(oos)):.3f}  (measured {res.sharpe:.3f})"
    )
    print(
        f"gate-required length at Sharpe {res.sharpe:.3f}: "
        f"{minimum_gate_length(charged, res.sharpe) / 252:.1f}y"
    )
    print("\n=== Sharpe by decade ===")
    table = _decade_table(oos)
    print(table.to_string(index=False))

    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=252)
    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "blocks": kept,
                "breadth": n_names,
                "audit": audit,
                "charge": {"prior_trials": int(prior), "charged": int(charged)},
                "verdict": res.verdict,
                "sharpe": float(res.sharpe),
                "max_dd": float(res.detail["max_dd"]),
                "cagr": float(metrics.cagr),
                "real_bar": float(breakeven_sharpe(charged, len(oos))),
                "gates": {g.name: g.severity.value for g in res.gates},
                "decades": table.to_dict(orient="records"),
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
