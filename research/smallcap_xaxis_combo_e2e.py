"""US small-cap CROSS-AXIS combo — the honest capstone of the small-cap research arc.

Can a pre-registered, correctly de-correlated portfolio of the TWO genuinely orthogonal small-cap
axes push the cumulative DSR past the 0.95 gate that every single sleeve and the within-cluster
combo missed?

    scripts/fornax 'EDGAR_LAKE=~/workspace/zc/data_lake python research/smallcap_xaxis_combo_e2e.py'
    scripts/fornax 'EDGAR_LAKE=~/workspace/zc/data_lake python research/smallcap_xaxis_combo_e2e.py 2012'

================================ PRE-REGISTRATION (frozen before any run) ======================
Context (all on main, all REJECT-but-alive):
  * Axis A — low-risk price/volume cluster (#238/#240). The cluster's strongest single
    representative is smallcap_high52w (+0.66 long-only, DSR 0.887). #240 proved the five low-risk
    sleeves (52w-high / lowvol / size / momentum / bab) are ONE axis in disguise (three of them
    rho≈0.9) — no independent breadth WITHIN the cluster. high52w is the clean representative.
  * Axis B — SUE-PEAD earnings surprise (#242). smallcap_sue_pead_h21 = +0.55, DSR 0.848, and
    crucially TRUE market-neutral: its correlation to the equal-weight small-cap market is -0.25.
    It is a price-EXTERNAL evidence source (a fundamental / slow-information mechanism), mechanism-
    independent of the price/volume cluster. #242 explicitly named it "the second axis the combo
    page asked for."
  * The premise (already evidenced, re-verified here): these two axes correlate ≈ -0.25 — a REAL
    de-correlation, NOT the rho≈0.9 redundancy that killed the #240 within-cluster combo. If the
    premise holds, a sqrt-breadth bonus is theoretically available; this is the first small-cap combo
    where it CAN exist.

Hard discipline (anti multiple-testing). This is ONE pre-registered plan, executed once, reported
whatever the outcome. NO weight sweep, NO window shopping, NO cost relaxation to clear the gate —
"continue tuning weights to squeak past DSR = multiple-testing cheating." Need NEW evidence, not
tuning. We report exactly ONE pre-registered combo (inverse-vol) + ONE naive equal-weight control.
We do NOT sweep the two-axis weight to hunt the highest DSR, and we do NOT chase the control if it
happens to score higher (that is the forbidden cheat).

Fixed steps (in order):
 1. CORRELATION DIAGNOSIS. Compute the two axes' causal MONTHLY-return correlation from their own
    realized P&L. Decision rule stated up front:
      - if genuinely de-correlated (|rho| < 0.5) → the combo has real sqrt-breadth potential; proceed.
      - if highly correlated (|rho| > 0.7) → "single axis in disguise, no breadth" — report the honest
        verdict driven by the diagnosis (a combo run is still logged for the record).
    Expected ≈ -0.25 (the #242 finding). If the recompute contradicts it, report "premise fails,
    combo has no breadth" and stop chasing it.
 2. ONE pre-registered combo = INVERSE-VOLATILITY (risk-parity) weighting of the TWO axes (trailing
    126-bar axis vol, lagged, monthly rebalance). Economic motive: two independent mechanisms should
    contribute EQUAL risk. Control = naive equal-weight (1/N=½ each), for reference only. Report the
    pre-registered inverse-vol verdict, not the control's.

Gates. Every run goes through run_experiment(market="us.stock"), US **conservative** cost profile
(never relaxed — small-cap spreads are wide), stack="book". Capacity (F4) is an upper-bound report
only (propshop doctrine; a $0.5M book lives inside any small-cap ADV floor).

n_trials — honest cumulative across the WHOLE search that led here (deliberately conservative):
    26  (#238 8-sleeve small-cap battery, direction-trials)
  +  4  (#240 within-cluster combo round: corr + EW + inverse-vol + de-turnover)
  +  3  (#242 SUE-PEAD battery: h21 + h63 + sue_mom)
  +  3  (THIS round: correlation diagnosis + EW control + inverse-vol combo)
  = 36  cumulative smallcap search. Each combo family is CHARGED n_trials = 36 so the Deflated
        Sharpe is deflated by the ENTIRE project search that produced these two axes. For
        transparency the script ALSO prints the DSR at n_trials=1 (the combo taken alone) — the
        ceiling, so the trial charge is not a hidden knob.

Families: smallcap_xaxis_combo (inverse-vol, PRIMARY), smallcap_xaxis_combo_ew (equal-weight
control). Verdicts frozen to ledger parquet. REJECT is a valid deliverable — the honest question is
only whether the two orthogonal axes lift 0.887/0.848 past 0.95, and whether the sqrt-breadth bonus
actually materializes.
================================================================================================
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from fundamental_events import monthly_freeze, pit_event_panel, seasonal_sue

from quant.alpha.combo import (
    annual_turnover,
    combine_sleeves,
    equal_weights,
    inverse_vol_weights,
    sleeve_corr,
    sleeve_returns,
)
from quant.alpha.cross_section import high_52w_score, monthly_long
from quant.data.fundamentals.bulk import (
    fsds_dir,
    load_bulk_records,
    load_cik_tickers,
    quarter_ids,
)
from quant.data.smallcap import smallcap_ohlcv_panels
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LAKE = Path(os.environ.get("EDGAR_LAKE", "research/data_cache/edgar_lake")).expanduser()
LEDGER = LedgerRoot.canonical()
COST = "conservative"  # US small-cap: wide spreads — the honest, never-relaxed cost 档
ADV_WINDOW, ADV_FLOOR, PRICE_FLOOR, BOTTOM_FRAC = 63, 5.0e5, 2.0, 0.5
STALE_DAYS = 120  # a SUE expires if no fresh filing (delisting / stopped reporting)
HOLD = 21  # monthly rebalance horizon (bars)
VOL_LB = 126  # inverse-vol trailing window (bars, ~6 months)
N_TRIALS = 36  # honest cumulative smallcap search (see pre-registration arithmetic)
LOOKBACK = 252

# axis names (stable keys used across books / returns / alpha panels)
AX_LOWRISK = "lowrisk"  # price/volume low-risk cluster representative = high52w
AX_SUEPEAD = "suepead"  # SUE-PEAD earnings-surprise quintile L/S (the #242 h21 book)


# ---- Axis A: low-risk cluster representative (high52w long-only book, #238/#240 verbatim) ------


def axis_lowrisk_book(bundle: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """The low-risk cluster's cleanest representative: 52-week-high long-only monthly book."""
    return monthly_long(high_52w_score(bundle["close"], lookback=LOOKBACK), frac=0.2)


