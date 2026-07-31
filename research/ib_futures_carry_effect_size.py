"""Cross-market futures carry on the IB archive — through the gate, and reported as an effect size.

    uv run python research/ib_archive.py --tier b     # first
    uv run python research/ib_futures_carry_effect_size.py

The IB futures archive is 2.85 years deep, and at 2.85 years a single pre-registered trial has to
clear **Sharpe 1.285** — above the 1.18 that a 20%-a-year target at 15% vol implies. So this sample
cannot confirm the thing being asked for even if the thing is true.

The first draft of this script concluded from that fact that it should *skip* the gate and report a
diagnostic instead, on the grounds that a REJECT here says nothing about carry. That reasoning was
half right and the half it got wrong is the dangerous half: **the measurement is a trial whether or
not it is recorded**, and a trial that dodges the ledger is exactly the leak the campaign's
cumulative accounting exists to close. Someone measuring futures carry later would inherit an
undercounted family and a bar that is too low.

So it does both, which is strictly more honest than either alone:

* it runs through ``run_experiment`` with ``use_ledger_trials=True``, so the search is **charged**
  and the verdict is recorded like any other;
* and it reports the **effect size** next to ``minimum_gate_length``, so the REJECT that the length
  makes near-certain is read as "the sample is too short to establish this", not as "carry was
  tested and is not there". Those are different claims and only the first is supported.

**Carry** is the annualised slope between the front contract and the next one out — the roll yield a
holder of the front collects in backwardation and pays in contango. That is the quantity a price
index structurally cannot express, and it is why the archive was worth pulling despite its length.
The tradable series each market contributes is the **front contract's own return, rolled at expiry**
— never a spliced price difference, which would inject the roll gap as a fake return.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history, load_ledger
from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

ARCHIVE = Path(".baseline_cache/ib/futures")
OUT_JSON = Path("research/ib_futures_carry_effect_size.json")
FAMILY = "futures_xs_carry"
LEDGER = LedgerRoot.canonical()
TOP_N = 4  # long the 4 highest-carry markets, short the 4 lowest
FEE_BPS = 3.0
HOLD_BARS = 5  # weekly — carry is slow, and daily ranking on 17 markets is pure turnover


def load_market(sym: str) -> dict[str, pd.Series]:
    """Every archived contract for one market, keyed by its last-trade date.

    Zero-volume bars are dropped. Both ends of a contract's life carry them — a listed-but-untraded
    day prints ``open == high == low == close`` at a stale or settlement price. Carry is a
    *difference between two contracts*, so one stale leg does not produce a small error; it produces
    a slope that is entirely an artefact of the staleness, and the far leg is where staleness lives.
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
    """Annualised front-to-next slope, per date."""
    expiries = sorted(contracts)
    rows: dict[pd.Timestamp, float] = {}
    for i in range(len(expiries) - 1):
        front, nxt = contracts[expiries[i]], contracts[expiries[i + 1]]
        f_exp = pd.Timestamp(expiries[i], tz="UTC")
        gap_years = (pd.Timestamp(expiries[i + 1], tz="UTC") - f_exp).days / 365.25
        if gap_years <= 0:
            continue
        # This pair is front/next only between the PREVIOUS expiry and its own. Bounding by
        # ``< f_exp`` alone is wrong in a way that is easy to miss: expiries ascend, so a later pair
        # has a *farther* front, and letting it write the earlier dates would silently replace the
        # correct near-dated carry with a far-dated one on every overlap.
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


#: Sector map for the attribution below. A cross-sectional claim is a claim about a *cross section*;
#: if one sector carries it, the book is that sector's bet wearing seventeen markets' clothes.
SECTOR = {
    "ES": "equity", "NQ": "equity", "RTY": "equity",
    "ZN": "rates", "ZB": "rates", "ZF": "rates",
    "CL": "energy", "NG": "energy",
    "GC": "metals", "HG": "metals",
    "ZC": "ags", "ZS": "ags", "ZW": "ags",
    "EUR": "fx", "GBP": "fx", "JPY": "fx", "AUD": "fx",
}  # fmt: skip


