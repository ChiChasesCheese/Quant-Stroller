"""edgar_bulk_sue_pead — pipeline acceptance for the SEC EDGAR bulk fundamentals path.

End-to-end proof that the bulk ingest (quarterly Financial Statement Data Sets →
normalized RECORD_COLS → PIT first-print events) feeds a real gated experiment on a
wide survivorship-free universe. The strategy itself is the classic time-series SUE
PEAD (Foster-Olsen-Shevlin seasonal random walk: surprise = NI_q - NI_{q-4}, scaled
by the trailing std of the last 8 seasonal surprises — no analyst forecasts needed),
monthly cross-sectional quintile L/S. The verdict is whatever the gates say —
REJECT is a valid deliverable; the deliverable is the *pipeline*.

Phases (all resumable / cache-first):
  1. parse the archived quarters into one derived records parquet (all filers);
  2. contract check: validate a real quarter against us.edgar_fundamentals;
  3. SUE events for the price universe -> PIT-anchored daily panel;
  4. run_experiment (market="us.stock", measured costs) x the preregistered
     holding sweep {21, 63}; ledger rows land in research/ledger/edgar_bulk_*.

Run (after `scripts/edgar_bulk_archive.py --root $EDGAR_LAKE`):
    EDGAR_LAKE=~/Code/quant/research/data_cache/edgar_lake \
    QUANT_DATA_CACHE=~/Code/quant/.baseline_cache \
    uv run python research/edgar_bulk_pead.py
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from quant.data.artifacts import clean_panel
from quant.data.contract import load_catalog, validate_contract
from quant.data.fundamentals.bulk import (
    load_bulk_records,
    load_cik_tickers,
    quarter_ids,
    read_quarter_zip,
)
from quant.data.fundamentals.pit import first_announced, select_duration
from quant.data.universe import SP500Universe
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LAKE = Path(os.environ.get("EDGAR_LAKE", "research/data_cache/edgar_lake")).expanduser()
CACHE = Path(os.environ.get("QUANT_DATA_CACHE", ".baseline_cache")).expanduser()
QUARTERS = quarter_ids("2010q1", "2026q1")
START, END = pd.Timestamp("2012-01-01", tz="UTC"), pd.Timestamp("2026-06-30", tz="UTC")
STALE_DAYS = 120  # SUE expires if no fresh filing (delisting / stopped reporting)


def build_records() -> pd.DataFrame:
    """Parse every archived quarter once into a derived parquet (cache-first)."""
    out = LAKE / "derived" / f"edgar_records_{QUARTERS[0]}_{QUARTERS[-1]}.parquet"
    if out.exists():
        return pd.read_parquet(out)
    cik_map = load_cik_tickers(LAKE / "raw" / "edgar" / "company_tickers.json")
    print(f"parsing {len(QUARTERS)} quarters (one-off, ~4min)...", flush=True)
    recs = load_bulk_records(QUARTERS, root=LAKE, cik_to_ticker=cik_map)
    out.parent.mkdir(parents=True, exist_ok=True)
    recs.to_parquet(out, index=False)
    return recs


def contract_check() -> None:
    c = load_catalog()["us.edgar_fundamentals"]
    sample = read_quarter_zip(LAKE / "raw" / "edgar" / "fsds" / f"{QUARTERS[-1]}.zip")
    v = validate_contract(c, sample, asof=pd.Timestamp.now(tz="UTC"), check_coverage_start=False)
    print(f"[contract] us.edgar_fundamentals on {QUARTERS[-1]}: {v.verdict.value}")
    for ck in v.checks:
        print(f"  {ck.severity.value.upper():4} {ck.name}: {ck.message}")


def close_panel() -> pd.DataFrame:
    """Adjusted-close panel from the baseline cache (all provisioned us.stock names)."""
    cols: dict[str, pd.Series] = {}
    for sym_dir in sorted((CACHE / "us" / "stock").iterdir()):
        f = sym_dir / "1d" / "bars.csv"
        if not f.exists():
            continue
        df = pd.read_csv(f, usecols=["ts", "close"])
        s = pd.Series(df["close"].to_numpy(), index=pd.to_datetime(df["ts"], utc=True))
        cols[sym_dir.name] = s[~s.index.duplicated(keep="last")]
    close = pd.DataFrame(cols).sort_index()
    return close.loc[(close.index >= START) & (close.index <= END)]


def sue_events(records: pd.DataFrame, tickers: list[str]) -> pd.DataFrame:
    """First-print quarterly NetIncome -> standardized unexpected earnings per event."""
    ni = records[(records["concept"] == "NetIncome") & (records["ticker"].isin(tickers))]
    quarterly = first_announced(select_duration(ni, min_days=80, max_days=100))
    frames: list[pd.DataFrame] = []
    for _ticker, g in quarterly.groupby("ticker"):
        g = g.sort_values("period_end").reset_index(drop=True)
        prior = g[["period_end", "value"]].rename(columns={"period_end": "pe", "value": "v_prior"})
        prior["key"] = prior["pe"] + pd.Timedelta(days=365)
        m = pd.merge_asof(
            g,
            prior.sort_values("key")[["key", "v_prior"]],
            left_on="period_end",
            right_on="key",
            direction="nearest",
            tolerance=pd.Timedelta(days=50),
        )
        surprise = m["value"] - m["v_prior"]
        m["sue"] = surprise / surprise.rolling(8, min_periods=4).std()
        frames.append(m[["ticker", "filed_date", "sue"]].dropna())
    return pd.concat(frames, ignore_index=True)


def sue_panel(events: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """PIT daily panel: each SUE visible from its filed_date, expiring after STALE_DAYS."""
    cols: dict[str, pd.Series] = {}
    for ticker, g in events.groupby("ticker"):
        s = pd.Series(g["sue"].to_numpy(), index=pd.DatetimeIndex(g["filed_date"]))
        s = s[~s.index.duplicated(keep="last")].sort_index()
        filed = pd.Series(s.index, index=s.index)
        idx = s.index.union(dates)
        val = s.reindex(idx).ffill().reindex(dates)
        last_filed = filed.reindex(idx).ffill().reindex(dates)
        age = (pd.Series(dates, index=dates) - last_filed).dt.days
        cols[str(ticker)] = val.where(age <= STALE_DAYS)
    return pd.DataFrame(cols, index=dates)


def monthly(panel: pd.DataFrame) -> pd.DataFrame:
    """Freeze the panel at each month's first trading day (held within the month)."""
    first_days = panel.groupby(panel.index.to_period("M")).head(1).index
    frozen = panel.reindex(first_days).reindex(panel.index).ffill()
    return frozen


