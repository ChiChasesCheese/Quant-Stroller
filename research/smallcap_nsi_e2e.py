"""Net-share-issuance (dilution) re-checked on the US small-cap universe — where the
documented anomaly (Daniel-Titman 2006 / Pontiff-Woodgate 2008: firms that expand their
share count underperform firms that shrink it) is supposed to live.

`research/rejected/nsi_dilution.md` REJECTed the factor on S&P 500 large caps (Sharpe +0.15,
DSR prob 0.49) and was explicit that large caps are the HARDEST possible venue for this effect
— most analysed, most arbitraged, most buyback-saturated. This is the honest re-run that REJECT
called for: same factor (`quant.alpha.net_share_issuance`), same cumulative-DSR gate
(``family="nsi_dilution"`` — this round CONTINUES the trial count, it does not restart it), on
`quant.data.smallcap.smallcap_ohlcv_panels` (dynamic causal-ADV, PIT, survivorship-free,
S&P 500 members excluded, delisted names held while alive).

Data: SEC EDGAR bulk Financial Statement Data Sets — the same archive
`research/smallcap_sue_pead_e2e.py` reads, now with share-count concepts unblocked
(`quant.data.fundamentals.bulk.CONCEPT_TAGS` / qs-aj8, PR #457 — a blanket
``uom.startswith("USD")`` filter previously dropped every share-count fact silently, since
those carry ``uom == "shares"``). A wide bulk pull is the only realistic path to share-outstanding
coverage across thousands of small-cap names (the per-CIK companyfacts route the large-cap
round used is ~15 min for 733 names alone).

**Battery is NOT a repeat of the large-cap REJECT's flaw.** That REJECT reported its own
h63/h126 arms as the SAME BOOK — the score only moves when a filing lands, and ``holding=``
only fed the truncation-gate embargo, never an actual rebalance schedule, so the two "different
horizons" traded identically. This round adds a genuinely different construction, not just a
different embargo number:

  1. ``smallcap_nsi_h126``     — filing-driven score (unchanged construction), quintile L/S,
                                 hold=126d embargo                                  [primary]
  2. ``smallcap_nsi_annual``   — the SAME score, frozen to ONE snapshot per calendar year
                                 (``annual_freeze``, mirrors ``fundamental_events.monthly_freeze``
                                 at annual cadence) and traded on that schedule — genuinely
                                 different turnover/rebalance mechanics, not a relabeled embargo
  3. ``smallcap_nsi_mom_h126`` — z(NSI) + z(12-1 momentum) composite, filing-driven, hold=126d
                                 (the large-cap round's mom composite made things WORSE — kept
                                 here as a pre-registered cross-check, not cherry-picked out)

Costs: US **conservative** (small-cap spreads are wider — matches `smallcap_sue_pead_e2e.py`,
never relaxed per the ticket's acceptance criteria). ``market="us.stock"`` gates + annualizes on
the US calendar. Realized beta (rolling, CAUSAL window) is reported alongside Sharpe for every
arm — dollar-neutral is not beta-neutral (the v0.4 headline lesson, qs-5cu). REJECT is a first
-class, acceptable deliverable.

    scripts/fornax 'EDGAR_LAKE=~/workspace/zc/data_lake python research/smallcap_nsi_e2e.py'
    scripts/fornax 'EDGAR_LAKE=~/workspace/zc/data_lake python research/smallcap_nsi_e2e.py 2012'
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from net_share_issuance import net_issuance_score

from quant.alpha.cross_section import momentum_score
from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.data.fundamentals.bulk import (
    fsds_dir,
    load_bulk_records,
    load_cik_tickers,
    quarter_ids,
)
from quant.data.smallcap import smallcap_ohlcv_panels
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.experiment.overfitting import cpcv_pbo
from quant.experiment.overfitting import probability_of_backtest_overfitting as cscv_pbo
from quant.portfolio.factor_risk import rolling_beta

LAKE = Path(os.environ.get("EDGAR_LAKE", "research/data_cache/edgar_lake")).expanduser()
LEDGER = LedgerRoot.canonical()
COST = "conservative"  # US small-cap: wider spreads — the honest (never-relaxed) cost 档
ADV_WINDOW, ADV_FLOOR, PRICE_FLOOR, BOTTOM_FRAC = 63, 5.0e5, 2.0, 0.5
FAMILY = "nsi_dilution"  # SAME family as the large-cap round — continues the trial count
MIN_NAMES = 20
BETA_WINDOW = 252  # ~1y causal rolling window for the realized-beta report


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

    Distinct cache filename from `smallcap_sue_pead_e2e.py`'s — that cache may have been built
    BEFORE qs-aj8/#457 (share concepts unblocked in `bulk.CONCEPT_TAGS`), so reusing its parquet
    would silently serve a share-less frame. Only quarters whose zip is actually on disk are
    parsed — the newest requested quarter may not be published by SEC yet."""
    available = [q for q in quarters if (fsds_dir(LAKE) / f"{q}.zip").exists()]
    if not available:
        raise FileNotFoundError(
            f"no EDGAR fsds zips under {fsds_dir(LAKE)} — run the archiver first"
        )
    out = LAKE / "derived" / f"edgar_records_nsi_shares_{available[0]}_{available[-1]}.parquet"
    if out.exists():
        return pd.read_parquet(out)
    cik_map = load_cik_tickers(LAKE / "raw" / "edgar" / "company_tickers.json")
    print(
        f"parsing {len(available)} EDGAR quarters (one-off, share concepts included)...", flush=True
    )
    recs = load_bulk_records(available, root=LAKE, cik_to_ticker=cik_map)
    out.parent.mkdir(parents=True, exist_ok=True)
    recs.to_parquet(out, index=False)
    return recs