def attribute(carry_df: pd.DataFrame, ret_df: pd.DataFrame) -> dict[str, object]:
    """Split the SAME book's PnL by market — attribution, not a new trial.

    Nothing is re-selected, no weight changes, no parameter is re-picked: this reruns the identical
    weights and asks where the money came from. That distinction matters, because dropping a sector
    and *reporting the better number* would be a second search charged to nobody. Here the drop is
    reported as a diagnostic beside the headline, never in place of it.

    Note the attribution Sharpe is the full-sample book, while the harness scores purged-CV OOS —
    the two are not the same estimator and should not be read as disagreeing. The **shares** are
    what this function is for, and they survive that difference.
    """
    ranks = carry_df.rank(axis=1, ascending=False)
    n_avail = carry_df.notna().sum(axis=1)
    long = ranks.le(TOP_N).astype(float)
    short = ranks.gt(n_avail.to_numpy()[:, None] - TOP_N).astype(float)
    w = (long / TOP_N - short / TOP_N).where(carry_df.notna(), 0.0)
    w = w.iloc[::HOLD_BARS].reindex(w.index).ffill().fillna(0.0).shift(1).fillna(0.0)

    net = w * ret_df.fillna(0.0) - w.diff().abs().fillna(0.0) * FEE_BPS / 1e4
    tot = net.sum(axis=1)
    sr = float(tot.mean() / tot.std(ddof=1) * np.sqrt(252))
    years = len(tot) / 252
    se = 1.0 / np.sqrt(years)  # rough SE of a Sharpe estimate over T years

    contrib = (net.mean() * 252).sort_values(ascending=False)
    total_ann = float(contrib.sum())
    by_sector = contrib.groupby(contrib.index.map(lambda m: SECTOR.get(str(m), "?"))).sum()

    energy_cols = [c for c in net.columns if SECTOR.get(str(c)) == "energy"]
    ex = net.drop(columns=energy_cols).sum(axis=1)
    sr_ex = float(ex.mean() / ex.std(ddof=1) * np.sqrt(252))

    print("\n--- attribution (same book, same weights) ---")
    print(
        f"  full-sample Sharpe {sr:+.3f}, T={years:.2f}y, SE(Sharpe)~{se:.2f}"
        f" => 95% CI roughly [{sr - 1.96 * se:+.2f}, {sr + 1.96 * se:+.2f}]"
    )
    for s, a in by_sector.sort_values(ascending=False).items():
        print(f"    {s!s:8} {a:+8.3%}  {a / total_ann:6.1%} of total")
    print(f"  with the energy legs' PnL removed: Sharpe {sr_ex:+.3f}")
    return {
        "attrib_sharpe_full_sample": round(sr, 4),
        "sharpe_se": round(float(se), 3),
        "by_sector_ann": {str(k): round(float(v), 5) for k, v in by_sector.items()},
        "by_sector_share": {str(k): round(float(v / total_ann), 4) for k, v in by_sector.items()},
        "sharpe_ex_energy": round(sr_ex, 4),
    }