# ---- Axis B: SUE-PEAD dollar-neutral quintile L/S (mirrors research/smallcap_sue_pead_e2e h21) --


def axis_suepead_book(bundle: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """Dollar-neutral SUE-PEAD: long top-SUE quintile, short bottom, equal weight, monthly.

    Identical construction to the #242 ``smallcap_sue_pead_h21`` book (copied so this combo's axis B
    IS that ledger-frozen signal); stands down when the cross-section carries < 20 live SUEs."""
    sue = bundle["sue"]
    n = sue.notna().sum(axis=1)
    k = (n // 5).clip(lower=1)
    top = sue.rank(axis=1, ascending=False).le(k, axis=0)
    bot = sue.rank(axis=1, ascending=True).le(k, axis=0)
    w = top.astype(float).div(2 * k, axis=0) - bot.astype(float).div(2 * k, axis=0)
    return w.where(n >= 20, 0.0).fillna(0.0)


# ---- two-axis composition (the round's only new wiring; reuses combo.py primitives) ------------


def axis_books(bundle: Mapping[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """The two orthogonal axis weight books, keyed by stable axis name."""
    return {AX_LOWRISK: axis_lowrisk_book(bundle), AX_SUEPEAD: axis_suepead_book(bundle)}


def axis_returns(bundle: Mapping[str, pd.DataFrame]) -> dict[str, pd.Series]:
    """Each axis's causal realized per-bar return series (weight formed t-1 earns ret t)."""
    asset_rets = bundle["close"].pct_change(fill_method=None)
    return {name: sleeve_returns(w, asset_rets) for name, w in axis_books(bundle).items()}


def axis_correlation(bundle: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """2x2 monthly-return correlation of the two axes — the breadth precondition (Step 1)."""
    return sleeve_corr(axis_returns(bundle))


def combo_invvol(bundle: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """PRIMARY pre-registered combo: inverse-vol (risk-parity) blend of the two axes."""
    books = axis_books(bundle)
    alpha = inverse_vol_weights(axis_returns(bundle), vol_lookback=VOL_LB)
    return combine_sleeves(books, alpha)


def combo_ew(bundle: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """Control: naive equal-weight (½/½) blend of the two axes (reference only)."""
    books = axis_books(bundle)
    idx = bundle["close"].index
    assert isinstance(idx, pd.DatetimeIndex)
    alpha = equal_weights(axis_returns(bundle), idx)
    return combine_sleeves(books, alpha)


# ---- data plumbing (fornax-resident: smallcap panel + EDGAR SUE panel) -------------------------


def smallcap_panel(start: str, end: str) -> dict[str, pd.DataFrame]:
    return smallcap_ohlcv_panels(
        pd.Timestamp(start).to_pydatetime(),
        pd.Timestamp(end).to_pydatetime(),
        adv_window=ADV_WINDOW,
        adv_floor=ADV_FLOOR,
        price_floor=PRICE_FLOOR,
        bottom_frac=BOTTOM_FRAC,
    )


def build_records(quarters: list[str]) -> pd.DataFrame:
    """Cache-first parse of every ARCHIVED EDGAR quarter (mirrors smallcap_sue_pead_e2e)."""
    available = [q for q in quarters if (fsds_dir(LAKE) / f"{q}.zip").exists()]
    if not available:
        raise FileNotFoundError(
            f"no EDGAR fsds zips under {fsds_dir(LAKE)} — run the archiver first"
        )
    out = LAKE / "derived" / f"edgar_records_{available[0]}_{available[-1]}.parquet"
    if out.exists():
        return pd.read_parquet(out)
    cik_map = load_cik_tickers(LAKE / "raw" / "edgar" / "company_tickers.json")
    print(f"parsing {len(available)} EDGAR quarters (one-off)...", flush=True)
    recs = load_bulk_records(available, root=LAKE, cik_to_ticker=cik_map)
    out.parent.mkdir(parents=True, exist_ok=True)
    recs.to_parquet(out, index=False)
    return recs


def _sue_panel(close: pd.DataFrame, records: pd.DataFrame) -> pd.DataFrame:
    events = seasonal_sue(records, tickers=list(close.columns))
    sue = monthly_freeze(
        pit_event_panel(events, pd.DatetimeIndex(close.index), stale_days=STALE_DAYS)
    )
    return sue.reindex(columns=close.columns).where(close.notna())


def _sharpe(returns: pd.Series, ppy: int) -> float:
    r = returns.dropna()
    sd = r.std()
    if sd == 0 or len(r) < 2:
        return 0.0
    return float(r.mean() / sd * np.sqrt(ppy))


def _run(sig: object, bundle: dict[str, pd.DataFrame], family: str, ppy: int) -> dict[str, object]:
    res = run_experiment(
        sig,  # type: ignore[arg-type]
        bundle,
        family=family,
        lookback=LOOKBACK,
        holding=HOLD,
        n_trials=N_TRIALS,
        ledger_root=LEDGER,
        market="us.stock",
        cost_scenario=COST,
        stack="book",
        exp_id=family,
    )
    m = res.detail["metrics"]
    turn = annual_turnover(sig(bundle), periods_per_year=ppy)  # type: ignore[operator]
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    prob = float(dsr.detail.get("prob", float("nan"))) if dsr else float("nan")
    neff = int(dsr.detail.get("n_trials", N_TRIALS)) if dsr else N_TRIALS
    oos = res.detail["oos_returns"]
    solo = deflated_sharpe_gate(oos, 1, periods_per_year=ppy)  # DSR@1 ceiling (no search penalty)
    mkt = bundle["close"].pct_change(fill_method=None).mean(axis=1).reindex(oos.index)
    row = {
        "family": family,
        "verdict": res.verdict,
        "sharpe": round(res.sharpe, 3),
        "cagr": round(float(m.get("cagr", 0.0)), 4),
        "max_dd": round(float(res.detail["max_dd"]), 4),
        "dsr_cumulative": round(prob, 3),
        "n_trials_effective": neff,
        "dsr_solo_ceiling": round(float(solo.detail.get("prob", float("nan"))), 3),
        "annual_turnover": round(float(turn), 2),
        "corr_vs_ew_market": round(float(oos.corr(mkt)), 3),
        "blocked_by": [g.name for g in res.gates if g.severity.value == "fail"] or ["-"],
    }
    print(
        f"{family:<28}{res.sharpe:>7.2f}{100 * m.get('cagr', 0):>7.1f}%{100 * res.detail['max_dd']:>7.1f}%"
        f"{prob:>8.3f}{neff:>4}{float(solo.detail.get('prob', float('nan'))):>8.3f}{turn:>7.2f}  {res.verdict}"
    )
    return row


def main() -> None:
    start = f"{sys.argv[1]}-01-01" if len(sys.argv) > 1 else "2010-01-01"
    end = "2026-06-30"
    quarters = quarter_ids("2010q1", "2026q2")

    bundle = smallcap_panel(start, end)
    close = bundle["close"]
    if close.empty:
        print("EMPTY PANEL — run on fornax (raw store is host-resident).")
        return
    records = build_records(quarters)
    sue = _sue_panel(close, records)
    bundle = {"close": close, "volume": bundle["volume"], "sue": sue}
    ppy = 252

    # ---- Step 1: correlation diagnosis (the breadth precondition) -------------------------------
    rets = axis_returns(bundle)
    corr = axis_correlation(bundle)
    rho = float(corr.loc[AX_LOWRISK, AX_SUEPEAD])
    print(
        f"\nPANEL: {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index.min().date()}..{close.index.max().date()})"
    )
    print("\n=== STEP 1  two-axis MONTHLY-return correlation ===")
    print(corr.round(3).to_string())
    verdict1 = (
        "DE-CORRELATED (combo has sqrt-breadth potential)"
        if abs(rho) < 0.5
        else "HIGHLY CORRELATED (single axis; combo cannot add breadth)"
        if abs(rho) > 0.7
        else "PARTIALLY correlated (ambiguous)"
    )
    print(f"axis correlation rho(lowrisk, suepead) = {rho:+.3f}  ->  {verdict1}")

    # standalone axis Sharpes (per-axis contribution, gross of the combo's costs)
    a_lr = _sharpe(rets[AX_LOWRISK], ppy)
    a_su = _sharpe(rets[AX_SUEPEAD], ppy)
    print(
        f"standalone axis gross Sharpe: lowrisk(high52w) {a_lr:+.2f}  suepead(SUE h21) {a_su:+.2f}"
    )

    # ---- Step 2: the pre-registered combo + equal-weight control -------------------------------
    print("\n=== STEP 2  pre-registered combos (US conservative cost, stack=book) ===")
    print(
        f"{'family':<28}{'Sharpe':>7}{'CAGR':>8}{'MaxDD':>7}{'DSR':>8}{'N':>4}{'DSR@1':>8}{'turn/y':>7}  verdict"
    )
    print("-" * 92)
    row_ew = _run(combo_ew, bundle, "smallcap_xaxis_combo_ew", ppy)  # control (naive ½/½)
    row_iv = _run(combo_invvol, bundle, "smallcap_xaxis_combo", ppy)  # PRE-REGISTERED PRIMARY

    out = {
        "axis_correlation_monthly": round(rho, 3),
        "premise_decorrelated": bool(abs(rho) < 0.5),
        "standalone_axis_gross_sharpe": {
            "lowrisk_high52w": round(a_lr, 3),
            "suepead_sue_h21": round(a_su, 3),
        },
        "smallcap_xaxis_combo": row_iv,  # pre-registered primary (inverse-vol)
        "smallcap_xaxis_combo_ew": row_ew,  # control (equal-weight)
        "n_trials_cumulative": N_TRIALS,
    }
    (LEDGER.parent / "smallcap_xaxis_combo_results.json").write_text(json.dumps(out, indent=2))
    print(
        "\nDSR = P(real | 36 cumulative trials); DSR@1 = same at n_trials=1 (ceiling, no search "
        "penalty). Gate needs DSR>=0.95. PRIMARY = smallcap_xaxis_combo (inverse-vol). Verdicts "
        "frozen to ledger parquet + smallcap_xaxis_combo_results.json."
    )
    print("\n" + json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
