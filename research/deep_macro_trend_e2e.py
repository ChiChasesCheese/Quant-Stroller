"""Cross-asset time-series momentum on FORTY-SIX years of global indices — pre-registered.

    scripts/fornax 'PYTHONPATH=src python research/deep_macro_trend_e2e.py'

Why re-open a REJECTed family
-----------------------------
``multiasset_tsmom`` is already in the ledger at Sharpe 0.139 (REJECT). This is not a second
sweep of it — it is the weak-lead protocol's step 3, "fix the known measurement bias before
re-testing", and the bias here is the sample:

* the prior run used **12 Yahoo ETFs over 2007-2025** (19 years, and the OOS slice of that);
* the raw lake has held **global equity indices back to 1927** (`GSPC`), 1965 (`N225`),
  1970 (`SPGSCI`, `TWII`), 1980 (`GDAXI`) — archived and never once used for research.

That matters because the binding constraint on this whole research programme is *evidence per
unit of search*, not signal. Inverting ``deflated_sharpe_gate`` for sample length
(:func:`quant.experiment.stats.minimum_gate_length`) prices it exactly:

===========  ==============  ===========  ==========
history      1 trial         12 trials    30 trials
===========  ==============  ===========  ==========
13 years     SR 0.60         SR 0.92      SR 1.03
19 years     SR 0.50         SR 0.76      SR 0.85
46 years     SR 0.32         SR 0.44      SR 0.49
===========  ==============  ===========  ==========

A 19-year window demands Sharpe 0.76 from a single sleeve at a modest 12-trial charge. The
documented cross-asset trend premium is a 0.3-0.6 Sharpe effect. **It was never testable on the
sample it was tested on** — the REJECT said nothing about the signal. Forty-six years is the
first sample on which this family's own effect size is inside the gate's reach.

The pre-registration (fixed before the first run; no sweep)
----------------------------------------------------------
**Universe** — one headline index per country/asset from ``raw/eodhd/eod/INDX``, chosen by
*longest history*, subject to >=35 years. The country mapping is declared in :data:`UNIVERSE`
below from the tickers' known identity, so the selection uses external knowledge and never a
return. Redundant US large-cap variants (``DJI``/``SP100``/``OEX``/``MID``/``DJA``/``NYA``) are
excluded by the one-per-country rule, not by performance.

**Signal** — Moskowitz-Ooi-Pedersen (2012) as published, one specification, no parameters
searched: sign of the trailing 12-month return, position scaled by inverse realized volatility
so each market carries equal risk, rebalanced monthly. ``n_trials=1``; the family's prior
charge is added on top by ``family_history`` (``use_ledger_trials=True``).

**Costs** — 3 bps per unit turnover, the round-trip commission+slippage of a liquid index
future. Deliberately not the 1 bp a large fund would pay.

What the numbers are NOT
-----------------------
1. ``INDX`` series are **price indices, not instruments**. A fully-collateralized long futures
   position earns roughly ``price return + (dividend yield - financing rate)``; those two
   roughly cancel for equity indices over this era, so a price-return series is a fair proxy for
   the *shape* of a futures return but understates its level by that spread. This experiment
   therefore measures **whether the premium exists**, and the tradable-window ETF test is what
   measures whether we can harvest it. Both are required; the project had only ever run the
   second.
2. Local currency throughout — i.e. the FX-hedged futures equivalent, not a USD investor's
   unhedged return.
3. Closed-market days are held flat (zero return), never forward-filled *into* a volatility
   estimate: each market's vol is measured on its own trading days, because a panel of
   non-overlapping holiday calendars otherwise reports a spuriously low volatility and hence a
   spuriously large position.

Carry re-judgement (qs-kuuy.9, 2026-10-12) — same exp_id, 0 new trials
---------------------------------------------------------------------
Note 1 above was never computed, and the first recorded row charged nothing (0.606) while the
idea page charged 4% on net exposure with no dividend credit (0.421) — a convention neither of
its own two caveats supports. This script now charges each leg by its OWN asset class through
:class:`quant.core.financing.CarryConvention` (built by
:func:`quant.data.index_carry.indx_carry_convention`): equity price indices pay the short rate
and earn their dividend (``TR - price`` where a TR sibling is archived, else a country ETF's
distribution yield); the DAX is already a total-return index; the GSCI is a SPOT index, so it
earns ``TR - spot`` (collateral + roll); the dollar index earns the USD-minus-basket rate
differential and pays no financing. The short rate is UST3M spliced with ``INDX/IRX`` before
1990-01-09. Universe, window, signal, parameters and the 3 bps cost are untouched; the row is
re-written under the SAME exp_id, so the family charge excludes it and no trial is added.

Pre-registered decision (written before the run): **PASS** needs net Sharpe >= 0.46 AND
``gate_deflated_sharpe == ok`` at the honest cumulative family charge AND ``ts_alpha_sharpe > 0``
— and the >= 0.46 call must not flip across the pre-1990 rate choice (IRX / 4% default / UST3M
back-filled) or across the missing-dividend bracket (unmeasured equity credit at 0% / 2% / 4%).
If it flips on either, the verdict is **UNDECIDED pending pre-1990 DTB3 + per-leg dividend
yields**, never PASS. Below 0.46 on every arm: the deployment bar is not met.

Data re-judgement (qs-2ytu.7, ``--data qs-2ytu.7``) — same exp_id, 0 new trials
-------------------------------------------------------------------------------
The two bracketed inputs are now measured from the raw zone (:mod:`quant.data.raw_carry`): the
pre-1990 rate is FRED ``DTB3`` converted to the bond-equivalent basis UST3M uses, and the
unmeasured equity dividends are filled per leg, fill-only, by
``indx_carry_convention(history=True)`` (Shiller / French country / ``INDX/HSIDV``). The decision
arms collapse to that one rate x the residual bracket (only KS11 / TWII pre-2001 and the first
GSPTSE months stay unmeasured). Pre-registration: ``research/pods/podV_carry_data/README.md``.
The default ``--data qs-kuuy.9`` reproduces the earlier run's data exactly.

Annualisation (qs-5sph, ``--annualise``) — same exp_id, 0 new trials
--------------------------------------------------------------------
The panel's index is the UNION of eleven markets' sessions. Other markets' holidays and the
Saturday sessions that Asian markets traded until 1989-2001 are all bars, so the panel runs
about 280 bars per calendar year, not 252. Every Sharpe, the DSR benchmark conversion, the
net-exposure financing accrual, the breakeven bar and the decade table are therefore annualised
at ONE number measured from the data: the scored OOS window's realised bars per calendar year
(:func:`quant.core.clock.realized_periods_per_year`). The same number applies to every arm.
``--annualise 252`` reproduces the runs recorded before the fix (qs-kuuy.9 #730,
qs-2ytu.7 #738). Pre-registration: ``research/pods/podY_annualise/README.md``.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.clock import realized_periods_per_year
from quant.core.financing import CarryConvention, FinancingCharge, financing_charge
from quant.data.index_carry import indx_carry_convention, irx_short_rate
from quant.data.macro.rates import short_rate_series
from quant.data.panel import cross_market_close_panel
from quant.data.raw_carry import dtb3_short_rate
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import precompute_experiment, run_experiment
from quant.experiment.ledger import LedgerRoot, family_history, load_ledger
from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

FAMILY = "multiasset_tsmom"
EXP_ID = "deep_macro_trend_mop2012"
LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/deep_macro_trend_results.json")
CARRY_JSON = Path("research/deep_macro_trend_carry_results.json")
DEPLOY_BAR = 0.46  # the deployment bar the ticket's margin (0.146) is measured against
RECORDED_GROSS = 0.606  # the first ledger row: no financing, no credit
DOCS_NET = 0.421  # docs/ideas/cross-asset-trend.md: 4% on net exposure, no dividend credit
UST3M_START = pd.Timestamp("1990-01-09", tz="UTC")

#: One headline series per country / asset, longest history wins. Declared from the tickers'
#: known identity — never from a return — so the universe is not a hidden search dimension.
UNIVERSE: dict[str, str] = {
    "GSPC": "US equity",
    "N225": "Japan equity",
    "GDAXI": "Germany equity",
    "HSI": "Hong Kong equity",
    "KS11": "Korea equity",
    "TWII": "Taiwan equity",
    "AORD": "Australia equity",
    "GSPTSE": "Canada equity",
    "AEX": "Netherlands equity",
    "SPGSCI": "Commodities",
    "NYICDX": "US dollar",
}
MIN_YEARS = 35.0
LOOKBACK = 252  # 12-month trend
VOL_WINDOW = 63  # ~3-month realized vol
HOLDING = 21  # monthly rebalance
FEE_BPS = 3.0  # liquid index future, round trip


def _load() -> tuple[pd.DataFrame, pd.DataFrame, dict[str, dict[str, object]]]:
    """``(close, traded, audit)`` via the data layer's cross-calendar panel builder.

    The calendar seam (forward-fill the close across other markets' holidays, but keep each
    series' own session mask so volatility is never measured on the inserted zeros) is a
    data-correctness rule, not a strategy choice — so it lives in
    :func:`quant.data.panel.cross_market_close_panel`, not here. Research code may not read the
    raw zone at all (`tests/data/test_layer_discipline.py`), and the first draft of this script
    did exactly that; moving the logic down also means the next cross-calendar study inherits
    the handling instead of re-deriving it.
    """
    close, traded, audit = cross_market_close_panel(list(UNIVERSE), min_years=MIN_YEARS)
    if close.empty:
        raise SystemExit(
            "the INDX exchange is not archived on this host — this study reads the fornax data "
            "zone (scripts/fornax 'PYTHONPATH=src python research/deep_macro_trend_e2e.py')"
        )
    for code, info in audit.items():
        if not info.get("kept"):
            print(f"  {code:8} dropped — {info.get('reason', 'n/a')}")
            continue
        print(
            f"  {code:8} {info['years']:5.1f}y  {info['start']} -> data-audit {info['audit']}"
            + (f" {info['warn_checks']}" if info.get("warn_checks") else "")
        )
    if close.shape[1] < 5:
        raise SystemExit(
            f"only {close.shape[1]} series cleared the {MIN_YEARS:g}y rule — not a cross-asset study"
        )
    return close, traded, audit


def tsmom(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """MOP-2012 time-series momentum: 12-month trend sign, inverse-vol scaled, gross-normalized.

    Causal by construction: the trend at ``t`` compares ``close[t-1]`` with ``close[t-1-252]``
    and the vol uses returns through ``t-1``, so nothing in the weight for ``t`` was unknown at
    the close of ``t-1``; the engine then lags the whole book one more bar.
    """
    close = bundle["close"]
    traded = bundle["traded"].astype(bool)
    rets = close.pct_change(fill_method=None)
    # Volatility on each market's own sessions only — a holiday's inserted zero is not a
    # realized observation, and counting it deflates vol and inflates the position.
    own = rets.where(traded)
    vol = own.rolling(VOL_WINDOW, min_periods=VOL_WINDOW // 2).std().shift(1)
    trend = np.sign(close.shift(1) / close.shift(1 + LOOKBACK) - 1.0)
    w = trend / vol.replace(0.0, np.nan)
    w = w.where(np.isfinite(w))
    gross = w.abs().sum(axis=1).replace(0.0, np.nan)
    return w.div(gross, axis=0).fillna(0.0)


def _decade_table(returns: pd.Series, ppy: int) -> pd.DataFrame:
    """Sharpe by decade — the decay question a 46-year sample exists to answer.

    A premium that is real in 1980-2000 and gone after 2010 is a finding, not a strategy: the
    full-sample verdict would then be carried by an era we cannot trade. Every decade is
    annualised at the SAME scored-window ``ppy`` as the headline, with no per-decade re-fit,
    so a decade Sharpe stays comparable with the headline it decomposes.
    """
    rows = []
    for decade, grp in returns.groupby((returns.index.year // 10) * 10):
        sd = float(grp.std())
        rows.append(
            {
                "decade": f"{int(decade)}s",
                "n_days": len(grp),
                "sharpe": float(grp.mean() / sd * np.sqrt(ppy)) if sd > 0 else float("nan"),
                "total_return": float((1 + grp).prod() - 1),
            }
        )
    return pd.DataFrame(rows)


#: Harness kwargs shared by every run. ``periods_per_year`` is deliberately NOT here: it is
#: measured from the scored window in :func:`main` (qs-5sph), never hard-coded.
COMMON: dict[str, Any] = {
    "lookback": LOOKBACK + VOL_WINDOW,
    "holding": HOLDING,
    "fee_bps": FEE_BPS,
}
#: ``realised`` (qs-5sph, the default) or ``252`` (the convention of every run before the fix).
ANNUALISE = ("realised", "252")
LEGACY_PPY = 252
#: Unmeasured equity-dividend credit bracket (annual). Sensitivity only — the ledger row charges
#: an unmeasured credit as zero and reports its coverage; nothing is imputed there.
DIV_FILLS = (0.0, 0.02, 0.04)


def annualisation(index: pd.DatetimeIndex, convention: str = ANNUALISE[0]) -> int:
    """The ONE ``periods_per_year`` this study annualises at, for the scored window ``index``.

    ``realised``: bars per calendar year measured on ``index`` (qs-5sph). ``252``: legacy."""
    if convention == "252":
        return LEGACY_PPY
    if convention != "realised":
        raise ValueError(f"annualise must be one of {ANNUALISE}, got {convention!r}")
    return realized_periods_per_year(index)


def _sharpe(r: pd.Series, ppy: int) -> float:
    r = r.dropna()
    if len(r) < 2:
        return float("nan")
    return float(compute_metrics((1 + r).cumprod(), periods_per_year=ppy).sharpe)


def _rates(index: pd.DatetimeIndex, *, dtb3: bool = False) -> dict[str, tuple[pd.Series, str]]:
    """The three pre-1990 choices the abstain clause is about. UST3M is identical after 1990.

    ``dtb3=True`` (qs-2ytu.7) adds the measured one: FRED DTB3 on the bond-equivalent basis.
    """
    irx = irx_short_rate(index).dropna()
    spliced = short_rate_series(index, splice=(irx, "irx") if len(irx) else None)
    plain = short_rate_series(index)
    measured = plain[0].where(index >= UST3M_START)
    bfill = (measured.bfill().fillna(plain[0]), "ust3m(bfill pre-1990)")
    out = {"irx": spliced, "default": plain, "bfill": bfill}
    if dtb3:
        bill = dtb3_short_rate(index).dropna()
        if not len(bill):
            raise SystemExit("raw/fred/DTB3.csv is not archived on this host — run on fornax")
        out["dtb3"] = short_rate_series(index, splice=(bill, "dtb3bey"))
    return out


def _fill_equity(conv: CarryConvention, fill: float) -> CarryConvention:
    if fill == 0.0 or conv.credit is None:
        return conv
    credit = conv.credit.copy()
    for c in credit.columns:
        if conv.class_of(str(c)) == "equity_price":
            credit[c] = credit[c].fillna(fill)
    return dataclasses.replace(conv, credit=credit)


def _fill_fx(conv: CarryConvention, fill: float) -> CarryConvention:
    """Report-only: an unmeasured fx_spot differential at ``fill`` instead of zero."""
    if conv.credit is None:
        return conv
    credit = conv.credit.copy()
    for c in credit.columns:
        if conv.class_of(str(c)) == "fx_spot":
            credit[c] = credit[c].fillna(fill)
    return dataclasses.replace(conv, credit=credit)


def _dsr(net: pd.Series, charge: tuple[int, float | None], ppy: int) -> float:
    """P(real) at the SAME honest family charge the headline is gated at — so an arm's verdict
    can be told apart from the family's grown charge."""
    g = deflated_sharpe_gate(net, charge[0], periods_per_year=ppy, trials_sr_std=charge[1])
    return float(g.detail.get("prob", float("nan")))


def _arm(
    gross: pd.Series, ch: FinancingCharge, charge: tuple[int, float | None], ppy: int
) -> dict[str, Any]:
    net = (gross - ch.cost.reindex(gross.index).fillna(0.0)).astype(float)
    return {
        "sharpe": _sharpe(net, ppy),
        "dsr_prob": _dsr(net, charge, ppy),
        "sharpe_pre1990": _sharpe(net[net.index < UST3M_START], ppy),
        "sharpe_1990on": _sharpe(net[net.index >= UST3M_START], ppy),
        "drag_ann": ch.drag_ann,
        "credit_ann": ch.credit_ann,
        "mean_rate": ch.mean_rate,
        "convention": ch.convention,
        "source": ch.source,
    }


def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--ledger",
        default=None,
        help="scratch ledger dir (family charge still reads canonical); default: canonical",
    )
    ap.add_argument(
        "--data",
        choices=("qs-kuuy.9", "qs-2ytu.7"),
        default="qs-kuuy.9",
        help="qs-kuuy.9 = the bracketed run as recorded; qs-2ytu.7 = DTB3 + dividend history",
    )
    ap.add_argument("--out", default=None, help=f"results JSON (default {CARRY_JSON})")
    ap.add_argument(
        "--annualise",
        choices=ANNUALISE,
        default=ANNUALISE[0],
        help="realised = scored window's bars per calendar year (qs-5sph); 252 = legacy",
    )
    args = ap.parse_args(argv)
    ledger = LedgerRoot.scratch(args.ledger) if args.ledger else LEDGER
    measured = args.data == "qs-2ytu.7"
    out_json = Path(args.out) if args.out else CARRY_JSON

    print("=== universe (pre-registered: one index per country/asset, >=35y, longest wins) ===")
    close, traded, audit = _load()
    print(
        f"\npanel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}  "
        f"({len(close) / LEGACY_PPY:.1f}y at 252/yr; "
        f"{(close.index[-1] - close.index[0]).days / 365.25:.1f} calendar years)"
    )
    bundle = {"close": close, "traded": traded.astype(float)}

    prior, sr_std = family_history(ledger, FAMILY, exclude_exp_id=EXP_ID)
    print(f"family {FAMILY!r} prior charge (excl. {EXP_ID}): {prior} trials (SR std {sr_std})")
    # --- 1. the gross book (no financing, no credit) and its held weights -----------------
    # Only ``oos`` / ``oos_weights`` are read off this run. Neither depends on the
    # annualisation (financing_rate=0), so it can run before ``ppy`` is measured.
    pre = precompute_experiment(
        tsmom,
        bundle,
        family=FAMILY,
        n_trials=1,
        exp_id=EXP_ID,
        financing_rate=0.0,
        periods_per_year=LEGACY_PPY,
        **COMMON,
    )
    gross, held = pre.oos, pre.oos_weights
    idx = pd.DatetimeIndex(gross.index)
    # qs-5sph: ONE annualisation for every number below, measured on the scored window.
    ppy = annualisation(idx, args.annualise)
    bpy = (len(idx) - 1) / ((idx[-1] - idx[0]).total_seconds() / (365.25 * 86400.0))
    print(f"annualise={args.annualise}: periods_per_year {ppy} (scored window {bpy:.2f} bars/yr)")
    print(f"gross OOS Sharpe {_sharpe(gross, ppy):+.3f} (recorded {RECORDED_GROSS} at 252)")
    pre1990 = float((idx < UST3M_START).mean())
    print(f"OOS {idx[0].date()} -> {idx[-1].date()}; {pre1990:.1%} of bars before UST3M starts")

    # --- 2. every convention on the same held book ----------------------------------------
    rates = _rates(idx, dtb3=measured)
    for k, (r, lab) in rates.items():
        print(
            f"  rate[{k}] {lab}: mean {float(r.mean()):.4f}, pre-1990 mean "
            f"{float(r[idx < UST3M_START].mean()):.4f}"
        )
    base = indx_carry_convention(list(close.columns), idx)
    hist = indx_carry_convention(list(close.columns), idx, history=True) if measured else base
    charge = (prior + 1, sr_std)

    def per_leg(r: pd.Series, conv: CarryConvention, book: pd.Series = gross) -> dict[str, Any]:
        ch = financing_charge(held, idx, periods_per_year=ppy, annual_rate=r, carry=conv)
        return _arm(book, ch, charge, ppy)

    arms: dict[str, dict[str, Any]] = {
        "as_recorded_gross": {"sharpe": _sharpe(gross, ppy), "dsr_prob": _dsr(gross, charge, ppy)}
    }
    arms["net_exposure@flat4%"] = _arm(
        gross, financing_charge(held, idx, periods_per_year=ppy, annual_rate=0.04), charge, ppy
    )
    for k, (r, _lab) in rates.items():
        arms[f"net_exposure@{k}"] = _arm(
            gross, financing_charge(held, idx, periods_per_year=ppy, annual_rate=r), charge, ppy
        )
        for fill in DIV_FILLS:
            arms[f"per_leg@{k}/div_fill{fill:.0%}"] = per_leg(r, _fill_equity(base, fill))
    if measured:
        r = rates["dtb3"][0]
        for fill in DIV_FILLS:  # the qs-2ytu.7 decision arms
            arms[f"decide:per_leg@dtb3/history/residual{fill:.0%}"] = per_leg(
                r, _fill_equity(hist, fill)
            )
        for fx in (-0.02, 0.02):  # report-only: the unmeasured dollar-index differential
            arms[f"report:per_leg@dtb3/history/residual0%/dxy{fx:+.0%}"] = per_leg(
                r, _fill_fx(hist, fx)
            )
    print(f"\n=== net Sharpe by convention (same held book; DSR at {charge[0]} trials) ===")
    for name, a in arms.items():
        extra = (
            f"  drag {a['drag_ann']:+.4f}/yr credit {a['credit_ann']:+.4f}/yr  "
            f"pre-1990 {a['sharpe_pre1990']:+.3f}  1990+ {a['sharpe_1990on']:+.3f}"
            if "drag_ann" in a
            else ""
        )
        print(f"  {name:52} {a['sharpe']:+.3f}  P(real) {a['dsr_prob']:.3f}{extra}")

    # --- 3. the headline, written under the SAME exp_id -----------------------------------
    rate, rate_label = rates["dtb3" if measured else "irx"]
    headline_conv = hist if measured else base
    carry = dataclasses.replace(
        headline_conv, sources={**headline_conv.sources, "rate": rate_label}
    )
    res = run_experiment(
        tsmom,
        bundle,
        family=FAMILY,
        arm="strategy",
        n_trials=1,  # ONE pre-registered specification; prior charge added by family_history
        ledger_root=ledger,
        exp_id=EXP_ID,
        use_ledger_trials=True,
        financing_rate=rate,
        carry=carry,
        periods_per_year=ppy,
        **COMMON,
    )
    row = load_ledger(ledger).query("exp_id == @EXP_ID").iloc[-1]
    print(f"\nverdict {res.verdict}  Sharpe {res.sharpe:+.3f}  MaxDD {res.detail['max_dd']:+.1%}")
    for g in res.gates:
        print(f"  {g.name:26} {g.severity.value:5} {g.message}")
    legs = res.detail["financing"]["legs"] or {}
    print("\n=== per-leg carry record (what the ledger row carries) ===")
    for leg, rec in legs.items():
        print(f"  {leg:8} {json.dumps(rec, sort_keys=True, default=str)}")
    folds = res.detail.get("folds")
    fold_sharpes = [float(x) for x in folds.sharpes] if folds is not None else []
    worst = (
        {"idx": int(folds.worst_idx), "sharpe": fold_sharpes[folds.worst_idx]}
        if folds is not None and folds.worst_idx >= 0
        else None
    )
    if folds is not None:
        print("\n=== folds (harness geometry) ===")
        for (a, b), sh in zip(folds.spans, fold_sharpes, strict=True):
            print(f"  {a.date()} -> {b.date()}  Sharpe {sh:+.3f}")
        print(f"  worst fold {worst}")

    oos = res.detail["oos_returns"]
    n_eff = int(row["n_trials_effective"])
    need = breakeven_sharpe(n_eff, len(oos), periods_per_year=ppy)
    gate_len = minimum_gate_length(n_eff, res.sharpe, periods_per_year=ppy) / ppy
    print(
        f"\nn_trials_effective {n_eff}; real bar at that charge x "
        f"{len(oos) / ppy:.1f}y OOS: {need:.3f}  (measured {res.sharpe:.3f}); "
        f"gate-required length {gate_len:.1f}y"
    )
    print("\n=== Sharpe by decade (per-leg carry) ===")
    table = _decade_table(oos, ppy)
    print(table.to_string(index=False))

    # --- 3b. 2x cost on the headline convention (report; same book, fee 6 bps) -------------
    cost2x: dict[str, Any] | None = None
    if measured:
        pre2 = precompute_experiment(
            tsmom,
            bundle,
            family=FAMILY,
            n_trials=1,
            exp_id=EXP_ID,
            financing_rate=0.0,
            periods_per_year=ppy,
            **{**COMMON, "fee_bps": 2 * FEE_BPS},
        )
        cost2x = {"fee_bps": 2 * FEE_BPS, **per_leg(rate, hist, pre2.oos.reindex(idx))}
        print(
            f"\n2x cost ({2 * FEE_BPS:g} bps): net Sharpe {cost2x['sharpe']:+.3f}  "
            f"P(real) {cost2x['dsr_prob']:.3f}"
        )

    # --- 4. the pre-registered decision ---------------------------------------------------
    prefix = "decide:" if measured else "per_leg@"
    sens = {k: a["sharpe"] for k, a in arms.items() if k.startswith(prefix)}
    above = {k: v >= DEPLOY_BAR for k, v in sens.items()}
    # the abstain clause covers the research gate too: if the DSR call itself flips across the
    # pre-1990 rate / missing-dividend arms, the conclusion hinges on exactly what we lack
    dsr_pass = {k: a["dsr_prob"] >= 0.95 for k, a in arms.items() if k.startswith(prefix)}
    gate_ok = str(row.get("gate_deflated_sharpe")) == "ok"
    alpha = float(row.get("ts_alpha_sharpe", float("nan")))
    head_ok = res.sharpe >= DEPLOY_BAR and gate_ok and alpha > 0
    pending = (
        "KS11/TWII pre-2001 dividend yields"
        if measured
        else "pre-1990 DTB3 + per-leg dividend yields"
    )
    if len(set(above.values())) > 1 or len(set(dsr_pass.values())) > 1:
        decision = f"UNDECIDED pending {pending}"
    elif not gate_ok:
        decision = "REJECT (research gate, robust across carry arms)"
    elif all(above.values()) and head_ok:
        decision = "PASS"
    elif not any(above.values()):
        decision = "BELOW_DEPLOY_BAR"
    else:
        decision = "REJECT (ts_alpha_sharpe <= 0)"
    print(
        f"\nDECISION {decision}: headline {res.sharpe:+.3f} vs bar {DEPLOY_BAR}; "
        f"sensitivity range {min(sens.values()):+.3f}..{max(sens.values()):+.3f}; "
        f"gate_deflated_sharpe={row.get('gate_deflated_sharpe')} ts_alpha_sharpe={alpha:+.3f}"
    )

    payload = {
        "generated": datetime.now(tz=UTC).isoformat(),
        "ticket": args.data,
        "annualisation": {
            "convention": args.annualise,
            "periods_per_year": ppy,
            "scored_bars_per_calendar_year": bpy,
            "ledger_periods_per_year": int(row.get("periods_per_year", ppy)),
        },
        "family": FAMILY,
        "exp_id": EXP_ID,
        "ledger": {"path": str(ledger.path), "scope": ledger.scope},
        "universe": {k: v for k, v in UNIVERSE.items() if k in close.columns},
        "audit": audit,
        "oos": {
            "start": str(idx[0].date()),
            "end": str(idx[-1].date()),
            "n_bars": len(idx),
            "calendar_years": (idx[-1] - idx[0]).days / 365.25,
            "bars_per_calendar_year": len(idx) / ((idx[-1] - idx[0]).days / 365.25),
            "pre_ust3m_share": pre1990,
        },
        "charge": {
            "prior_trials": int(prior),
            "n_trials_effective": int(row["n_trials_effective"]),
            "trials_sr_std": sr_std,
            "required_sharpe": need,
        },
        "rates": {k: lab for k, (_r, lab) in rates.items()},
        "carry_sources": dict(headline_conv.sources),
        "headline": {
            "verdict": res.verdict,
            "sharpe": float(res.sharpe),
            "max_dd": float(res.detail["max_dd"]),
            "dsr_prob": float(row.get("dsr_prob", float("nan"))),
            "gate_deflated_sharpe": row.get("gate_deflated_sharpe"),
            "ts_alpha_sharpe": alpha,
            "financing": {k: v for k, v in res.detail["financing"].items()},
            "gates": {g.name: g.severity.value for g in res.gates},
            "fold_sharpes": fold_sharpes,
            "worst_fold": worst,
        },
        "cost_2x": cost2x,
        "reference": {"as_recorded": RECORDED_GROSS, "docs_net": DOCS_NET},
        "arms": arms,
        "decision": decision,
        "verdict": decision,
        "decades": table.to_dict(orient="records"),
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2, default=str))
    print(f"\nwrote {out_json}")
    return payload


if __name__ == "__main__":
    main()