def main() -> None:
    if not ARCHIVE.exists():
        raise SystemExit(f"no archive at {ARCHIVE} — run research/ib_archive.py --tier b first")
    syms = sorted(p.name for p in ARCHIVE.iterdir() if p.is_dir())
    print(f"{len(syms)} markets archived: {' '.join(syms)}\n")

    carries: dict[str, pd.Series] = {}
    rets: dict[str, pd.Series] = {}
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
            f"  {sym:5} {len(contracts):3d} contracts  "
            f"{c.index[0].date()}..{c.index[-1].date()}  mean carry {c.mean():+.3%}"
        )

    if len(carries) < 2 * TOP_N:
        raise SystemExit(f"only {len(carries)} markets usable; need >= {2 * TOP_N}")

    carry_df = pd.DataFrame(carries).sort_index()
    ret_df = pd.DataFrame(rets).reindex(carry_df.index)
    # The engine wants prices. A front-contract return stream cumulated into an index IS the
    # back-adjusted continuous series, and it is built from returns rather than spliced levels
    # precisely so the roll gap never enters as a return.
    close = (1.0 + ret_df.fillna(0.0)).cumprod() * 100.0
    close = close.where(ret_df.notna().cummax())  # keep leading NaNs before a market starts

    years = len(close) / 252
    print(
        f"\npanel: {close.shape[1]} markets x {len(close)} days, "
        f"{close.index[0].date()} -> {close.index[-1].date()} ({years:.2f} years)"
    )
    prior, _ = family_history(LEDGER, FAMILY)
    panel_bar = breakeven_sharpe(n_obs=len(close), n_trials=max(1, prior + 1), periods_per_year=252)
    print(f"prior trials in '{FAMILY}': {prior}; bar at PANEL length = Sharpe {panel_bar:.3f}")
    print("  (not the operative bar — purged CV scores roughly half the panel; see below)")

    def signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """Long the top-N carry, short the bottom-N, equal weight — weights held for HOLD_BARS.

        The book is sampled every HOLD_BARS-th bar and held, so "weekly" is a property of the
        weights rather than a hint to the engine (the trap §6f measured at 0.19 Sharpe).
        """
        c = b["carry"].reindex(b["close"].index)
        ranks = c.rank(axis=1, ascending=False)
        n_avail = c.notna().sum(axis=1)
        long = ranks.le(TOP_N).astype(float)
        short = ranks.gt(n_avail.to_numpy()[:, None] - TOP_N).astype(float)
        w = (long / TOP_N - short / TOP_N).where(c.notna(), 0.0)
        held = w.iloc[::HOLD_BARS].reindex(w.index).ffill().fillna(0.0)
        return held

    res = run_experiment(
        signal,
        bundle={"close": close, "carry": carry_df},
        family=FAMILY,
        lookback=21,
        holding=HOLD_BARS,
        n_trials=1,
        ledger_root=LEDGER,
        exp_id="ib_futures_xs_carry",
        fee_bps=FEE_BPS,
        use_ledger_trials=True,
        stack="alpha",
    )

    sharpe = float(getattr(res, "sharpe", float("nan")))
    verdict = getattr(res, "verdict", "?")
    # THE OPERATIVE BAR IS SET BY THE SCORED SPAN, NOT THE PANEL. Purged CV with embargo scores
    # roughly half the panel, so quoting breakeven_sharpe(len(panel)) understates what the run
    # actually had to clear — here by 0.53 of Sharpe (1.275 vs 1.805). Read it off the result.
    # ``ExperimentResult`` exposes only exp_id/verdict/sharpe/gates/detail, so the scored span comes
    # from the row the run just wrote — the authoritative record, not a re-derivation.
    written = load_ledger(LEDGER)
    row = written[written["exp_id"] == "ib_futures_xs_carry"].tail(1)
    scored_n = (
        int(row["ts_n_obs"].iloc[0])
        if len(row) and pd.notna(row["ts_n_obs"].iloc[0])
        else len(close)
    )
    turnover = float(row["turnover_ann"].iloc[0]) if len(row) else float("nan")
    bar = breakeven_sharpe(n_obs=scored_n, n_trials=max(1, prior + 1), periods_per_year=252)
    needed = (
        minimum_gate_length(n_trials=max(1, prior + 1), sr=sharpe, periods_per_year=252) / 252
        if np.isfinite(sharpe) and sharpe > 0
        else float("inf")
    )

    print(f"\nverdict: {verdict}   net Sharpe {sharpe:+.3f}")
    print(
        f"  scored span {scored_n} bars ({scored_n / 252:.2f}y of the {years:.2f}y panel) "
        f"=> OPERATIVE bar {bar:.3f}"
    )
    print(f"  annualised turnover {turnover:.1f}x at {FEE_BPS}bps")
    attrib = attribute(carry_df, ret_df)
    print("\n--- how to read this ---")
    one_sector_carries_it = (
        float(attrib["sharpe_ex_energy"]) <= 0 < float(attrib["attrib_sharpe_full_sample"])
    )
    if one_sector_carries_it:
        # When the attribution says one sector is the whole book, the length arithmetic below is
        # not just secondary — it is answering a question about a premium that the decomposition
        # says was never measured. Printing both without this branch reads as a contradiction.
        print("  READ THE ATTRIBUTION FIRST: dropping the two energy legs flips the book negative,")
        print("  so the headline is an ENERGY CARRY BET, not a cross-sectional premium across 17")
        print("  markets. The length question is therefore moot: a longer sample would establish")
        print("  the energy bet, not the premium the book claims to harvest. What this measures")
        print(f"  is a 2-market position sized as a 17-market book. (SE ~{attrib['sharpe_se']}")
        print("  on a 2.89-year Sharpe, so even the headline is not distinguishable from zero.)")
    elif not np.isfinite(needed):
        print("  Carry is absent in this window. 2.85 years is short enough that a real premium")
        print("  can be missing from it, so this is NOT evidence against carry.")
    else:
        print(
            f"  This effect size would need {needed:.1f} years to clear the bar; we have {years:.2f}."
        )
        if needed > years:
            print(f"  The REJECT is therefore about LENGTH ({needed - years:.1f} years short), not")
            print(
                "  about the premium. The archive grows one contract per expiry, so re-ask later."
            )
        else:
            print("  It clears its own bar — but on 2.85 years that is fragile; re-ask as the")
            print("  archive lengthens rather than deploying on it.")
    print(f"  A 20%-a-year book at 15% vol is Sharpe 1.18; this sample's bar is {bar:.3f}.")

    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "markets": sorted(carries),
                "years": round(years, 3),
                "prior_trials": prior,
                "net_sharpe": None if not np.isfinite(sharpe) else round(sharpe, 4),
                "verdict": str(verdict),
                "bar_at_length": round(bar, 4),
                "years_required": None if not np.isfinite(needed) else round(needed, 2),
                "attribution": attrib,
                "fee_bps": FEE_BPS,
                "top_n": TOP_N,
                "hold_bars": HOLD_BARS,
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
