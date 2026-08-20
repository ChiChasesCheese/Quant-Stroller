"""Net-share-issuance (dilution) as a CROSS-SECTIONAL alpha on us.stock.

The follow-up to the 逃顶 overlay REJECT (`research/rejected/top_attention_flow_overlay.md`).
The forensics there (`research/top_state_diagnosis.py`) showed the supply axis is
not useless — it just was expressed wrong three ways:

- **level, not cross-section** — one market-wide number per day; the documented
  effect (Daniel-Titman 2006 / Pontiff-Woodgate 2008) is *per firm*;
- **tail, not median** — market-level issuance-z sorted forward book returns
  monotonically in the MEAN (Q1 +9.7% vs Q5 +3.6% over 126d) but NOT in the
  median, so linear de-risking paid away the median to dodge a rare tail;
- **too fast** — |rank correlation| grew with horizon (0.050 @21d → 0.130 @126d),
  while the overlay acted on a 21d book.

This run fixes all three: a per-name score, expressed as a dollar-neutral
quintile long/short, at slow holdings (63d / 126d). Score =
``-Δlog(PIT shares outstanding)`` — buybacks long, dilution short.

Data: EDGAR companyfacts share concepts pulled per CIK into
``data/fundamentals_shares/`` (see `SHARE_CONCEPTS`), PIT via each fact's
``filed_date``. Prices: the PIT S&P 500 adjusted panel (`top_overlay_e2e`).
Graded as `stack="alpha"` → the cumulative deflated-Sharpe gate, costs never
relaxed. REJECT is an acceptable, honest outcome.

    uv run python research/nsi_dilution_e2e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from net_share_issuance import net_issuance_score
from top_overlay_e2e import load_close

from quant.alpha.cross_section import momentum_score
from quant.data.fundamentals.store import FundamentalStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LEDGER = LedgerRoot.canonical()
SHARES_ROOT = Path("data/fundamentals_shares")
FAMILY = "nsi_dilution"
COST = "central"
MIN_NAMES = 20


def _quintile_ls(score: pd.DataFrame) -> pd.DataFrame:
    """Dollar-neutral: long top-score quintile, short bottom, equal weight."""
    n = score.notna().sum(axis=1)
    k = (n // 5).clip(lower=1)
    top = score.rank(axis=1, ascending=False).le(k, axis=0)
    bot = score.rank(axis=1, ascending=True).le(k, axis=0)
    w = top.astype(float).div(2 * k, axis=0) - bot.astype(float).div(2 * k, axis=0)
    return w.where(n >= MIN_NAMES, 0.0).fillna(0.0)


def nsi_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Pure dilution factor: long shrinking floats, short expanding ones."""
    return _quintile_ls(bundle["nsi"])


def _zscore(df: pd.DataFrame) -> pd.DataFrame:
    return df.sub(df.mean(axis=1), axis=0).div(df.std(axis=1).replace(0.0, pd.NA), axis=0)


def nsi_mom_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Composite: z(NSI) + z(12-1 momentum) — buybacks that the tape confirms."""
    nsi = bundle["nsi"]
    mom = momentum_score(bundle["close"], lookback=252, gap=21).where(nsi.notna())
    return _quintile_ls(_zscore(nsi).add(_zscore(mom), fill_value=0.0))


# exp_id, signal, lookback, holding — pre-registered, both slow horizons + the composite
BATTERY = [
    ("nsi_dilution_h63", nsi_ls, 252, 63),
    ("nsi_dilution_h126", nsi_ls, 252, 126),
    ("nsi_mom_h63", nsi_mom_ls, 252, 63),
]


def main() -> None:
    close = load_close()
    records = FundamentalStore(root=SHARES_ROOT).read()
    if records.empty:
        print("EMPTY share-count store — pull EDGAR companyfacts first.")
        return
    nsi = net_issuance_score(records, close.index, window_days=252)
    nsi = nsi.reindex(columns=close.columns).where(close.notna())

    names = int(nsi.notna().any().sum())
    per_day = nsi.notna().sum(axis=1)
    print(
        f"panel {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index[0].date()}..{close.index[-1].date()})\n"
        f"NSI coverage: {names}/{close.shape[1]} names ({100 * names / close.shape[1]:.0f}%), "
        f"{int(nsi.notna().sum().sum()):,} cells; per-day live names median "
        f"{per_day.median():.0f} max {per_day.max():.0f}"
    )

    print(f"\n{'exp_id':<22}{'Sharpe':>8}{'DSR':>7}{'MaxDD':>9}  verdict  blocked_by")
    print("-" * 72)
    for exp_id, sig, lb, hold in BATTERY:
        res = run_experiment(
            sig,
            {"close": close, "nsi": nsi},
            family=FAMILY,
            lookback=lb,
            holding=hold,
            n_trials=1,  # cumulative DSR charges the family through the ledger
            ledger_root=LEDGER,
            market="us.stock",
            cost_scenario=COST,
            exp_id=exp_id,
        )
        dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
        prob = dsr.detail.get("prob", float("nan")) if dsr else float("nan")
        blocked = ",".join(g.name for g in res.gates if g.severity.value == "fail") or "-"
        print(
            f"{exp_id:<22}{res.sharpe:>+8.2f}{prob:>7.2f}"
            f"{res.detail['max_dd']:>+9.1%}  {res.verdict:<8} {blocked}"
        )

    print(
        "\n(stack=alpha → cumulative deflated-Sharpe vs zero, not the overlay net-gain "
        "gate. Coverage is S&P 500 members only; the dilution effect is documented as "
        "strongest in small caps, so a REJECT here does not clear the axis at large.)"
    )


if __name__ == "__main__":
    main()
