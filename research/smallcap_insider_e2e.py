"""Insider net-buyer ratio re-checked on the US small-cap universe — insider alpha's native habitat.

Form 4 insider buying died on mega caps: `research/insider_form4_e2e.py` REJECTed it (long-only
0.69 Sharpe was pure beta, corr 0.76 with the equal-weight market). Lakonishok-Lee (2001) and
Cohen-Malloy-Pomorski (2012) both locate the *information* in small, under-followed firms — where an
insider's open-market purchase is not yet in the price. This runs the identical net-buyer-ratio
signal on `quant.data.smallcap.smallcap_ohlcv_panels` (dynamic causal-ADV, PIT, survivorship-free;
S&P 500 members excluded, delisted names held while alive).

Pre-registered battery (family `smallcap_insider_netbuy`, cumulative DSR charges all three):
  1. smallcap_insider_netbuy_lo_cmp — LONG-ONLY net buyers, routine traders dropped   [primary;
       the documented small-cap signal is the *purchase*, and micro-caps are costly/impossible to
       short, so long-only is the deployable form]
  2. smallcap_insider_netbuy_ls_cmp — dollar-neutral L/S, routine (CMP) filter          [diagnostic]
  3. smallcap_insider_netbuy_ls_raw — L/S, no routine filter                            [diagnostic]

Signal (PIT death line): at each month-end t, per ticker, the trailing-6-month net-buyer ratio
(#net-buying insiders - #net-selling) / (#insiders trading), counting only open-market P/S trades
PUBLICLY FILED strictly before t (anchor = filing_date). Costs: US **conservative** (never relaxed).
market="us.stock" gates + annualizes. REJECT is a valid deliverable.

    scripts/fornax 'python research/smallcap_insider_e2e.py'
    scripts/fornax 'python research/smallcap_insider_e2e.py 2010'
"""

from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.data.insider.pit import apply_amendments, drop_routine_trades, net_buyer_ratio
from quant.data.insider.store import InsiderStore
from quant.data.smallcap import smallcap_ohlcv_panels
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LEDGER = LedgerRoot.canonical()
COST = "conservative"
ADV_WINDOW, ADV_FLOOR, PRICE_FLOOR, BOTTOM_FRAC = 63, 5.0e5, 2.0, 0.5
WINDOW_MONTHS = 6
FAMILY = "smallcap_insider_netbuy"
INSIDER_ROOT = os.environ.get("INSIDER_ROOT")  # fornax: ~/workspace/zc/quant/data/insider


def smallcap_panel(start: str, end: str) -> dict[str, pd.DataFrame]:
    return smallcap_ohlcv_panels(
        pd.Timestamp(start).to_pydatetime(),
        pd.Timestamp(end).to_pydatetime(),
        adv_window=ADV_WINDOW,
        adv_floor=ADV_FLOOR,
        price_floor=PRICE_FLOOR,
        bottom_frac=BOTTOM_FRAC,
    )


def monthly_ratio_daily(records: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Month-end net-buyer-ratio panel, forward-filled onto the daily close index."""
    month_ends = pd.DatetimeIndex(
        close.index.to_series().groupby([close.index.year, close.index.month]).last()
    )
    ratio_m = net_buyer_ratio(records, month_ends, window_months=WINDOW_MONTHS)
    return ratio_m.reindex(close.index).ffill().fillna(0.0)


def signal_from_ratio(ratio_daily: pd.DataFrame, *, long_only: bool) -> SignalFn:
    def fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        r = ratio_daily.reindex(index=close.index, columns=close.columns).fillna(0.0)
        r = r.where(close.notna(), 0.0)  # only tradeable names
        longs = (r > 0).astype(float)
        lw = longs.div(longs.sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)
        if long_only:
            return lw
        shorts = (r < 0).astype(float)
        sw = shorts.div(shorts.sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)
        return 0.5 * lw - 0.5 * sw

    return fn


def main() -> None:
    start = f"{sys.argv[1]}-01-01" if len(sys.argv) > 1 else "2007-01-01"
    end = "2026-06-30"

    bundle = smallcap_panel(start, end)
    close = bundle["close"]
    if close.empty:
        print("EMPTY PANEL — run on fornax (raw store is host-resident).")
        return

    store = InsiderStore(root=INSIDER_ROOT) if INSIDER_ROOT else InsiderStore()
    all_records = apply_amendments(store.read())
    # keep only issuers that are ever in the small-cap panel (speed + a coherent cross-section)
    records = all_records[all_records["ticker"].isin(set(close.columns))].reset_index(drop=True)
    ps = records[records["code"].isin({"P", "S"})]
    cmp_records = drop_routine_trades(records)
    cmp_ps = cmp_records[cmp_records["code"].isin({"P", "S"})]

    # coverage: how many small-cap names ever see an insider open-market trade
    names_traded = int(ps["ticker"].nunique())
    print(
        f"\nSMALL-CAP INSIDER COVERAGE: {names_traded}/{close.shape[1]} names "
        f"({100 * names_traded / max(1, close.shape[1]):.0f}%) ever see an open-market P/S trade; "
        f"store total {len(all_records):,} rows ({all_records['ticker'].nunique()} tickers), "
        f"restricted to panel {len(records):,} rows"
    )
    print(
        f"P/S rows {len(ps):,} -> {len(cmp_ps):,} after CMP routine filter "
        f"(-{len(ps) - len(cmp_ps):,}, {1 - len(cmp_ps) / max(1, len(ps)):.1%}); "
        f"filings {records['filing_date'].min().date()} -> {records['filing_date'].max().date()}"
    )

    ratio_cmp = monthly_ratio_daily(cmp_records, close)
    ratio_raw = monthly_ratio_daily(records, close)
    active_cells = int((ratio_cmp != 0).sum().sum())
    print(f"active (nonzero) signal cells (cmp): {active_cells:,}")

    runs = [
        ("smallcap_insider_netbuy_lo_cmp", ratio_cmp, True),
        ("smallcap_insider_netbuy_ls_cmp", ratio_cmp, False),
        ("smallcap_insider_netbuy_ls_raw", ratio_raw, False),
    ]
    print(f"\n{'exp_id':<32}{'Sharpe':>8}{'DSR':>7}  verdict  blocked_by  n_eff")
    print("-" * 82)
    out: dict[str, dict[str, object]] = {}
    for exp_id, ratio, long_only in runs:
        res = run_experiment(
            signal_from_ratio(ratio, long_only=long_only),
            {"close": close},
            family=FAMILY,
            lookback=WINDOW_MONTHS * 21,
            holding=21,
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
            f"{exp_id:<32}{res.sharpe:>8.2f}{float(dsr.detail.get('prob', 0)):>7.2f}  "
            f"{res.verdict:<8} {','.join(blocked):<11} {dsr.detail.get('n_trials', 1)}"
        )

    (LEDGER.parent / "smallcap_insider_results.json").write_text(json.dumps(out, indent=2))
    print("\n" + json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
