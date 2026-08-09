"""qs-sq7x RUN 3 — reconcile the constant-maturity construction against a *真* CM benchmark.

    PYTHONPATH=src python research/bond_cm_benchmark_recon.py      # needs the raw zone (fornax)

Run 2 (``research/bond_return_construction_recon.py``, PR #648) returned NOT VALIDATED on
US10Y-vs-IEF (corr 0.8639, vol_ratio 1.1185) and pinned *why*: IEF is a **7-10y bucket** whose
implied effective maturity is ~9y, so a 10y par point is necessarily ~12% more volatile
(the vol_ratio leg), and the daily corr leg is dominated by cross-vendor clock offset plus
ETF-vs-curve transient basis rather than by the transform (every refinement of the transform
moved corr by <0.001; the residual telescopes to 0.98 at 21d).

The ticket owner's ruling on run 2's three exits was **(a): swap in a genuinely
constant-maturity total-return benchmark, and change nothing about the gate.**

WHAT WAS SEARCHED FOR THAT BENCHMARK (recorded in full under ``benchmark_search`` in the JSON,
because a negative result is only worth anything if the search is legible):

* **FRED, keyless CSV endpoint** — 30 candidate ids probed directly, then the catalogue walked
  from a known series to its release and categories. FRED's *entire* bond total-return universe
  is category 32413 "BofA Merrill Lynch Total Bond Return Index Values" = **48 series, all
  corporate / high-yield / emerging-market, zero Treasury or government**, and even those are
  truncated to a rolling ~3-year window. Category 32414 "Bond Market Indexes" holds no series
  of its own. FRED's Treasury coverage is the constant-maturity *yield* curve (DGS*) only.
  ==> **a constant-maturity Treasury total-return index does not exist on FRED.**
* ``market_data/macro/`` — UST3M/2Y/5Y/10Y/30Y are yield levels, not returns.
* fornax ``~/dataset`` — cn_futures / cn_options / cn_stock / commodities / crypto_data /
  fx_data / stock_data. No fixed-income total return anywhere.
* the raw zone (``raw/eodhd/eod``) — exchanges CC / FOREX / GBOND / INDX / US. INDX carries the
  yield indices (TNX/FVX/TYX/IRX), not returns.

The one thing that *does* exist is on the US exchange of the raw zone: **F/m's single-bond
Treasury ETFs**. UTEN holds nothing but the most recently auctioned on-the-run 10-year note and
rolls into each new 10-year issue; its underlying index is a current-10-year Treasury index.
That is a constant-maturity 10Y total return — one bond, one tenor, no bucket to drift — which
is precisely the object the transform is trying to reproduce and precisely what IEF is not.

PRE-REGISTRATION FOR THIS RUN (fixed here, in the file, before it was executed once):

* **acceptance pair** = ``US10Y`` constructed with run 2's final model M3 (carry +
  yield-dependent par-bond duration + convexity + roll-down toward US7Y) **vs UTEN** adjusted
  close. Chosen on the instrument's *mandate*, never on any measured statistic.
* **gate, verbatim and unrelaxed**: ``corr >= 0.95`` full sample AND
  ``0.9 <= vol_ratio <= 1.1``.
* **C1, the attribution control, and the one that can sink a pass**: re-measure IEF/TLH/SPTI on
  the *identical* UTEN window. Run 2 already showed corr is regime-dependent (2010s 0.8424 vs
  2020s 0.9494) because corr rises with signal-to-noise, and UTEN only exists from 2022-08 —
  a high-yield-vol era. If IEF also reaches ~0.95 on that window, the improvement is the
  **regime**, not the benchmark, and this run has proved nothing new about the construction.
* **C2, sibling consistency**: the same construction against UTWO/UFIV/UTWY/UTHY at their own
  tenors. A transform that is right is right along the whole curve; a single passing cell out of
  five is a red flag, not a validation.
* **C3**: benchmark-vs-benchmark noise ceiling inside the window.
* **C4**: the horizon curve, as in run 2.

HONEST MULTIPLICITY. This is the **third** benchmark this ticket has been reconciled against
(run 1 TLT, run 2 IEF, run 3 UTEN). Each switch was argued from a mechanism *before* the next
run, and the gate has never moved — but three tries is three tries, and the reader should
discount accordingly. C1 and C2 exist so that discount can be quantified rather than asserted:
C1 says whether the window did the work, C2 says whether one cell did.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bond_return_construction_recon import (
    GATE_CORR,
    GATE_VOL_RATIO,
    ROLL_NEIGHBOUR,
    TRADING_DAYS,
    constant_maturity_return,
    reconcile,
    resample_returns,
)

from quant.data.quality import Severity, audit_bars
from quant.data.raw import raw_bars, raw_has_exchange

# The yield points this run needs: the four acceptance/sibling tenors plus each one's roll
# neighbour, plus the short rate for the excess-return line.
YIELD_POINTS: dict[str, float] = {
    "US3M": 0.25,
    "US1Y": 1.0,
    "US2Y": 2.0,
    "US3Y": 3.0,
    "US5Y": 5.0,
    "US7Y": 7.0,
    "US10Y": 10.0,
    "US20Y": 20.0,
    "US30Y": 30.0,
}

# F/m single-bond Treasury ETFs: each holds ONE on-the-run Treasury and rolls at auction, so
# each is a constant-maturity total return at its stated tenor.
SINGLE_NOTE: dict[str, tuple[str, float]] = {
    "UTWO": ("US2Y", 2.0),
    "UFIV": ("US5Y", 5.0),
    "UTEN": ("US10Y", 10.0),
    "UTWY": ("US20Y", 20.0),
    "UTHY": ("US30Y", 30.0),
}
# Bucket ETFs, carried only as the run-2 comparison arm inside the new window (control C1).
BUCKET: dict[str, str] = {
    "SHY": "1-3y bucket",
    "IEI": "3-7y bucket",
    "IEF": "7-10y bucket",
    "TLH": "10-20y bucket",
    "TLT": "20+y bucket",
    "SPTI": "1-10y bucket",
}
ACCEPT_ETF = "UTEN"
ACCEPT_POINT = "US10Y"

# Every FRED id probed for a constant-maturity Treasury total return, and what came back.
# Kept verbatim so "not available" is checkable rather than claimed.
FRED_PROBE: dict[str, Any] = {
    "endpoint": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=<ID> (keyless, per #641)",
    "found_yields_only": {
        "DGS10": "16134 rows 1962-01-02..2026-08-06, Market Yield ... 10-Year Constant Maturity",
        "DGS5": "16134 rows 1962-01-02..2026-08-06",
        "DGS3MO": "11232 rows 1981-09-01..2026-08-06",
    },
    "found_total_return_but_credit_only": {
        "BAMLCC0A0CMTRIV": "ICE BofA US Corporate — 787 rows, 2023-08-08..2026-08-06 (rolling 3y)",
        "BAMLHYH0A0HYM2TRIV": "ICE BofA US High Yield — 787 rows, same truncated window",
        "BAMLCC4A0710YTRIV": "ICE BofA 7-10 Year US Corporate — 787 rows",
    },
    "probed_404": [
        "BAMLG0Q0TRIV",
        "BAMLG102TRIV",
        "BAMLG202TRIV",
        "BAMLG302TRIV",
        "BAMLG402TRIV",
        "BAMLG502TRIV",
        "BAMLG702TRIV",
        "BAMLG802TRIV",
        "BAMLG0A0TRIV",
        "BAMLUSTTRIV",
        "BAMLCG0A0USTRIV",
        "BAMLTRSYTRIV",
        "BAMLG0Q0USTRIV",
        "USTREASURYTR",
        "USTRI",
        "USTTRI",
        "SPUSTBTR",
        "SPUSTB10YTR",
        "TENYTR",
        "GS10TR",
        "DGS10TR",
        "CMT10TR",
        "WILLTREASURY",
        "IEFTR",
        "TLTTR",
    ],
    "catalogue_walk": {
        "category_32413": (
            "BofA Merrill Lynch Total Bond Return Index Values — 48 series, "
            "0 matching /G0Q|TRSY|TREA|GOV/; every member is corporate, high-yield or EM"
        ),
        "category_32414": "Bond Market Indexes — 0 series of its own, only 32413 beneath it",
        "release_209": "ICE BofA index release — same 48 TRIV series, no government tranche",
    },
    "conclusion": "FRED has NO constant-maturity Treasury total-return index. NOT AVAILABLE there.",
}


def load() -> tuple[pd.DataFrame, pd.DataFrame, list[dict[str, Any]]]:
    if not raw_has_exchange("GBOND") or not raw_has_exchange("US"):
        raise SystemExit("raw zone unreachable (GBOND/US) -- run on fornax or set QUANT_RAW_ROOT")
    audits: list[dict[str, Any]] = []
    yields: dict[str, pd.Series] = {}
    for code in YIELD_POINTS:
        bars = raw_bars("GBOND", code)
        if bars.empty:
            raise SystemExit(f"GBOND/{code} empty")
        # Same ruler policy as run 2: audit_bars' thresholds are calibrated on equity *prices*,
        # and a short-rate LEVEL stepping 0.02 -> 0.04 is a +69% "log return" that is not a
        # defect. Every check is reported; the FAIL raise is armed only on the price series.
        rep = audit_bars(bars, timeframe="1d", source="eodhd", exchange="GBOND")
        audits.append({"series": code, "kind": "yield", **rep.to_dict()})
        s = bars.set_index("ts")["close"].astype(float)
        yields[code] = s[~s.index.duplicated(keep="last")].sort_index()
    prices: dict[str, pd.Series] = {}
    for code in list(SINGLE_NOTE) + list(BUCKET):
        bars = raw_bars("US", code)  # basis="adjusted" -> total return
        if bars.empty:
            raise SystemExit(f"US/{code} empty")
        rep = audit_bars(bars, timeframe="1d", source="eodhd", exchange="US")
        audits.append({"series": code, "kind": "etf", **rep.to_dict()})
        if rep.worst is Severity.FAIL:
            raise SystemExit(f"data audit FAIL on {code}: {rep.to_dict()}")
        s = bars.set_index("ts")["close"].astype(float)
        prices[code] = s[~s.index.duplicated(keep="last")].sort_index()
    return pd.DataFrame(yields).sort_index(), pd.DataFrame(prices).sort_index(), audits


def build(y: pd.DataFrame, point: str, maturity: float) -> pd.Series:
    """Run 2's final model M3 at an arbitrary tenor -- no new free parameters."""
    nb, gap = ROLL_NEIGHBOUR[point]
    return constant_maturity_return(
        y[point],
        maturity,
        convexity=True,
        roll_yield_pct=y[nb],
        roll_maturity_gap=gap,
    )


