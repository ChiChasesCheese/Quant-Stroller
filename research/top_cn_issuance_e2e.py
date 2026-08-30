"""逃顶 CN analog — A股新股上市强度 top-state through the overlay gate (fornax).

Cross-market leg of qs-tpx, signal #4 的 A 股版: no EDGAR here, but the jqdata
lake itself carries the PIT listing record — a stock's first traded bar IS its
issuance event (超级 IPO 排队吸血 ≈ 新股上市潮吸血). The state reuses
:func:`quant.alpha.top_states.issuance_supply_state` verbatim on synthesized
"records" whose ``filing_date`` = each code's first bar across the FULL 5511-
stock dataset (survivorship-free, not just index members).

Book: the committed 12-1 momentum long-only top-quartile on the PIT-masked
hs300+zz500 panel. Costs: cn central scenario (20 bps side incl. stamp-duty
asymmetry); market="cn.stock" wires T+1/limit structure + 244d annualization.

GUARD as in the US run: must beat market-near-high plus the naive de-risk trio.
Runs on fornax (CN_DATASET=~/dataset/cn_stock):

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/top_cn_issuance_e2e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from top_issuance_supply_e2e import nearhigh_state
from top_overlay_e2e import baseline_constructs, evaluate_top_state, report

from quant.alpha.top_states import issuance_supply_state
from quant.data.cn_ashare import cn_ohlcv_panels, cn_root
from quant.data.issuance.source import empty_records
from quant.strategy.top_overlay import TopOverlay


def cn_listing_records(root: Path) -> pd.DataFrame:
    """Synthesized issuance records: one row per code, filing_date = its listing day.

    Every per-code parquet carries the FULL dataset calendar with NaN padding
    before listing, so the listing day is the first non-NaN close — not the first
    row. Codes already trading on the dataset's first day are **left-censored**
    (their true listing predates coverage) and are dropped: keeping them would
    manufacture one giant fake issuance cluster on day one.
    """
    rows = []
    censor_day: pd.Timestamp | None = None
    for p in sorted((root / "daily" / "price").glob("*.parquet")):
        df = pd.read_parquet(p, columns=["date", "close"])
        listed = df.loc[df["close"].notna(), "date"]
        if listed.empty:
            continue
        first = listed.min()
        if censor_day is None:
            censor_day = pd.Timestamp(df["date"].min())
        if first <= censor_day:
            continue  # left-censored: listed before coverage starts
        rows.append((p.stem, first))
    return pd.DataFrame(
        {
            "accession": [c for c, _ in rows],
            "form_type": "S-1",  # reuse the issuance state's default form filter
            "company": [c for c, _ in rows],
            "cik": "",
            "filing_date": pd.to_datetime([d for _, d in rows], utc=True),
            "file_name": "",
        },
        columns=empty_records().columns,
    )


def main() -> None:
    root = cn_root()
    close = cn_ohlcv_panels("hs300+zz500")["close"]
    if close.index.tz is None:
        close.index = close.index.tz_localize("UTC")
    records = cn_listing_records(root)
    print(
        f"cn panel {close.shape} ({close.index[0].date()} -> {close.index[-1].date()}); "
        f"listings {len(records)} ({records['filing_date'].min().date()} -> "
        f"{records['filing_date'].max().date()})\n"
    )
    state = issuance_supply_state(records, close.index)
    hot = int((state > 0).sum())
    print(
        f"state>0 on {hot} of {len(state)} days ({hot / len(state):.0%}); max {state.max():.2f}\n"
    )
    results = evaluate_top_state(
        state,
        family="top_cn_issuance",
        close=close,
        n_trials=3,  # this run: derisk 0.5, derisk 1.0, nearhigh guard variant
        extra_constructs={
            "guard_nearhigh": TopOverlay(nearhigh_state(close)),
            **baseline_constructs(close),
        },
        market="cn.stock",
    )
    report(results)
    print(
        "\n(CN leg of the 逃顶 family — the derisk rows must beat guard_nearhigh AND "
        "base_* on the same gate. 2007/2015 tops are inside the panel; REJECT is an "
        "acceptable, honest outcome.)"
    )


if __name__ == "__main__":
    main()
