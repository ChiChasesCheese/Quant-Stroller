"""qs-sq7x stage 1 — build the pre-registered six-country term-carry panel (runs on fornax).

    PYTHONPATH=src python research/bond_term_carry_prep.py     # needs the raw zone

Stage 1 does everything that requires the raw zone and NOTHING that touches the ledger: it
applies the ticket's mechanical universe rule to GBOND, audits every series it touches, builds
each country's constant-maturity excess return with the construction validated in run 3
(``research/bond_cm_benchmark_recon.py``: US10Y vs UTEN, corr 0.9640, vol_ratio 1.0081), and
writes a flat CSV. Stage 2 (``research/bond_term_carry_e2e.py``) reads that CSV on the laptop
and runs the single pre-registered signal through ``run_experiment`` against the CANONICAL
ledger, so the family charge lands where the rest of the book's charges live.

MECHANICAL UNIVERSE, verbatim from the ticket and applied to the data rather than to the
ticket's own worked example: a country qualifies if it has BOTH a long point (tenor >= 5Y) AND
a short point (tenor <= 1Y), EACH with >= 30 years of history; per country take the
longest-history series on each side. Availability only — never a return, never a Sharpe.

WHAT "30 YEARS OF HISTORY" HAS TO MEAN HERE, and why it is not what the ticket assumed. The
ticket's worked example reads a series' first print as its start (``FR 3M 1989``, ``ES`` not
considered, ``共同起点约 1994 -> 32 年 x 6 国``). GBOND does not work that way. Measured:

* ``ES3M`` prints 1988-09 and 2026-07 — a 37.8-year *span* containing 4918 observations and a
  **17.8-year hole** (1992-12-28 straight to 2010-10-14, a 14.25% -> 1.87% "one-day move").
* ``FR3M`` 1991-12-31 -> 1999-01-04 (**7.0-year hole**), ``FR5Y`` 1991-09 -> 1999-01
  (**7.3y**), ``FR10Y`` 1990-06 -> 1994-02 (**3.7y**).

Span is therefore not history, and a gate whose required Sharpe is solved from T cannot be fed
a T that includes holes. Two pre-declared hygiene rules, applied BEFORE the universe rule, with
every removal recorded in the JSON:

1. **despike** — an isolated print that differs from BOTH neighbours by > 150bp while those two
  neighbours agree within 50bp is a misprint, not a market. **70 across all of GBOND, 12 inside
  the universe this run selects** (CA5Y x10, CA3M x2; the US legs are clean). All unarguable,
  and mostly national holidays written as a zero yield: ``CA5Y 2011-07-01 = 0.000`` (Canada
  Day) between 2.336 and 2.314, ``CA5Y 2014-01-01 = 0.000`` (New Year) between 1.957 and 1.930,
  ``CA3M 1999-05-26 = 9.000`` between 4.470 and 4.570. Elsewhere in GBOND the same rule catches
  ``AU1Y 2025-11-14 = 97.410`` between 3.694 and 3.670, and Italy's Ferragosto/May Day zeros.
  Every removal, in every series, is listed in the JSON under ``inventory[code].spikes_removed``.
2. **segment** — drop everything before the last gap longer than a YEAR. A hole that long is a
  different data regime, not a weekend, and a carry signal computed across one is measuring the
  vendor. Shorter holes keep their history and lose only the single return that spans them
  (``RETURN_GAP_DAYS``), because deleting twenty good years over one three-month outage is a
  worse error than the outage.

Only then is the >= 30y test applied, and "years" is measured as ``n_observations / 252`` —
the repo's own convention (``cross_market_close_panel`` computes ``years = len(bars)/252.0``),
and the only measure that discounts a hole automatically: ES3M's 37.8-year span is 19.5 years
by it, which is what it actually is. The span-based universe the ticket assumed is reported
alongside, so the divergence is legible rather than silent.

The roll-down term needs a shorter point in the SAME country. Taking the nearest one costs
history whenever that point is young (``US7Y`` only starts 2009-02, which would truncate the
United States — the deepest curve in the set — to 17 years). Pre-declared rule: take the
nearest shorter tenor whose cleaned history COVERS at least 95% of the long leg's own cleaned
history, else fall back to the nearest shorter point and accept the truncation. Mechanical,
resolved from coverage only.

**And that rule fails hardest exactly where the data is best.** ``US10Y`` runs from 1980; no
shorter US point covers 95% of it, so ``covering`` is empty and the fallback picks ``US7Y``
anyway — the United States starts in 2009 because of the RULE, not because of the Treasury
market. The mirror problem shows up on Canada: ``CA30Y``'s nearest cleaned point is ``CA5Y``,
so the roll slope is a **25-year chord** used as a local slope at 30 years, whereas run 3 only
ever certified ``gap = 3`` (US10Y←US7Y) and ``gap = 10`` (US30Y←US20Y). Both are listed in the
ideas page's "what a verdict still needs" as things a re-specification must fix; anything built
straight off this stage's CSV inherits them.

THE TRADED SERIES IS M3. Run 3 accepted exactly one construction — carry + yield-dependent
par-bond duration + convexity + roll-down (``research/bond_cm_benchmark_recon.py``, US10Y vs
UTEN: corr 0.9640, vol_ratio 1.0081). This stage builds that one and no other; the ticket's
original formula (fixed D, no convexity, no roll) is not the object that passed the gate, and
run 2 measured the two missing terms at +32bp and +77bp a year on the US 10y — both correlated
with curve slope, i.e. with the signal itself.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bond_return_construction_recon import (
    TRADING_DAYS,
    constant_maturity_return,
)

from quant.data.quality import audit_bars
from quant.data.raw import raw_bars, raw_exchange_codes, raw_has_exchange

MIN_YEARS = 30.0
LONG_MIN_TENOR = 5.0
SHORT_MAX_TENOR = 1.0
DAYS_PER_YEAR = 365.25
SPIKE_DEVIATION_PCT = 1.50  # 150bp from BOTH neighbours
SPIKE_NEIGHBOUR_AGREE_PCT = 0.50  # while those neighbours agree within 50bp
MAX_GAP_DAYS = 365  # a hole of a year or more is a different data regime, not a weekend
RETURN_GAP_DAYS = 10  # a return spanning a longer hole is the vendor's, not the market's
ROLL_COVERAGE = 0.95  # a roll neighbour must cover this much of the long leg

_TENOR = re.compile(r"^([A-Z]{2})(\d+)([MY])$")


def despike(s: pd.Series) -> tuple[pd.Series, list[dict[str, Any]]]:
    """Drop isolated prints that disagree with both neighbours while the neighbours agree."""
    v = s.to_numpy(dtype=float)
    prev, nxt = np.roll(v, 1), np.roll(v, -1)
    bad = np.zeros(len(v), dtype=bool)
    if len(v) > 2:
        inner = slice(1, len(v) - 1)
        bad[inner] = (
            (np.abs(v - prev) > SPIKE_DEVIATION_PCT)[inner]
            & (np.abs(v - nxt) > SPIKE_DEVIATION_PCT)[inner]
            & (np.abs(nxt - prev) < SPIKE_NEIGHBOUR_AGREE_PCT)[inner]
        )
    removed = [
        {
            "date": str(s.index[i].date()),
            "value": float(v[i]),
            "prev": float(prev[i]),
            "next": float(nxt[i]),
        }
        for i in np.flatnonzero(bad)
    ]
    return s[~bad], removed


def last_segment(s: pd.Series) -> tuple[pd.Series, list[dict[str, Any]]]:
    """Keep only the final run with no gap longer than ``MAX_GAP_DAYS``; report every hole >30d."""
    gaps = s.index.to_series().diff().dt.days
    holes = [
        {
            "resumes": str(t.date()),
            "gap_days": int(g),
            "gap_years": round(float(g) / DAYS_PER_YEAR, 2),
        }
        for t, g in gaps[gaps > 30].items()
    ]
    big = gaps[gaps > MAX_GAP_DAYS]
    if len(big):
        s = s[s.index >= big.index[-1]]
    return s, holes


def parse_code(code: str) -> tuple[str, float] | None:
    """``US10Y`` -> ``("US", 10.0)``; ``CA3M`` -> ``("CA", 0.25)``. Non-matching codes dropped."""
    m = _TENOR.match(code)
    if not m:
        return None
    country, num, unit = m.group(1), float(m.group(2)), m.group(3)
    return country, (num / 12.0 if unit == "M" else num)


def main() -> None:
    if not raw_has_exchange("GBOND"):
        raise SystemExit("raw zone unreachable (GBOND) -- run on fornax or set QUANT_RAW_ROOT")
    out: dict[str, Any] = {
        "ticket": "qs-sq7x",
        "stage": "1 (panel build on fornax)",
        "generated_utc": datetime.now(UTC).isoformat(),
        "rule": {
            "min_years": MIN_YEARS,
            "long_min_tenor_years": LONG_MIN_TENOR,
            "short_max_tenor_years": SHORT_MAX_TENOR,
            "pick": "longest history on each side, availability only",
        },
    }
    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s)
        lines.append(s)

    codes = sorted(raw_exchange_codes("GBOND"))
    say("=" * 100)
    say("qs-sq7x stage 1 -- mechanical universe from GBOND")
    say("=" * 100)
    say(f"GBOND carries {len(codes)} series")

    # ---- inventory + hygiene of EVERY candidate, before any selection ----------------------
    inv: dict[str, dict[str, Any]] = {}
    audits: list[dict[str, Any]] = []
    clean: dict[str, pd.Series] = {}
    for code in codes:
        parsed = parse_code(code)
        if parsed is None:
            continue
        country, tenor = parsed
        bars = raw_bars("GBOND", code)
        if bars.empty:
            continue
        s = bars.set_index("ts")["close"].astype(float)
        s = s[~s.index.duplicated(keep="last")].sort_index().dropna()
        if s.empty:
            continue
        span = float((s.index[-1] - s.index[0]).days) / DAYS_PER_YEAR
        s2, spikes = despike(s)
        s3, holes = last_segment(s2)
        clean[code] = s3
        inv[code] = {
            "country": country,
            "tenor": tenor,
            "n_raw": len(s),
            "raw_start": str(s.index[0].date()),
            "end": str(s.index[-1].date()),
            "span_years": round(span, 2),
            "spikes_removed": spikes,
            "holes_over_30d": holes,
            "n_clean": len(s3),
            "clean_start": str(s3.index[0].date()) if len(s3) else None,
            # "years of history" = observations / 252. This is the repo's OWN convention --
            # ``cross_market_close_panel`` computes ``years = len(bars) / 252.0`` -- and it is
            # the only one that discounts a hole automatically: ES3M's 37.8-year span is 19.5
            # years by this measure, which is what it actually is.
            "clean_years": round(len(s3) / 252.0, 2),
            "all_segments_years": round(len(s2) / 252.0, 2),
            "span_minus_clean": round(span - len(s3) / 252.0, 2),
        }
    out["inventory"] = inv
    say(f"parsed {len(inv)} <country><tenor> series")

    n_spikes = sum(len(v["spikes_removed"]) for v in inv.values())
    holed = {k: v for k, v in inv.items() if v["span_minus_clean"] >= 1.0}
    say(f"\nhygiene: {n_spikes} isolated misprints removed; {len(holed)} series lose >=1y to holes")
    for k, v in sorted(inv.items()):
        for sp in v["spikes_removed"]:
            say(
                f"  despike {k:<7s} {sp['date']}  {sp['value']:.3f} between"
                f" {sp['prev']:.3f} and {sp['next']:.3f}"
            )
    say("  series whose SPAN overstates their history (the ticket's T arithmetic reads span):")
    for k, v in sorted(holed.items(), key=lambda kv: -kv[1]["span_years"] + kv[1]["clean_years"]):
        worst = max(
            v["holes_over_30d"],
            key=lambda h: h["gap_years"],
            default={"gap_years": 0.0, "resumes": "-"},
        )
        say(
            f"    {k:<7s} span {v['span_years']:>5.1f}y -> usable {v['clean_years']:>5.1f}y"
            f"  (largest hole {worst['gap_years']:.1f}y, resumes {worst['resumes']})"
        )

    # ---- the rule, applied to CLEAN history, with the span reading shown alongside ----------
    countries = sorted({v["country"] for v in inv.values()})

    def select(metric: str) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        uni: dict[str, dict[str, Any]] = {}
        rej: dict[str, str] = {}
        for c in countries:
            mine = {k: v for k, v in inv.items() if v["country"] == c}
            longs = {
                k: v
                for k, v in mine.items()
                if v["tenor"] >= LONG_MIN_TENOR and v[metric] >= MIN_YEARS
            }
            shorts = {
                k: v
                for k, v in mine.items()
                if v["tenor"] <= SHORT_MAX_TENOR and v[metric] >= MIN_YEARS
            }
            if not longs or not shorts:
                bl = max(
                    (v[metric] for v in mine.values() if v["tenor"] >= LONG_MIN_TENOR), default=0.0
                )
                bs = max(
                    (v[metric] for v in mine.values() if v["tenor"] <= SHORT_MAX_TENOR), default=0.0
                )
                rej[c] = f"longest long {bl:.1f}y / short {bs:.1f}y (need >= {MIN_YEARS:.0f}y both)"
                continue
            lk = max(longs, key=lambda k: longs[k][metric])
            sk = max(shorts, key=lambda k: shorts[k][metric])
            uni[c] = {"long": lk, "short": sk}
        return uni, rej

    # THE UNIVERSE IS NOT ROBUST TO HOW "history" IS COUNTED, and that is the headline of this
    # stage. Three readings, all defensible, reported together because choosing one AFTER seeing
    # that it changes the answer is the exact failure mode this ticket exists to avoid.
    span_uni, _span_rej = select("span_years")
    seg_uni, seg_rej = select("clean_years")
    allseg_uni, _allseg_rej = select("all_segments_years")
    out["universe_variants"] = {
        "A_span_first_to_last_print": {c: v for c, v in span_uni.items()},
        "B_coverage_last_contiguous_segment": {c: v for c, v in seg_uni.items()},
        "C_coverage_all_segments": {c: v for c, v in allseg_uni.items()},
    }
    say("\nUNIVERSE SENSITIVITY -- three readings of the ticket's '>= 30 years of history':")
    say("  A  span (first print -> last print), which is what the ticket's 32y x 6 assumed:")
    say("       " + ", ".join(f"{c}({v['long']}/{v['short']})" for c, v in span_uni.items()))
    say("  B  observations/252 of the LAST CONTIGUOUS segment (a >1y hole restarts the series):")
    say("       " + ", ".join(f"{c}({v['long']}/{v['short']})" for c, v in seg_uni.items()))
    say("  C  observations/252 over ALL segments (a hole costs only its spanning return):")
    say("       " + ", ".join(f"{c}({v['long']}/{v['short']})" for c, v in allseg_uni.items()))
    say(f"  => {len(span_uni)} / {len(seg_uni)} / {len(allseg_uni)} countries.")
    ticket_six = {"US", "FR", "CA", "UK", "DE", "AU"}
    for tag, uni in (("A", span_uni), ("B", seg_uni), ("C", allseg_uni)):
        missing, extra = sorted(ticket_six - set(uni)), sorted(set(uni) - ticket_six)
        say(
            f"     {tag}: {len(uni)} countries; vs the ticket's named six"
            f" (US FR CA UK DE AU) -- missing {missing or 'none'}, extra {extra or 'none'}"
        )
    say("     Reading A DOES return six -- but not the ticket's six (AU fails its own rule, its")
    say("     longest short end is 10.0y; ES takes the seat), and A's T is the inflated one: it")
    say("     counts ES3M as 37.8 years when 17.8 of those are a single hole. So the six-country")
    say("     32-year panel the gate arithmetic was solved from does not exist at that T.")
    say("     B vs C then differ by a factor of two on nothing but a convention for holes -- and")
    say("     C's five countries each clear 30y honestly, which is not far off the spec.")
    universe, rejected = seg_uni, seg_rej

    # roll neighbour: nearest shorter tenor that COVERS the long leg, else nearest shorter
    for c, u in universe.items():
        lk = u["long"]
        long_start = pd.Timestamp(inv[lk]["clean_start"], tz="UTC")
        long_days = max((clean[lk].index[-1] - long_start).days, 1)
        below = {
            k: v for k, v in inv.items() if v["country"] == c and v["tenor"] < inv[lk]["tenor"]
        }
        covering = {
            k: v
            for k, v in below.items()
            if (clean[k].index[-1] - max(pd.Timestamp(v["clean_start"], tz="UTC"), long_start)).days
            >= ROLL_COVERAGE * long_days
        }
        pool = covering or below
        rk = max(pool, key=lambda k: inv[k]["tenor"]) if pool else None
        u.update(
            {
                "long_tenor": inv[lk]["tenor"],
                "long_clean_years": inv[lk]["clean_years"],
                "long_clean_start": inv[lk]["clean_start"],
                "short_tenor": inv[u["short"]]["tenor"],
                "short_clean_years": inv[u["short"]]["clean_years"],
                "short_clean_start": inv[u["short"]]["clean_start"],
                "roll_neighbour": rk,
                "roll_gap_years": (inv[lk]["tenor"] - inv[rk]["tenor"]) if rk else None,
                "roll_clean_start": inv[rk]["clean_start"] if rk else None,
                "roll_covers_long_leg": bool(rk in covering) if rk else False,
            }
        )
    out["universe"] = universe
    out["rejected_countries"] = rejected

    say("\nselected universe (mechanical, availability only, on cleaned history):")
    for c, u in universe.items():
        say(
            f"  {c}  long {u['long']:<6s} ({u['long_tenor']:>5.2f}y, {u['long_clean_years']:.1f}y"
            f" from {u['long_clean_start']})   short {u['short']:<6s}"
            f" ({u['short_tenor']:>4.2f}y, {u['short_clean_years']:.1f}y from"
            f" {u['short_clean_start']})   roll<-{u['roll_neighbour']!s:<6s}"
            f" (from {u['roll_clean_start']}, covers={u['roll_covers_long_leg']})"
        )
    say(f"\nrejected {len(rejected)} countries:")
    for c, why in sorted(rejected.items()):
        say(f"  {c}: {why}")

    # ---- audit every series actually used ----------------------------------------------------
    used: list[str] = []
    for u in universe.values():
        used += [u["long"], u["short"]] + ([u["roll_neighbour"]] if u["roll_neighbour"] else [])
    used = sorted(set(used))
    say("\ndata audit of every series entering the panel (audit_bars, nothing silenced):")
    for code in used:
        rep = audit_bars(raw_bars("GBOND", code), timeframe="1d", source="eodhd", exchange="GBOND")
        d = rep.to_dict()
        audits.append({"series": code, **d})
        flagged = [f"{c['name']}={c['severity']}" for c in d["checks"] if c["severity"] != "ok"]
        say(
            f"  {code:<7s} worst={d['worst']:<5s} n={d['n_bars']:<6d} span={d['span_years']:>5.1f}y"
            f"  {', '.join(flagged) or 'clean'}"
        )
    out["audits"] = audits
    say("  Ruler note (#648 precedent, unchanged): audit_bars' thresholds are calibrated on")
    say("  equity PRICES. A short-rate LEVEL stepping 0.02 -> 0.04 is a +69% 'log return' and a")
    say("  ZIRP-era flat run is a legitimate stale-run flag against the wrong ruler. Every check")
    say("  is reported and none is silenced; the FAIL raise is armed on the RETURN side instead")
    say("  (below), which is the series the strategy actually trades.")

    # ---- panel, on one cross-calendar index ---------------------------------------------------
    # The ticket asks for ``quant.data.panel.cross_market_close_panel``. It CANNOT be used here,
    # and the reason is worth recording rather than routing around silently: that helper calls
    # ``rep.raise_if_failed()`` on every series it keeps, and ``_check_ohlc`` FAILs any bar whose
    # OHLC is <= 0. On a *yield level* that is not a defect — it is the 2015-2022 negative-rate
    # era. Measured on the exact series this universe selects: DE1Y 2092 negative days, FR3M
    # 2127, ES3M 1913, DE10Y 788, UK5Y 199, and US3M 10 (the 2008 and 2020 bill squeezes, both
    # real prints). US10Y, which never went negative, is the only long leg the helper passes.
    # So the helper is a *price*-panel builder with no policy knob for level series, and using
    # it would mean either deleting Europe's entire negative-rate history or editing
    # ``src/quant`` — out of scope for this ticket. What is reproduced below is its documented
    # SEMANTICS, verbatim: forward-fill across the union index (a shut market does not move, so
    # its last print is the correct mark) and carry a ``traded`` mask of each series' OWN
    # sessions, because any time-average — realized vol above all — computed over the
    # forward-filled days would count non-observations and deflate the vol estimate, which is
    # exactly what inflates position size in a risk-scaled book.
    panel_audit = {
        "helper": "quant.data.panel.cross_market_close_panel NOT USED",
        "why": (
            "raise_if_failed() on _check_ohlc, which FAILs OHLC <= 0; on yield LEVELS that flags"
            " the negative-rate era as a defect (DE1Y 2092 / FR3M 2127 / ES3M 1913 / DE10Y 788 /"
            " US3M 10 negative days). No policy knob for level series; src/quant is out of scope."
        ),
        "semantics_reproduced": "union index + ffill close + own-session traded mask",
    }
    frames_close: dict[str, pd.Series] = {code: clean[code] for code in used}
    frames_traded: dict[str, pd.Series] = {
        code: pd.Series(True, index=clean[code].index) for code in used
    }
    union = sorted(set().union(*(set(s.index) for s in frames_close.values())))
    idx = pd.DatetimeIndex(union)
    close = pd.DataFrame({k: v.reindex(idx).ffill() for k, v in frames_close.items()})
    traded = pd.DataFrame(
        {k: v.reindex(idx).fillna(False).astype(bool) for k, v in frames_traded.items()}
    )
    out["panel_audit"] = panel_audit
    say(
        f"\ncross-calendar panel: {close.shape[0]} union sessions x {close.shape[1]} series,"
        f" {close.index[0].date()} -> {close.index[-1].date()}"
    )
    say("  NOTE: cross_market_close_panel could not be used -- it raises on OHLC<=0, which on a")
    say("  yield LEVEL is the negative-rate era, not a defect. Its semantics are reproduced")
    say("  inline (union index + ffill + own-session traded mask); see panel_audit in the JSON.")

    # ---- construct each country's constant-maturity excess return ----------------------------
    # Each country enters the panel on the first date ALL THREE of its inputs exist (long leg,
    # short leg, roll neighbour) -- an unbalanced panel, which is the standard time-series-carry
    # form and is what keeps the United Kingdom's 1994 start from being thrown away to
    # accommodate Germany's. Nothing is back-filled; a country simply has no position before it
    # has data.
    say("\nconstructed excess returns (M3: carry + par-bond duration + convexity + roll):")
    frames: dict[str, pd.Series] = {}
    built: dict[str, Any] = {}
    for c, u in universe.items():
        y_long = close[u["long"]].dropna()
        kw: dict[str, Any] = {"convexity": True}
        if u["roll_neighbour"]:
            kw["roll_yield_pct"] = close[u["roll_neighbour"]]
            kw["roll_maturity_gap"] = u["roll_gap_years"]
        r = constant_maturity_return(y_long, u["long_tenor"], **kw)
        # financing at the short rate quoted the DAY BEFORE -- a same-day rate would peek
        short = close[u["short"]].reindex(r.index).ffill().shift(1)
        excess = (r - short / (100.0 * TRADING_DAYS)).dropna()
        # A return whose two yield observations are more than RETURN_GAP_DAYS apart in the
        # LONG leg's own calendar is the vendor resuming, not the market moving. Drop those
        # single returns (the surrounding history stays).
        own = clean[u["long"]].index
        own_gap = pd.Series(own.to_series().diff().dt.days.to_numpy(), index=own)
        spanning = own_gap.reindex(excess.index).fillna(0.0) > RETURN_GAP_DAYS
        n_spanning = int(spanning.sum())
        excess = excess[~spanning.to_numpy()]
        frames[f"{c}_excess"] = excess
        frames[f"{c}_carry"] = (close[u["long"]] - close[u["short"]]).reindex(excess.index)
        frames[f"{c}_traded"] = traded[u["long"]].reindex(excess.index).astype(float)
        built[c] = {
            "n": len(excess),
            "start": str(excess.index[0].date()),
            "end": str(excess.index[-1].date()),
            "ann_mean": round(float(excess.mean() * TRADING_DAYS), 5),
            "ann_vol": round(float(excess.std() * np.sqrt(TRADING_DAYS)), 5),
            "max_abs_daily": round(float(excess.abs().max()), 5),
            "roll_term": bool(u["roll_neighbour"]),
            "gap_spanning_returns_dropped": n_spanning,
        }
        say(
            f"  {c}: excess n={built[c]['n']:<6d} {built[c]['start']} -> {built[c]['end']}"
            f"  ann_mean {built[c]['ann_mean']:+.4f}  ann_vol {built[c]['ann_vol']:.4f}"
            f"  max|daily| {built[c]['max_abs_daily']:.4f}  gap-returns dropped {n_spanning}"
        )
    out["constructed"] = built

    # ---- the armed check: the RETURN side, which is what the strategy holds -------------------
    bad = {
        c: v
        for c, v in built.items()
        if not np.isfinite(v["ann_vol"]) or v["ann_vol"] <= 0 or v["max_abs_daily"] > 0.25
    }
    if bad:
        raise SystemExit(f"return-side audit FAIL (non-finite / >25% single-day move): {bad}")
    say("\n  return-side audit: every constructed series finite, positive-vol, max daily move")
    say("  under 25%. This is the FAIL raise the yield-level audit could not honestly carry.")

    df = pd.DataFrame(frames).sort_index()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    logs = Path("research/logs")
    logs.mkdir(parents=True, exist_ok=True)
    csv_path = logs / f"bond_term_carry_panel_{stamp}.csv"
    df.to_csv(csv_path)
    out["panel_csv"] = str(csv_path)
    out["panel_shape"] = list(df.shape)
    say("\n" + "=" * 100)
    say("STAGE 2 (the signal) IS NOT RUN, and the reason is a data fact, not a result.")
    say("=" * 100)
    say("The pre-registered signal is a SIX-country time-series carry portfolio over ~32 years,")
    say("and the gate arithmetic that justified the experiment (required Sharpe ~0.42) is solved")
    say("from that T x N. The mechanical rule applied to the data yields 6, 2 or 5 countries")
    say("depending only on how a multi-year hole is counted; the six-country reading is not the")
    say("ticket's six (AU fails its own rule, ES takes the seat) and gets its length from spans")
    say("that contain the holes. The CA/US pair that survives the strictest reading has the")
    say("United States starting in 2009, because its nearest roll point (US7Y) does not exist")
    say("before then -- an artifact of the roll rule, not of the Treasury market.")
    say("")
    say("Picking whichever convention produces the biggest universe, AFTER seeing that the")
    say("convention is what decides it, is the same move this ticket refused twice on the gate.")
    say("Re-specifying the universe is the ticket owner's call. Running the signal anyway would")
    say("also be expensive in a way that does not undo: family bond_carry is at n_trials=2, the")
    say("charge is cumulative, and spending the third on a knowingly under-powered variant")
    say("raises the DSR bar for the correctly-specified run forever. So: no experiment, no")
    say("ledger write, no new exp_id, bond_carry stays at 2.")
    out["stage2"] = {
        "run": False,
        "reason": (
            "pre-registered universe is the ticket's six countries over ~32y; the mechanical"
            " rule yields 6/2/5 depending only on the hole-counting convention, and the"
            " six-country reading is neither the ticket's six (AU out, ES in) nor 32 honest"
            " years (ES3M's span hides a 17.8y hole). Re-specification is the owner's call."
        ),
        "family_trials_unchanged": "bond_carry n_trials=2",
        "no_experiment": True,
        "no_ledger_write": True,
        "no_new_exp_id": True,
    }
    say(f"\nwrote {csv_path}  shape={df.shape}")
    say(f"wrote research/logs/bond_term_carry_prep_{stamp}.{{json,txt}}")
    # Receipts are written LAST, so the committed JSON carries ``stage2`` and the committed TXT
    # carries the verdict. Writing them before the closing section is what truncated run 1's.
    (logs / f"bond_term_carry_prep_{stamp}.json").write_text(json.dumps(out, indent=2, default=str))
    (logs / f"bond_term_carry_prep_{stamp}.txt").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