def quintile_ls(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Dollar-neutral: long top-SUE quintile, short bottom quintile, equal weight."""
    sue = bundle["sue"]
    n = sue.notna().sum(axis=1)
    k = (n // 5).clip(lower=1)
    top = sue.rank(axis=1, ascending=False).le(k, axis=0)
    bot = sue.rank(axis=1, ascending=True).le(k, axis=0)
    w = top.astype(float).div(2 * k, axis=0) - bot.astype(float).div(2 * k, axis=0)
    return w.where(n >= 20, 0.0).fillna(0.0)  # stand down when the cross-section is thin


def main() -> None:
    records = build_records()
    n_facts, n_ciks = len(records), records["cik"].nunique()
    print(
        f"[coverage] {len(QUARTERS)} quarters, {n_facts:,} facts, {n_ciks:,} CIKs, "
        f"concepts: {records['concept'].value_counts().to_dict()}"
    )
    contract_check()

    raw_close = close_panel()
    members = SP500Universe().membership_matrix(pd.DatetimeIndex(raw_close.index))
    mask = members.reindex(columns=raw_close.columns).fillna(False).astype(bool)
    # same recipe as us_ohlcv_panels: PIT membership mask, then the sanctioned cleaner
    # (delisted names in the vendor cache carry corrupt-tick artifacts)
    cleaned, _n, dropped = clean_panel(raw_close.where(mask))
    close = (
        cleaned[[c for c in cleaned.columns if c not in set(dropped)]]
        .dropna(how="all", axis=1)
        .dropna(how="all", axis=0)
    )
    print(
        f"[prices] close panel {close.shape} (PIT-masked + cleaned; "
        f"dropped {len(dropped)} garbage tickers, NaN'd {_n} cells)"
    )

    events = sue_events(records, list(close.columns))
    print(f"[events] {len(events):,} SUE events across {events['ticker'].nunique()} tickers")
    sue = monthly(sue_panel(events, pd.DatetimeIndex(close.index)))
    sue = sue.reindex(columns=close.columns).where(close.notna())  # PIT + clean coherent

    for holding in (21, 63):
        res = run_experiment(
            quintile_ls,
            {"close": close, "sue": sue},
            family="edgar_bulk_sue_pead",
            lookback=1,
            holding=holding,
            n_trials=1,  # preregistered config; cumulative DSR adds the sweep via the ledger
            ledger_root=LedgerRoot.canonical(),
            exp_id=f"edgar_bulk_pead_h{holding}",
            market="us.stock",
        )
        print(f"\n[verdict h={holding}] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}")
        for g in res.gates:
            print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
