"""qs-co3z step 1: parse the whole FSDS archive with the extended map and report what the
US fundamental block can actually be built from.

Reports coverage per concept before any factor is written, because a factor whose input is
present for 20% of the cross-section is not a factor — it is a subsample with a name.
"""

import json
import pathlib
import sys

import pandas as pd

sys.path.insert(0, "src")
from quant.data.fundamentals.bulk import CONCEPT_TAGS, read_quarter_zip

FSDS = pathlib.Path.home() / "workspace" / "zc" / "data_lake" / "raw" / "edgar" / "fsds"
OUT = pathlib.Path.home() / "workspace" / "zc" / "quant" / "research" / "fundamental_us"
OUT.mkdir(parents=True, exist_ok=True)

tick_path = FSDS.parent / "company_tickers.json"
cik_to_ticker: dict[str, str] = {}
if tick_path.exists():
    raw = json.loads(tick_path.read_text())
    rows = raw.values() if isinstance(raw, dict) else raw
    for r in rows:
        cik_to_ticker[str(r["cik_str"]).zfill(10)] = str(r["ticker"])
print(f"cik->ticker map: {len(cik_to_ticker)}", flush=True)

zips = sorted(FSDS.glob("*.zip"))
print(f"parsing {len(zips)} quarters with {len(CONCEPT_TAGS)} concepts ...", flush=True)
parts = []
for i, z in enumerate(zips, 1):
    try:
        rec = read_quarter_zip(z, cik_to_ticker=cik_to_ticker)
        parts.append(rec)
    except Exception as exc:  # a bad quarter must not kill a 65-quarter build
        print(f"  SKIP {z.stem}: {type(exc).__name__}: {exc}", flush=True)
        continue
    if i % 10 == 0:
        print(f"  {i}/{len(zips)}  rows so far {sum(len(p) for p in parts)}", flush=True)

rec = pd.concat(parts, ignore_index=True)
print(
    f"\nrecords {len(rec)}  CIKs {rec['cik'].nunique()}  tickers {rec['ticker'].nunique()}",
    flush=True,
)
print(f"period_end {rec['period_end'].min().date()} -> {rec['period_end'].max().date()}")
print(f"filed_date {rec['filed_date'].min().date()} -> {rec['filed_date'].max().date()}")

cov = rec.groupby("concept")["cik"].nunique().sort_values(ascending=False)
print(f"\n{'concept':<38}{'CIKs':>8}")
for c, n in cov.items():
    print(f"  {c:<36}{n:>8}")
absent = sorted(set(CONCEPT_TAGS) - set(cov.index))
print(f"\nnever reported: {absent}")

rec.to_parquet(OUT / "edgar_records.parquet", index=False)
print(f"\nsaved {OUT / 'edgar_records.parquet'}")
