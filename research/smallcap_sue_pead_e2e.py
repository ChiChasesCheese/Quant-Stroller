"""SUE-PEAD re-checked on the US small-cap universe — where PEAD's alpha is documented to live.

Classic post-earnings-announcement drift (Foster-Olsen-Shevlin seasonal SUE) died on S&P 500
large caps: `research/edgar_bulk_pead.py` REJECTed it at OOS Sharpe +0.06 / DSR 0.37 (arbitraged
clean). The literature (Foster-Olsen-Shevlin 1984; Bernard-Thomas 1989) puts the surviving drift in
*small, under-followed* names — limited attention, thin analyst coverage. This runs the identical
SUE construction on `quant.data.smallcap.smallcap_ohlcv_panels` (dynamic causal-ADV, PIT,
survivorship-free small-cap panel, S&P 500 members excluded, delisted names held while alive).

Pre-registered battery (family `smallcap_sue_pead`, cumulative DSR charges all three via the ledger):
  1. smallcap_sue_pead_h21 — first-print NetIncome SUE, monthly quintile L/S, hold 21d   [primary]
  2. smallcap_sue_pead_h63 — same, hold 63d (drift is slow)
  3. smallcap_sue_mom_h21  — SUE x 12-1 momentum composite (the #232/CN lesson: a surprise that
                             confirms the trend is the part that pays), monthly quintile L/S

Costs: US **conservative** (small-cap spreads are wider — never relaxed). market="us.stock" gates +
annualizes on the US calendar. REJECT is a valid deliverable; the honest question is only whether
small caps lift the large-cap REJECT, and by how much.

    scripts/fornax 'EDGAR_LAKE=~/workspace/zc/data_lake python research/smallcap_sue_pead_e2e.py'
    scripts/fornax 'EDGAR_LAKE=~/workspace/zc/data_lake python research/smallcap_sue_pead_e2e.py 2012'
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from fundamental_events import monthly_freeze, pit_event_panel, seasonal_sue

from quant.alpha.cross_section import momentum_score
from quant.data.fundamentals.bulk import (
    fsds_dir,
    load_bulk_records,
    load_cik_tickers,
    quarter_ids,
)
from quant.data.smallcap import smallcap_ohlcv_panels
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LAKE = Path(os.environ.get("EDGAR_LAKE", "research/data_cache/edgar_lake")).expanduser()
LEDGER = LedgerRoot.canonical()
COST = "conservative"  # US small-cap: wider spreads — the honest (never-relaxed) cost 档
ADV_WINDOW, ADV_FLOOR, PRICE_FLOOR, BOTTOM_FRAC = 63, 5.0e5, 2.0, 0.5
STALE_DAYS = 120  # a SUE expires if no fresh filing (delisting / stopped reporting)
FAMILY = "smallcap_sue_pead"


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
    """Parse every ARCHIVED quarter once into a derived parquet (cache-first).

    Only quarters whose zip is actually on disk are parsed — the newest requested quarter may not
    be published by SEC yet (the archiver skips a 404), and ``load_bulk_records`` fails loud on a
    missing zip. Filtering here to what exists makes the run adapt to whatever the archiver has."""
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


def quintile_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Dollar-neutral: long top-SUE quintile, short bottom quintile, equal weight."""
    sue = bundle["sue"]
    n = sue.notna().sum(axis=1)
    k = (n // 5).clip(lower=1)
    top = sue.rank(axis=1, ascending=False).le(k, axis=0)
    bot = sue.rank(axis=1, ascending=True).le(k, axis=0)
    w = top.astype(float).div(2 * k, axis=0) - bot.astype(float).div(2 * k, axis=0)
    return w.where(n >= 20, 0.0).fillna(0.0)  # stand down when the cross-section is thin


def _zscore(df: pd.DataFrame) -> pd.DataFrame:
    return df.sub(df.mean(axis=1), axis=0).div(df.std(axis=1).replace(0.0, pd.NA), axis=0)


def sue_mom_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Composite: z(SUE) + z(12-1 momentum), monthly quintile L/S — surprise that confirms trend."""
    sue = bundle["sue"]
    mom = momentum_score(bundle["close"], lookback=252, gap=21).where(sue.notna())
    score = _zscore(sue).add(_zscore(mom), fill_value=0.0)
    n = score.notna().sum(axis=1)
    k = (n // 5).clip(lower=1)
    top = score.rank(axis=1, ascending=False).le(k, axis=0)
    bot = score.rank(axis=1, ascending=True).le(k, axis=0)
    w = top.astype(float).div(2 * k, axis=0) - bot.astype(float).div(2 * k, axis=0)
    return w.where(n >= 20, 0.0).fillna(0.0)


# exp_id, signal, lookback, holding
BATTERY = [
    ("smallcap_sue_pead_h21", quintile_ls, 1, 21),
    ("smallcap_sue_pead_h63", quintile_ls, 1, 63),
    ("smallcap_sue_mom_h21", sue_mom_ls, 252, 21),
]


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
    tickers = list(close.columns)
    events = seasonal_sue(records, tickers=tickers)
    sue = monthly_freeze(
        pit_event_panel(events, pd.DatetimeIndex(close.index), stale_days=STALE_DAYS)
    )
    sue = sue.reindex(columns=close.columns).where(close.notna())

    # coverage: how many small-cap names ever carry a SUE, over how many date x name cells
    names_with_sue = int(sue.notna().any().sum())
    cells = int(sue.notna().sum().sum())
    per_day = sue.notna().sum(axis=1)
    print(
        f"\nSMALL-CAP SUE COVERAGE: {names_with_sue}/{close.shape[1]} names carry a SUE "
        f"({100 * names_with_sue / max(1, close.shape[1]):.0f}%), {cells:,} date x name cells; "
        f"per-day names with a live SUE: median {per_day.median():.0f} max {per_day.max():.0f}"
    )
    print(
        f"panel {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index.min().date()}..{close.index.max().date()}); "
        f"{events['ticker'].nunique()} tickers with >=1 SUE event, {len(events):,} events"
    )

    print(f"\n{'exp_id':<26}{'Sharpe':>8}{'DSR':>7}  verdict  blocked_by  n_eff")
    print("-" * 74)
    out: dict[str, dict[str, object]] = {}
    for exp_id, sig, lb, hold in BATTERY:
        res = run_experiment(
            sig,
            {"close": close, "sue": sue},
            family=FAMILY,
            lookback=lb,
            holding=hold,
            n_trials=1,
            ledger_root=LEDGER,
            market="us.stock",
            cost_scenario=COST,
            exp_id=exp_id,
        )
        m = res.detail["metrics"]
        dsr = next(g for g in res.gates if g.name == "deflated_sharpe")
        blocked = [g.name for g in res.gates if g.severity.value == "fail"] or ["-"]
        oos = res.detail["oos_returns"]
        mkt = close.pct_change(fill_method=None).mean(axis=1).reindex(oos.index)
        out[exp_id] = {
            "verdict": res.verdict,
            "sharpe": round(res.sharpe, 3),
            "cagr": round(float(m.get("cagr", 0.0)), 4),
            "max_dd": round(float(res.detail["max_dd"]), 4),
            "dsr_prob": round(float(dsr.detail.get("prob", float("nan"))), 3),
            "n_trials_effective": int(dsr.detail.get("n_trials", 1)),
            "blocked_by": blocked,
            "corr_vs_ew_market": round(float(oos.corr(mkt)), 3),
        }
        print(
            f"{exp_id:<26}{res.sharpe:>8.2f}{float(dsr.detail.get('prob', 0)):>7.2f}  "
            f"{res.verdict:<8} {','.join(blocked):<11} {dsr.detail.get('n_trials', 1)}"
        )

    (LEDGER.parent / "smallcap_sue_pead_results.json").write_text(json.dumps(out, indent=2))
    print("\n" + json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
