"""CFTC COT raw-zone archiver — persist vendor-verbatim Socrata payloads.

Writes the **raw stage only** (contract ``config/data_contracts/cftc_cot.yaml``):
vendor columns verbatim, one parquet per report family under
``<root>/raw/cftc/cot_<dataset>.parquet``, plus a single derived column
``published_at`` (the Friday 15:30 ET release stamp, UTC) so the publication
lag is materialized where every consumer must see it. Keyless API, natively
incremental — re-running IS the refresh: fetch resumes from the last stored
``report_date`` minus a 30-day overlap and dedupes on the vendor row id.

Usage (fornax or local):
    uv run python scripts/cot_archive.py --root ~/workspace/zc/data_lake
    uv run python scripts/cot_archive.py --root /tmp/lake --datasets legacy --start 2015-01-01
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
from loguru import logger

from quant.data.cot import COT_DATASETS, cot_published_at, fetch_cot

_OVERLAP_DAYS = 30  # refetch window over the stored tail (restatements are rare but free)


def archive_dataset(
    dataset: str,
    root: Path,
    *,
    start: str | None = None,
    contract_codes: list[str] | None = None,
) -> Path:
    """Incrementally archive one report family; returns the parquet path."""
    out = root / "raw" / "cftc" / f"cot_{dataset}.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)

    existing = pd.read_parquet(out) if out.exists() else pd.DataFrame()
    fetch_start: pd.Timestamp | str | None = start
    if not existing.empty:
        tail = pd.to_datetime(existing["report_date_as_yyyy_mm_dd"]).max()
        fetch_start = tail - pd.Timedelta(days=_OVERLAP_DAYS)
        logger.info("{}: stored through {}, refreshing from {}", dataset, tail, fetch_start)

    fresh = fetch_cot(dataset, start=fetch_start, contract_codes=contract_codes)
    if fresh.empty:
        logger.info("{}: nothing new", dataset)
        return out
    fresh = fresh.copy()
    fresh["published_at"] = pd.to_datetime(fresh["report_date_as_yyyy_mm_dd"]).map(cot_published_at)

    combined = pd.concat([existing, fresh], ignore_index=True)
    key = (
        ["id"]
        if "id" in combined.columns
        else ["cftc_contract_market_code", "report_date_as_yyyy_mm_dd"]
    )
    combined = combined.drop_duplicates(subset=key, keep="last").sort_values(
        ["report_date_as_yyyy_mm_dd", "cftc_contract_market_code"]
    )
    combined.to_parquet(out, index=False)
    logger.info("{}: {} rows -> {}", dataset, len(combined), out)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="data-lake root")
    parser.add_argument(
        "--datasets",
        default=",".join(COT_DATASETS),
        help=f"comma-separated subset of {sorted(COT_DATASETS)}",
    )
    parser.add_argument("--start", default=None, help="first fetch floor (ISO date)")
    parser.add_argument(
        "--codes", default=None, help="comma-separated cftc_contract_market_code filter"
    )
    args = parser.parse_args()
    codes = args.codes.split(",") if args.codes else None
    for dataset in args.datasets.split(","):
        archive_dataset(dataset.strip(), args.root, start=args.start, contract_codes=codes)


if __name__ == "__main__":
    main()
