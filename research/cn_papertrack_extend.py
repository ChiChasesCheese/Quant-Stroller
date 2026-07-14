"""cn_papertrack_extend — thaw the CN clock: jqdata skeleton + AkShare increment -> paper-track.

The fornax jqdata parquet is frozen at 2026-06-26, so the CN market-neutral guidance-PEAD sleeve's
out-of-sample clock cannot tick. This script (idempotent, cron-friendly) pulls the free East-money
increment, splices it seam-clean onto the jqdata history, recomputes the causal monthly
market-neutral weights, and replays the book through the real ``LiveEngine`` path — extending the
paper track's END to the latest available trading day.

Runs on fornax (where ~/dataset/cn_stock lives; cloud routines cannot reach it):

    scripts/fornax 'python research/cn_papertrack_extend.py --max-codes 120'

Writes the three-piece track set under research/paper_track/cn_pead_neutral/ (committable) and a
forward-accumulated spliced-close parquet under $QUANT_CN_EXT_DIR (gitignored, fornax-local).
"""

from __future__ import annotations

import argparse
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.cn_ashare import cn_fin_forecast
from quant.data.cn_splice import splice_close, splice_guidance
from quant.data.sources.akshare_cn_src import AksharedCNSource
from quant.data.sources.cn_stock_src import CNStockSource
from quant.papertrack.cn_pead import cn_pead_neutral_book, pead_neutral_weights
from quant.papertrack.track import run_track

DATASET = Path(os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock")))
EXT_DIR = Path(
    os.environ.get("QUANT_CN_EXT_DIR", str(Path.home() / "workspace/zc/quant_cnext/store"))
)
START = datetime(2005, 1, 1, tzinfo=UTC)
OVERLAP_DAYS = 10  # fetch akshare from before the freeze so a common rebase anchor exists


def _universe() -> list[str]:
    codes: set[str] = set()
    for idx in ("hs300", "zz500"):
        c = pd.read_parquet(DATASET / "index" / f"components_{idx}.parquet")
        codes |= set(c["code"].astype(str))
    return sorted(codes)


def _jqdata_close(codes: list[str], end: datetime) -> dict[str, pd.Series]:
    src = CNStockSource(root=str(DATASET))
    out: dict[str, pd.Series] = {}
    for code in codes:
        bars = src.fetch_bars(Symbol(market="cn", kind="stock", code=code), START, end)
        if not bars.empty:
            out[code] = bars.set_index("ts")["close"]
    return out


def _spliced_close(
    jq_close: dict[str, pd.Series], freeze: pd.Timestamp, today: datetime, ak: AksharedCNSource
) -> pd.DataFrame:
    """Per-code splice of jqdata history with the akshare hfq increment."""
    overlap_start = freeze - pd.Timedelta(days=OVERLAP_DAYS)
    cols: dict[str, pd.Series] = {}
    n_new_days = 0
    for i, (code, jq) in enumerate(jq_close.items()):
        try:
            inc = ak.fetch_bars(Symbol(market="cn", kind="stock", code=code), overlap_start, today)
        except Exception as exc:
            print(f"  [warn] {code}: akshare increment failed ({exc!r}); jqdata-only")
            cols[code] = jq
            continue
        inc_s = inc.set_index("ts")["close"] if not inc.empty else pd.Series(dtype=float)
        try:
            spliced = splice_close(jq, inc_s)
        except Exception as exc:
            print(f"  [warn] {code}: splice failed ({exc!r}); jqdata-only")
            spliced = jq
        n_new_days = max(n_new_days, int((spliced.index > freeze).sum()))
        cols[code] = spliced
        if i % 25 == 0:
            time.sleep(0.5)  # be polite to East-money
    print(f"  spliced {len(cols)} codes; up to {n_new_days} new trading days past the freeze")
    return pd.DataFrame(cols).sort_index()


def _guidance(freeze: pd.Timestamp, ak: AksharedCNSource) -> pd.DataFrame:
    """jqdata fin_forecast (<=freeze) + akshare guidance increment (recent report periods)."""
    jq_ff = cn_fin_forecast(root=str(DATASET))
    # recent report-period ends akshare re-publishes around now
    periods = ["20260331", "20260630", "20260930"]
    try:
        inc = ak.fetch_guidance(periods)
    except Exception as exc:
        print(f"  [warn] akshare guidance failed ({exc!r}); jqdata-only")
        inc = pd.DataFrame()
    spliced = splice_guidance(jq_ff, inc, freeze=freeze)
    n_new = (
        0
        if inc.empty
        else int(
            (pd.to_datetime(inc["pub_date"]).dt.tz_localize(None) > freeze.tz_localize(None)).sum()
        )
    )
    print(f"  guidance rows: {len(spliced)} (jqdata {len(jq_ff)} + {n_new} fresh akshare)")
    return spliced


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--max-codes", type=int, default=0, help="cap universe (0 = all) for a quick run"
    )
    p.add_argument("--out-root", default="research/paper_track")
    args = p.parse_args(argv)

    today = datetime.now(UTC)
    codes = _universe()
    if args.max_codes:
        codes = codes[: args.max_codes]
    print(f"universe: {len(codes)} codes; freeze thaw target {today.date()}")

    jq_close = _jqdata_close(codes, today)
    freeze = max(s.index.max() for s in jq_close.values())
    print(f"jqdata freeze date: {freeze.date()}")

    ak = AksharedCNSource()
    close = _spliced_close(jq_close, freeze, today, ak)

    # synthetic equal-weight INDEX = the IF/IC hedge leg (a shortable market)
    ew_ret = close.pct_change(fill_method=None).mean(axis=1).fillna(0.0)
    close_h = close.copy()
    close_h["INDEX"] = 100.0 * (1 + ew_ret).cumprod()

    guidance = _guidance(freeze, ak)
    weights = pead_neutral_weights(close_h, guidance, frac=0.2, index_col="INDEX")

    # forward-accumulated spliced store (gitignored, fornax-local)
    EXT_DIR.mkdir(parents=True, exist_ok=True)
    close_h.to_parquet(EXT_DIR / "cn_pead_neutral_close.parquet")

    book = cn_pead_neutral_book(weights, universe=tuple(close_h.columns))
    res = run_track(book, panel={"close": close_h}, out_root=Path(args.out_root))
    m = res.metrics
    last_ts = res.equity.index[-1][0]
    n_oos = int((close.index > freeze).sum())
    print(
        f"\ncn_pead_neutral paper-track extended -> END {last_ts.date()} "
        f"(+{n_oos} OOS trading days past the {freeze.date()} freeze)\n"
        f"  Sharpe {m.sharpe:.2f}  CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}  "
        f"final ${res.equity.iloc[-1]:,.0f}\n"
        f"  reconcile (live vs paper twin): {res.reconcile.summary()}\n"
        f"  three-piece set -> {res.out_dir}"
    )


if __name__ == "__main__":
    main()
