"""US small-cap low-risk cluster COMBO — can a pre-registered, correctly de-correlated portfolio
push the cluster's DSR past the 0.95 gate that every single sleeve missed (best 0.887)?

    scripts/fornax 'python research/smallcap_lowrisk_combo_e2e.py'        # full 2005-> panel
    scripts/fornax 'python research/smallcap_lowrisk_combo_e2e.py 2010'   # start year override

================================ PRE-REGISTRATION (frozen before any run) ======================
Context. #238 ran an 8-factor battery on the survivorship-free small-cap panel. Five sleeves came
back POSITIVE but none cleared the gate: smallcap_high52w +0.66 (DSR 0.887), momentum_12_1 +0.59,
lowvol_long +0.58, size +0.41, bab +0.32. The three high-turnover sleeves (reversal_1w/1m,
illiquidity) were NEGATIVE — killed by the cost wall. Naive equal-weight / IC combos are known-bad
(main scoreboard capstone/model_ic_combine = -0.83 / -1.15). The question: does a *correct*
de-correlation combo of the five positive sleeves翻盘?

Hard discipline (anti multiple-testing). This is ONE pre-registered plan, executed once, reported
whatever the outcome. NO weight sweep, NO window shopping, NO cost relaxation to clear the gate —
"continue tuning weights to squeak past DSR = multiple-testing cheating." Need new evidence, not
tuning. If the five sleeves are highly correlated (the low-risk cluster is one axis in disguise),
that IS the answer: no independent breadth, a combo can't help — need an orthogonal new evidence
source, not a re-blend.

Fixed steps (in order):
 1. CORRELATION DIAGNOSIS. Compute the five sleeves' causal monthly-return pairwise correlation
    matrix. Decision rule stated up front:
      - if the cluster is highly correlated (median |rho| > 0.7) → conclude "single axis, no breadth,
        combo cannot save it" and report the honest verdict; a combo run is still logged for the
        record but the conclusion is driven by the diagnosis.
      - if genuinely de-correlated (median |rho| < 0.5) → a combo has real √breadth potential.
 2. ONE pre-registered combo = INVERSE-VOLATILITY (risk-parity) weighting of the five sleeves
    (trailing 126-bar sleeve vol, lagged, monthly rebalance). Control = naive equal-weight (1/N),
    the #238-style naive combo, for reference only. Report the pre-registered inverse-vol verdict.
 3. ONE cost-driven de-turnover variant (economic motive = the cost wall, NOT DSR-chasing):
    extend the combo's hold to 3 months (hold the basket quarterly). Report its net Sharpe /
    turnover / DSR vs the monthly combo.

Gates. Every run goes through run_experiment(market="us.stock"), US **conservative** cost profile
(never relaxed — small-cap spreads are wide), stack="book". Capacity (F4) is an upper-bound report
only (propshop doctrine; a $0.5M book lives inside any small-cap ADV floor).

n_trials — honest cumulative. The five sleeves were selected from #238's 8-sleeve battery = 26
direction-trials already spent. This round adds: correlation diagnosis (1) + equal-weight control
(1) + inverse-vol combo (1) + de-turnover variant (1) = 4. Cumulative smallcap-low-risk search =
30. Each combo family is CHARGED n_trials = 30 so the Deflated Sharpe is deflated by the ENTIRE
search that led here (deliberately conservative). For transparency the script also prints the DSR
at n_trials=1 (the combo taken alone) — the ceiling, so the trial charge is not a hidden knob.

Families: smallcap_lowrisk_combo (inverse-vol), smallcap_lowrisk_combo_lowturn (3-month hold).
The equal-weight control logs under smallcap_lowrisk_combo_ew.
================================================================================================
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from quant.alpha.combo import (
    annual_turnover,
    combine_sleeves,
    equal_weights,
    extend_hold,
    inverse_vol_weights,
    sleeve_corr,
    sleeve_returns,
)
from quant.alpha.cross_section import (
    high_52w_score,
    low_vol_long,
    momentum_score,
    monthly_long,
    monthly_long_short,
)
from quant.data.smallcap import smallcap_ohlcv_panels
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LEDGER = LedgerRoot.canonical()
COST = "conservative"  # US small-cap: wide spreads — the honest, never-relaxed cost档
ADV_WINDOW, ADV_FLOOR, PRICE_FLOOR, BOTTOM_FRAC = 63, 5.0e5, 2.0, 0.5
HOLD = 21  # monthly rebalance horizon (bars)
VOL_LB = 126  # inverse-vol trailing window (bars, ~6 months)
N_TRIALS = 30  # honest cumulative smallcap-low-risk search (see pre-registration)
HOLD_MONTHS = 3  # de-turnover variant: hold the basket quarterly


def _bundle(start: str, end: str) -> dict[str, pd.DataFrame]:
    return smallcap_ohlcv_panels(
        pd.Timestamp(start).to_pydatetime(),
        pd.Timestamp(end).to_pydatetime(),
        adv_window=ADV_WINDOW,
        adv_floor=ADV_FLOOR,
        price_floor=PRICE_FLOOR,
        bottom_frac=BOTTOM_FRAC,
    )


# ---- the five POSITIVE sleeves from #238, reproduced verbatim (weight panels) -----------------


def sig_high52w(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return monthly_long(high_52w_score(b["close"], lookback=252), frac=0.2)


def sig_momentum(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return monthly_long_short(momentum_score(b["close"], lookback=252, gap=21), frac=0.2)


def sig_lowvol_long(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return low_vol_long(b["close"], lookback=60, frac=0.2)


def sig_size(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    adv = (b["close"] * b["volume"]).rolling(ADV_WINDOW).mean().shift(1)
    return monthly_long(adv, frac=0.2, ascending=True)


def sig_bab(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    vol = b["close"].pct_change(fill_method=None).rolling(60).std()
    return monthly_long_short(vol, frac=0.2, ascending=True)


SLEEVES = {
    "high52w": sig_high52w,
    "momentum": sig_momentum,
    "lowvol": sig_lowvol_long,
    "size": sig_size,
    "bab": sig_bab,
}


def _sleeve_weight_books(b: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {name: sig(b) for name, sig in SLEEVES.items()}


def _sleeve_daily_returns(b: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
    asset_rets = b["close"].pct_change(fill_method=None)
    return {name: sleeve_returns(w, asset_rets) for name, w in _sleeve_weight_books(b).items()}


# ---- the two pre-registered combo signal builders (causal, recomputed from bundle) ------------


def sig_combo_invvol(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    books = _sleeve_weight_books(b)
    rets = _sleeve_daily_returns(b)
    alpha = inverse_vol_weights(rets, vol_lookback=VOL_LB)
    return combine_sleeves(books, alpha)


def sig_combo_ew(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    books = _sleeve_weight_books(b)
    rets = _sleeve_daily_returns(b)
    idx = b["close"].index
    assert isinstance(idx, pd.DatetimeIndex)
    alpha = equal_weights(rets, idx)
    return combine_sleeves(books, alpha)


def sig_combo_invvol_lowturn(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return extend_hold(sig_combo_invvol(b), months=HOLD_MONTHS)


def _run(sig: object, bundle: dict[str, pd.DataFrame], family: str, ppy: int) -> None:
    res = run_experiment(
        sig,  # type: ignore[arg-type]
        bundle,
        family=family,
        lookback=252,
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
    prob = dsr.detail.get("prob", float("nan")) if dsr else float("nan")
    neff = dsr.detail.get("n_trials", N_TRIALS) if dsr else N_TRIALS
    # transparency: DSR ceiling if the combo were charged as a single trial (no search penalty)
    oos = res.detail["oos_returns"]
    solo = deflated_sharpe_gate(oos, 1, periods_per_year=ppy)
    print(
        f"{family:<32}{res.sharpe:>7.2f}{100 * m.get('cagr', 0):>7.1f}%{100 * res.detail['max_dd']:>7.1f}%"
        f"{prob:>7.3f}{neff:>5}{solo.detail.get('prob', float('nan')):>8.3f}{turn:>8.2f}  {res.verdict}"
    )


def main() -> None:
    start = f"{sys.argv[1]}-01-01" if len(sys.argv) > 1 else "2005-01-01"
    end = "2026-06-30"
    bundle = _bundle(start, end)
    close = bundle["close"]
    if close.empty:
        print("EMPTY PANEL — run on fornax (raw store is host-resident).")
        return
    ppy = 252

    # ---- Step 1: correlation diagnosis (the breadth precondition) -------------------------------
    rets = _sleeve_daily_returns(bundle)
    corr = sleeve_corr(rets)
    print(
        f"\nPANEL: {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index.min().date()}..{close.index.max().date()})"
    )
    print("\n=== STEP 1  five-sleeve MONTHLY-return correlation matrix ===")
    print(corr.round(2).to_string())
    off = corr.where(~np.eye(len(corr), dtype=bool)).abs().stack()
    print(
        f"\noff-diagonal |rho|: median {off.median():.2f}  mean {off.mean():.2f}  "
        f"min {off.min():.2f}  max {off.max():.2f}"
    )
    verdict = (
        "HIGHLY CORRELATED (single axis; combo cannot add breadth)"
        if off.median() > 0.7
        else "DE-CORRELATED (combo has breadth potential)"
        if off.median() < 0.5
        else "PARTIALLY correlated (ambiguous)"
    )
    print(f"diagnosis: median |rho| = {off.median():.2f} -> {verdict}")

    # ---- Steps 2-3: the pre-registered combos --------------------------------------------------
    print("\n=== STEPS 2-3  pre-registered combos (US conservative cost, stack=book) ===")
    print(
        f"{'family':<32}{'Sharpe':>7}{'CAGR':>8}{'MaxDD':>7}{'DSR':>7}{'N':>5}{'DSR@1':>8}"
        f"{'turn/y':>8}  verdict"
    )
    print("-" * 96)
    _run(sig_combo_ew, bundle, "smallcap_lowrisk_combo_ew", ppy)  # control (naive 1/N)
    _run(sig_combo_invvol, bundle, "smallcap_lowrisk_combo", ppy)  # pre-registered primary
    _run(sig_combo_invvol_lowturn, bundle, "smallcap_lowrisk_combo_lowturn", ppy)  # de-turnover

    print(
        "\nDSR column = P(real | 30 cumulative trials); DSR@1 = same at n_trials=1 (ceiling, "
        "no search penalty). Gate needs DSR>=0.95. Verdicts frozen to ledger parquet."
    )


if __name__ == "__main__":
    main()