def main() -> None:
    out: dict[str, Any] = {
        "ticket": "qs-sq7x",
        "run": "recon v3 -- true constant-maturity benchmark (single-bond on-the-run ETFs)",
        "generated_utc": datetime.now(UTC).isoformat(),
        "gate": {"corr_min": GATE_CORR, "vol_ratio": list(GATE_VOL_RATIO)},
        "acceptance_pair_declared_before_run": f"{ACCEPT_POINT} (M3) vs {ACCEPT_ETF}",
        "benchmark_search": FRED_PROBE,
    }
    y, px, audits = load()
    out["audits"] = audits
    ret = px.pct_change(fill_method=None)
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s)
        lines.append(s)

    say("=" * 100)
    say("qs-sq7x  RUN 3 -- constant-maturity construction vs a TRUE constant-maturity benchmark")
    say("=" * 100)
    say("benchmark search: FRED has NO Treasury constant-maturity total-return index.")
    say("  - probed 30 ids on the keyless CSV endpoint; only DGS* yields and ICE BofA CREDIT TRIV")
    say("  - walked the catalogue: cat 32413 (the only bond-TR category) = 48 series, all")
    say("    corporate/HY/EM, none government, and truncated to a rolling ~3y window anyway")
    say("  - market_data/macro = yield levels; fornax ~/dataset = no fixed income; INDX = yields")
    say("  => the only true CM total return reachable is the SINGLE-BOND on-the-run ETF family.")
    say("")
    say(f"yield points : {len(YIELD_POINTS)}  {y.index[0].date()} -> {y.index[-1].date()}")

    say("\ndata audit, every series (audit_bars):")
    for a in audits:
        flagged = [f"{c['name']}={c['severity']}" for c in a["checks"] if c["severity"] != "ok"]
        say(
            f"  {a['series']:<6s} {a['kind']:<5s} worst={a['worst']:<5s} n={a['n_bars']:<6d}"
            f" span={a['span_years']:>5.1f}y  {', '.join(flagged) or 'clean'}"
        )
    say("  Ruler note (unchanged from run 2): short-rate LEVELS trip equity-price thresholds and")
    say("  are reported, never silenced; the FAIL raise is armed on the ETF price series only.")

    # ---- benchmark inventory: coverage, and what maturity each one BEHAVES like -------------
    say("\n" + "-" * 100)
    say("[0] benchmark inventory -- coverage, and implied effective maturity from realized vol")
    say("-" * 100)
    inv: dict[str, Any] = {}
    for code in list(SINGLE_NOTE) + list(BUCKET):
        s = px[code].dropna()
        kind = "single-bond CM" if code in SINGLE_NOTE else BUCKET.get(code, "")
        inv[code] = {
            "kind": kind,
            "n": len(s),
            "start": str(s.index[0].date()),
            "end": str(s.index[-1].date()),
            "ann_vol": round(float(ret[code].std() * np.sqrt(TRADING_DAYS)), 4),
        }
        say(
            f"  {code:<5s} {kind:<16s} n={len(s):<6d} {s.index[0].date()} -> {s.index[-1].date()}"
            f"   ann_vol {inv[code]['ann_vol']:.4f}"
        )
    out["benchmark_inventory"] = inv

    accept_idx = ret[ACCEPT_ETF].dropna().index
    win = (accept_idx[0], accept_idx[-1])
    say(
        f"\n  acceptance window is set by {ACCEPT_ETF}'s own history: {win[0].date()} -> {win[1].date()}"
    )
    say("  (the raw zone's US exchange ends 2026-07-02 -- the EODHD entitlement lapsed 2026-07-31)")

    # ---- implied maturity, so the vol_ratio leg is interpretable ---------------------------
    say("\n" + "-" * 100)
    say("[1] implied effective maturity inside the acceptance window -- the T at which the")
    say("    model's vol matches each benchmark's. Run 2's vol_ratio failure was IEF sitting at")
    say("    ~9y against a 10y par point; a single-bond 10Y fund should sit at ~10y.")
    say("-" * 100)
    implied: dict[str, Any] = {}
    for code in list(SINGLE_NOTE) + list(BUCKET):
        b = ret[code].dropna()
        b = b[(b.index >= win[0]) & (b.index <= win[1])]
        if len(b) < 250:
            implied[code] = {"note": f"only {len(b)}d inside the window"}
            continue
        grid: dict[float, float] = {}
        for t in (
            1.0,
            2.0,
            3.0,
            5.0,
            7.0,
            8.0,
            9.0,
            10.0,
            11.0,
            12.0,
            15.0,
            18.0,
            20.0,
            25.0,
            30.0,
        ):
            src = "US30Y" if t >= 22.0 else "US10Y" if t >= 8.0 else "US5Y" if t >= 3.0 else "US2Y"
            m = reconcile(constant_maturity_return(y[src], t), b)
            if not np.isnan(m.get("corr", np.nan)):
                grid[t] = m["vol_ratio"]
        if not grid:
            implied[code] = {"note": "no overlap"}
            continue
        best_t = min(grid, key=lambda t: abs(grid[t] - 1.0))
        implied[code] = {"implied_maturity_years": best_t, "vol_ratio_there": grid[best_t]}
        say(f"  {code:<5s} implied ~{best_t:>4.1f}y   (vol_ratio {grid[best_t]:.3f})")
    out["implied_maturity_in_window"] = implied

    # ---- THE GATE --------------------------------------------------------------------------
    say("\n" + "=" * 100)
    say(f"[2] PRE-REGISTERED ACCEPTANCE -- {ACCEPT_POINT} constructed (M3) vs {ACCEPT_ETF}")
    say(
        f"    gate (fixed 2026-07-29, never relaxed): corr >= {GATE_CORR} AND"
        f" {GATE_VOL_RATIO[0]} <= vol_ratio <= {GATE_VOL_RATIO[1]}"
    )
    say("=" * 100)
    final = build(y, ACCEPT_POINT, SINGLE_NOTE[ACCEPT_ETF][1])
    verdict = reconcile(final, ret[ACCEPT_ETF].dropna())
    short = y["US3M"].reindex(final.index).ffill().shift(1)
    excess = final - short / (100.0 * TRADING_DAYS)
    ok = bool(
        verdict["corr"] >= GATE_CORR
        and GATE_VOL_RATIO[0] <= verdict["vol_ratio"] <= GATE_VOL_RATIO[1]
    )
    out["acceptance"] = {
        "pair": f"{ACCEPT_POINT} (constructed, M3) vs {ACCEPT_ETF} (adjusted close, total return)",
        **verdict,
        "excess_ann_mean": round(float(excess.mean() * TRADING_DAYS), 5),
        "excess_ann_vol": round(float(excess.std() * np.sqrt(TRADING_DAYS)), 5),
    }
    out["verdict"] = "VALIDATED" if ok else "NOT VALIDATED"
    say(f"  corr        {verdict['corr']:.4f}   (gate >= {GATE_CORR})")
    say(f"  vol_ratio   {verdict['vol_ratio']:.4f}   (gate {GATE_VOL_RATIO})")
    say(
        f"  ann_diff    {verdict['ann_diff']:+.4f}   (ann vol model {verdict['ann_vol_c']:.4f}"
        f" vs bench {verdict['ann_vol_b']:.4f})"
    )
    say(f"  overlap     {verdict['n']} days, {verdict['start']} -> {verdict['end']}")
    say(f"\n  ==> {out['verdict']}")

    # ---- C1: is it the benchmark, or is it the window? --------------------------------------
    say("\n" + "-" * 100)
    say("[3] CONTROL C1 -- the SAME construction against run 2's bucket ETFs on the IDENTICAL")
    say("    window. Run 2 measured IEF over 2009-2026 and got 0.8639 with a 2020s sub-period of")
    say("    0.9494. If IEF now prints ~0.95 here too, then the window (a high-yield-vol era)")
    say("    did the work and the single-bond benchmark proves nothing. This control is the")
    say("    difference between a real result and a window artifact.")
    say("-" * 100)
    c1: dict[str, Any] = {}
    for code, desc in BUCKET.items():
        b = ret[code].dropna()
        b = b[(b.index >= win[0]) & (b.index <= win[1])]
        m = reconcile(final, b)
        c1[code] = {"desc": desc, **m}
        say(
            f"  {ACCEPT_POINT} vs {code:<5s} ({desc:<12s}) corr {m['corr']:.4f}"
            f"  vol_ratio {m['vol_ratio']:.3f}  n={m['n']}"
        )
    m_full = reconcile(final, ret["IEF"].dropna())
    c1["IEF_full_history_run2_pair"] = m_full
    say(
        f"\n  for reference, run 2's pair on its FULL history: IEF corr {m_full['corr']:.4f},"
        f" vol_ratio {m_full['vol_ratio']:.3f}, n={m_full['n']}"
    )
    out["control_c1_same_window_buckets"] = c1

    # ---- C2: does the construction hold along the curve? ------------------------------------
    say("\n" + "-" * 100)
    say("[4] CONTROL C2 -- sibling consistency. Same M3 construction, four other tenors, each")
    say("    against its own single-bond fund. Declared before the run; not selected on.")
    say("-" * 100)
    c2: dict[str, Any] = {}
    for code, (point, mat) in SINGLE_NOTE.items():
        c = build(y, point, mat)
        m = reconcile(c, ret[code].dropna())
        passes = (
            not np.isnan(m.get("corr", np.nan))
            and m["corr"] >= GATE_CORR
            and GATE_VOL_RATIO[0] <= m["vol_ratio"] <= GATE_VOL_RATIO[1]
        )
        c2[code] = {"point": point, "maturity": mat, **m, "passes_gate": bool(passes)}
        if np.isnan(m.get("corr", np.nan)):
            say(f"  {point:<6s} vs {code:<5s}  n={m['n']} -- too short to measure")
            continue
        say(
            f"  {point:<6s} vs {code:<5s}  corr {m['corr']:.4f}  vol_ratio {m['vol_ratio']:.3f}"
            f"  ann_diff {m['ann_diff']:+.4f}  n={m['n']:<5d} {'PASS' if passes else 'fail'}"
        )
    out["control_c2_siblings"] = c2
    n_pass = sum(1 for v in c2.values() if v.get("passes_gate"))
    say(f"\n  {n_pass}/{len(c2)} single-bond tenors clear the same gate.")

    # ---- C3: benchmark noise ceiling ---------------------------------------------------------
    say("\n" + "-" * 100)
    say("[5] CONTROL C3 -- benchmark-vs-benchmark ceiling inside the window. A model cannot beat")
    say("    the agreement two real instruments of the same tenor manage between themselves.")
    say("-" * 100)
    c3: dict[str, Any] = {}
    for a, b in (
        ("UTEN", "IEF"),
        ("UTEN", "SPTI"),
        ("UTWO", "SHY"),
        ("UFIV", "IEI"),
        ("UTWY", "TLH"),
        ("UTHY", "TLT"),
        ("UTEN", "UTWY"),
    ):
        j = pd.concat({"a": ret[a], "b": ret[b]}, axis=1, join="inner").dropna()
        j = j[(j.index >= win[0]) & (j.index <= win[1])] if a == "UTEN" else j
        if len(j) < 250:
            continue
        c3[f"{a}~{b}"] = {"corr": round(float(j["a"].corr(j["b"])), 4), "n": len(j)}
        say(f"  {a:<5s} ~ {b:<5s}  corr {c3[f'{a}~{b}']['corr']:.4f}   n={len(j)}")
    out["control_c3_noise_ceiling"] = c3

    # ---- C4: horizon --------------------------------------------------------------------------
    say("\n" + "-" * 100)
    say("[6] CONTROL C4 -- horizon curve on the acceptance pair. Run 2's residual telescoped")
    say("    from 0.86 (1d) to 0.98 (21d), the signature of a clock offset rather than i.i.d.")
    say("    noise. Whatever is left here should show the same shape, only smaller.")
    say("-" * 100)
    horizon: dict[str, Any] = {}
    b_acc = ret[ACCEPT_ETF].dropna()
    horizon["1d"] = verdict["corr"]
    for k in (5, 21, 63):
        horizon[f"{k}d_overlap"] = reconcile(
            resample_returns(final, k), resample_returns(b_acc, k)
        )["corr"]
        j = pd.concat({"c": final, "b": b_acc}, axis=1, join="inner").dropna()
        nc = (1.0 + j["c"]).groupby(np.arange(len(j)) // k).prod() - 1.0
        nb = (1.0 + j["b"]).groupby(np.arange(len(j)) // k).prod() - 1.0
        horizon[f"{k}d_nonoverlap"] = round(float(nc.corr(nb)), 4)
    say("  " + "  ".join(f"{k}={v:.4f}" for k, v in horizon.items()))
    out["control_c4_horizon"] = horizon

    # ---- yearly decomposition (the window is short; report every year it has) ---------------
    say("\n" + "-" * 100)
    say("[7] per-year decomposition of the acceptance pair (the window is <4y, so a per-decade")
    say("    split would be a single cell -- years are the honest granularity here)")
    say("-" * 100)
    j = pd.concat({"c": final, "b": b_acc}, axis=1, join="inner").dropna()
    years: dict[str, Any] = {}
    for yr, grp in j.groupby(j.index.year):
        if len(grp) < 60:
            continue
        years[str(yr)] = {
            "n": len(grp),
            "corr": round(float(grp["c"].corr(grp["b"])), 4),
            "vol_ratio": round(float(grp["c"].std() / grp["b"].std()), 4),
            "ann_diff": round(float((grp["c"].mean() - grp["b"].mean()) * TRADING_DAYS), 5),
        }
        d = years[str(yr)]
        say(
            f"    {yr}  n={d['n']:<5d} corr {d['corr']:.4f}  vol_ratio {d['vol_ratio']:.3f}"
            f"  ann_diff {d['ann_diff']:+.4f}"
        )
    out["acceptance_by_year"] = years

    say("\n" + "=" * 100)
    say(
        f"VERDICT: {out['verdict']}   ({ACCEPT_POINT} M3 vs {ACCEPT_ETF};"
        f" corr {verdict['corr']:.4f}, vol_ratio {verdict['vol_ratio']:.4f})"
    )
    say("=" * 100)

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    logs = Path("research/logs")
    logs.mkdir(parents=True, exist_ok=True)
    (logs / f"bond_recon_v3_{stamp}.json").write_text(json.dumps(out, indent=2, default=str))
    (logs / f"bond_recon_v3_{stamp}.txt").write_text("\n".join(lines))
    say(f"\nwrote research/logs/bond_recon_v3_{stamp}.{{json,txt}}")


if __name__ == "__main__":
    main()
