"""qs-co3z step 1: parse the whole FSDS archive with the extended map and report what the
US fundamental block can actually be built from.

Reports coverage per concept before any factor is written, because a factor whose input is
present for 20% of the cross-section is not a factor — it is a subsample with a name.
"""

import pathlib
import sys

sys.path.insert(0, "src")
from quant.data.fundamentals.bulk import (
    CONCEPT_TAGS,
    company_ticker_map,
    read_archive,
)

OUT = pathlib.Path.home() / "workspace" / "zc" / "quant" / "research" / "fundamental_us"
OUT.mkdir(parents=True, exist_ok=True)

cik_to_ticker = company_ticker_map()
print(f"cik->ticker map: {len(cik_to_ticker)}", flush=True)
print(f"parsing the FSDS archive with {len(CONCEPT_TAGS)} concepts ...", flush=True)
rec = read_archive(cik_to_ticker=cik_to_ticker)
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