def annual_freeze(panel: pd.DataFrame) -> pd.DataFrame:
    """Freeze ``panel`` at each calendar year's first trading day, held (ffill) within the year.

    The annual-rebalance twin of `fundamental_events.monthly_freeze`: an annually-rebalanced
    book only acts on year starts, so an intra-year filing is not traded until the NEXT
    rebalance — genuinely different turnover/holding mechanics from the filing-driven daily
    score (not just a bigger ``holding=`` number on the same book). Still fully causal: each
    frozen value is read from the frozen date itself, which the daily PIT score already knows
    as of that date."""
    idx = panel.index
    naive = idx.tz_localize(None) if getattr(idx, "tz", None) is not None else idx
    first_days = idx[~naive.to_period("Y").duplicated()]  # first trading day of each year
    return panel.reindex(first_days).reindex(panel.index).ffill()


def _quintile_ls(score: pd.DataFrame) -> pd.DataFrame:
    """Dollar-neutral: long top-score quintile, short bottom quintile, equal weight."""
    n = score.notna().sum(axis=1)
    k = (n // 5).clip(lower=1)
    top = score.rank(axis=1, ascending=False).le(k, axis=0)
    bot = score.rank(axis=1, ascending=True).le(k, axis=0)
    w = top.astype(float).div(2 * k, axis=0) - bot.astype(float).div(2 * k, axis=0)
    return w.where(n >= MIN_NAMES, 0.0).fillna(0.0)


def _zscore(df: pd.DataFrame) -> pd.DataFrame:
    return df.sub(df.mean(axis=1), axis=0).div(df.std(axis=1).replace(0.0, pd.NA), axis=0)


def nsi_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Filing-driven dilution factor: long shrinking floats, short expanding ones."""
    return _quintile_ls(bundle["nsi"])


def nsi_annual_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """SAME score, frozen to one calendar-year snapshot and traded on that schedule."""
    return _quintile_ls(annual_freeze(bundle["nsi"]))


def nsi_mom_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Composite: z(NSI) + z(12-1 momentum) — buybacks that the tape confirms."""
    nsi = bundle["nsi"]
    mom = momentum_score(bundle["close"], lookback=252, gap=21).where(nsi.notna())
    return _quintile_ls(_zscore(nsi).add(_zscore(mom), fill_value=0.0))


# exp_id, signal, lookback, holding — pre-registered, one filing-driven, one genuinely
# different (annual-rebalance) construction, one composite cross-check
BATTERY = [
    ("smallcap_nsi_h126", nsi_ls, 252, 126),
    ("smallcap_nsi_annual", nsi_annual_ls, 252, 252),
    ("smallcap_nsi_mom_h126", nsi_mom_ls, 252, 126),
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
    share_records = records[
        records["concept"].isin(
            (
                "CommonStockSharesOutstanding",
                "WeightedAverageNumberOfDilutedSharesOutstanding",
                "WeightedAverageNumberOfSharesOutstandingBasic",
                "CommonStockSharesIssued",
            )
        )
    ]
    if share_records.empty:
        print(
            "EMPTY share-count records — qs-aj8/#457 fix should have unblocked these; "
            "check the bulk archive / CONCEPT_TAGS before trusting anything downstream."
        )
        return

    nsi = net_issuance_score(records, close.index, window_days=252)
    nsi = nsi.reindex(columns=close.columns).where(close.notna())

    # AC #1: report coverage BEFORE trusting a single Sharpe number — if it is too thin,
    # that is the honest deliverable, not a forced run.
    names_with_nsi = int(nsi.notna().any().sum())
    cells = int(nsi.notna().sum().sum())
    per_day = nsi.notna().sum(axis=1)
    print(
        f"panel {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index.min().date()}..{close.index.max().date()})\n"
        f"SMALL-CAP NSI COVERAGE: {names_with_nsi}/{close.shape[1]} names carry an NSI "
        f"({100 * names_with_nsi / max(1, close.shape[1]):.0f}%), {cells:,} date x name cells; "
        f"per-day live names median {per_day.median():.0f} max {per_day.max():.0f}; "
        f"{share_records['ticker'].nunique()} tickers with >=1 share-count fact, "
        f"{len(share_records):,} share facts"
    )
    if per_day.median() < MIN_NAMES:
        print(
            f"\nDATA-INSUFFICIENT: median live-name count ({per_day.median():.0f}) is below "
            f"MIN_NAMES={MIN_NAMES} — reporting coverage, NOT forcing a battery run. "
            "See ticket qs-y7y AC #1."
        )
        return

    mkt = close.pct_change(fill_method=None).mean(axis=1)
    gross_engine = VectorEngine()  # fee=0 diagnostic only — never gated, never ledgered

    print(
        f"\n{'exp_id':<24}{'gross_Sh':>9}{'net_Sh':>8}{'beta_med':>10}{'net_w_med':>11}{'DSR':>7}"
        f"{'MaxDD':>9}  verdict  n_trials  blocked_by"
    )
    print("-" * 112)
    out: dict[str, dict[str, object]] = {}
    oos_by_exp: dict[str, pd.Series] = {}  # feeds the CSCV/CPCV PBO cross-check after the loop
    for exp_id, sig, lb, hold in BATTERY:
        embargo = max(int(lb), int(hold))
        # us.stock is a permissive market (allow_short=True) -> MarketStructure.enforce is a
        # no-op inside run_experiment, so this PRE-enforcement weight panel (computed once,
        # fee=0.0 diagnostic engine, never gated/ledgered) is the ACTUAL traded book. The
        # _quintile_ls construction is meant to be dollar-neutral by definition (top notional
        # == bottom notional), but pandas .rank(method="average") ties can break that in
        # practice — measure it, never assume it (the qs-y7y audit's C7 lesson: a "dollar
        # -neutral" book quietly ran 63.5% net long with financing uncharged).
        gross_oos, gross_weights, _ = gross_engine.oos_returns(
            sig, {"close": close, "nsi": nsi}, n_folds=5, embargo=embargo, fee=0.0
        )
        gross_sharpe = compute_metrics((1 + gross_oos).cumprod(), periods_per_year=252).sharpe
        net_exposure = gross_weights.sum(axis=1)  # Sigma w per day: 0 = dollar-neutral
        net_w_med = float(net_exposure.median())
        net_w_abs_p95 = float(net_exposure.abs().quantile(0.95))
        gross_notional_med = float(gross_weights.abs().sum(axis=1).median())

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
        m = res.detail["metrics"]
        dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
        prob = float(dsr.detail.get("prob", float("nan"))) if dsr else float("nan")
        n_trials_eff = int(dsr.detail.get("n_trials", 1)) if dsr else 1
        blocked = ",".join(g.name for g in res.gates if g.severity.value == "fail") or "-"
        oos = res.detail["oos_returns"]
        oos_by_exp[exp_id] = oos
        beta_series = rolling_beta(oos, mkt.reindex(oos.index), window=BETA_WINDOW)
        beta_med = float(beta_series.median()) if beta_series.notna().any() else float("nan")
        beta_abs_p95 = (
            float(beta_series.abs().quantile(0.95)) if beta_series.notna().any() else float("nan")
        )
        out[exp_id] = {
            "verdict": res.verdict,
            "gross_sharpe": round(float(gross_sharpe), 3),
            "net_sharpe": round(res.sharpe, 3),
            "cagr": round(float(m.get("cagr", 0.0)), 4),
            "max_dd": round(float(res.detail["max_dd"]), 4),
            "dsr_prob": round(prob, 3),
            "n_trials_effective": n_trials_eff,
            "blocked_by": blocked.split(","),
            "realized_beta_median": round(beta_med, 3),
            "realized_beta_abs_p95": round(beta_abs_p95, 3),
            "corr_vs_ew_market": round(float(oos.corr(mkt.reindex(oos.index))), 3),
            "net_exposure_median": round(net_w_med, 4),
            "net_exposure_abs_p95": round(net_w_abs_p95, 4),
            "gross_notional_median": round(gross_notional_med, 4),
        }
        print(
            f"{exp_id:<24}{float(gross_sharpe):>+9.2f}{res.sharpe:>+8.2f}{beta_med:>+10.2f}"
            f"{net_w_med:>+11.3f}{prob:>7.2f}{float(res.detail['max_dd']):>+9.1%}  "
            f"{res.verdict:<8} {n_trials_eff:>8}  {blocked}"
        )

    # Overfitting cross-check over the 3-arm battery (AC: BOTH CSCV and CPCV — low PBO alone
    # is not evidence of edge, a uniformly-bad grid can score a good-looking PBO too). All 3
    # arms share lookback=252 and embargo=max(lookback,holding)=252, so their OOS return
    # series line up on one index — a legitimate returns_matrix, not a re-gated sweep (this
    # is diagnostic only, never touches the ledger or n_trials).
    def _num(d: dict[str, object], key: str, default: float = 0.0) -> float:
        try:
            return float(d.get(key, default))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return float("nan")

    pbo_matrix = pd.DataFrame(oos_by_exp).dropna(how="any")
    cscv = cscv_pbo(pbo_matrix, n_splits=12)
    cpcv = cpcv_pbo(pbo_matrix, n_groups=6, n_test_groups=2, embargo=252)
    print(
        f"\nOVERFITTING CROSS-CHECK (3-arm battery, {len(pbo_matrix)} aligned OOS days): "
        f"CSCV PBO={_num(cscv, 'pbo'):.3f} (n_splits={int(_num(cscv, 'n_splits'))}) | "
        f"CPCV PBO={_num(cpcv, 'pbo'):.3f} (n_groups=6/test=2, n_paths={int(_num(cpcv, 'n_paths'))})"
    )
    out["_overfitting_crosscheck"] = {
        "cscv_pbo": round(_num(cscv, "pbo"), 3),
        "cscv_n_splits": int(_num(cscv, "n_splits")),
        "cpcv_pbo": round(_num(cpcv, "pbo"), 3),
        "cpcv_n_paths": int(_num(cpcv, "n_paths")),
        "n_configs": 3,
    }

    (LEDGER.parent / "smallcap_nsi_results.json").write_text(json.dumps(out, indent=2))
    print("\n" + json.dumps(out, indent=2))
    print(
        "\n(family='nsi_dilution' — SAME family as the S&P 500 round, so DSR is charged over "
        "the WHOLE cumulative campaign, not restarted. gross_Sh is a fee=0.0 diagnostic on the "
        "SAME signal/embargo/folds via a throwaway VectorEngine (never gated, never ledgered); "
        "net_Sh is run_experiment's gated OOS Sharpe at the conservative us.stock cost scenario. "
        "realized_beta is a rolling 252d CAUSAL beta to the small-cap-universe equal-weight "
        "return, median across the OOS path — dollar-neutral is NOT beta-neutral, so this is "
        "reported alongside Sharpe for every arm, never omitted. net_w_med/net_exposure_median "
        "is Sigma(w) (net dollar exposure, +long/-short) on the SAME pre-enforcement book "
        "run_experiment actually trades (us.stock enforce() is a no-op, allow_short=True) — "
        "gross_notional_median (~1.0 for a clean top/bottom-quintile L/S) is reported alongside "
        "it so a nonzero net reads as a REAL tilt, not a units artifact. financing is NOT "
        "charged anywhere in this harness (run_experiment has no risk_free/borrow-cost "
        "parameter) — a nonzero net exposure here is unmodeled directional/funding cost on "
        "top of the reported Sharpe, never self-financing by assumption. LOW PBO IS NOT "
        "EVIDENCE OF EDGE ON ITS OWN — a uniformly-bad 3-arm grid can still score a "
        "good-looking PBO (nothing here beats the OOS median by luck if nothing beats it at "
        "all); PBO is read ALONGSIDE the DSR REJECTs above, never as a substitute for them.)"
    )


if __name__ == "__main__":
    main()
