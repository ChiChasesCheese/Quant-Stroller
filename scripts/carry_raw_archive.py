"""Archive the long-history carry inputs into the raw zone, vendor-verbatim (qs-2ytu.7).

Three public, keyless vendors, each into its own ``<raw root>/raw/<vendor>/`` partition
(ADR-0002: raw = vendor-verbatim, append-only; bars/panel are derived on read by
:mod:`quant.data.raw_carry`):

* ``fred/DTB3.csv`` — FRED 3-month T-bill secondary-market rate (discount basis, %, daily,
  1954->). Fills the financing rate before the committed ``UST3M`` series starts (1990-01-09).
* ``fred/DGS10.csv`` — FRED 10-year constant-maturity Treasury yield (%, daily, 1962->); the
  bond leg of podZ's equity-vs-bond rebalancing study (qs-2ytu.5).
* ``fred/DGS2.csv``, ``fred/DGS5.csv`` — the 2y / 5y CMT yields (qs-2ytu.27, podAO).
* ``fiscaldata/auctions_query_notes_bonds.csv`` — US Treasury note/bond auction results
  1979-> (Fiscal Data ``auctions_query``): the PIT auction event table of podAO (qs-2ytu.27).
* ``french/F-F_International_Countries{,_Wout_Div}.zip`` — Kenneth French's country portfolios
  (MSCI/Bloomberg-based, monthly, 1975->) with and WITHOUT dividends; ``with - without`` on the
  value-weighted market column is each country's dividend return.
* ``shiller/ie_data.xls`` — Robert Shiller's S&P Composite monthly price and dividend (1871->);
  ``D / P`` is the S&P dividend yield before ``INDX/SP500TR`` starts (1988-01-04).

Stdlib only (runs in any python; no ``quant`` import, same as ``scripts/eodhd_archive.py``).
A file that already exists is NEVER overwritten — raw is append-only; a refresh lands as a new
dated file name (``--refresh``). Every write is recorded in ``<vendor>/manifest.jsonl`` with the
URL, byte count, sha256 and UTC fetch time, so a later reader can tell exactly which bytes a
result was computed from.

    python scripts/carry_raw_archive.py --root /path/to/new/empty/dir   # then rsync raw/ to fornax
    python scripts/carry_raw_archive.py                                 # $QUANT_RAW_ROOT / fornax default
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen

_FRENCH = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{name}.zip"

#: (vendor, file name, url). The file name is the vendor's own where it has one.
SOURCES: tuple[tuple[str, str, str], ...] = (
    ("fred", "DTB3.csv", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3"),
    # qs-2ytu.5 (podZ): 10y constant-maturity Treasury yield (H.15, %, daily, 1962->) — the
    # bond leg of the equity-vs-bond month-end rebalancing pod is a CMT-10 total return
    # rebuilt from this yield (``quant.data.raw_carry.cmt_total_return``).
    ("fred", "DGS10.csv", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"),
    # qs-2ytu.27 (podAO): 2y / 5y constant-maturity Treasury yields (H.15, %, daily; DGS2
    # 1976->, DGS5 1962->) — the 2y/5y legs of the Treasury supply-calendar pod.
    ("fred", "DGS2.csv", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2"),
    ("fred", "DGS5.csv", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS5"),
    # qs-2ytu.27 (podAO): every nominal + TIPS + FRN Treasury NOTE/BOND auction 1979-> from
    # Fiscal Data ``auctions_query`` (announcement / auction / issue dates, term, offering
    # amount). One page: ~2.8k rows << the 10k page cap; the reader asserts it is not full.
    (
        "fiscaldata",
        "auctions_query_notes_bonds.csv",
        "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/"
        "auctions_query?format=csv&filter=security_type:in:(Note,Bond)&sort=auction_date"
        "&page%5Bsize%5D=10000",
    ),
    (
        "french",
        "F-F_International_Countries.zip",
        _FRENCH.format(name="F-F_International_Countries"),
    ),
    (
        "french",
        "F-F_International_Countries_Wout_Div.zip",
        _FRENCH.format(name="F-F_International_Countries_Wout_Div"),
    ),
    (
        "shiller",
        "ie_data.xls",
        "https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/ie_data.xls",
    ),
)


def _root(arg: str | None) -> Path:
    return Path(arg or os.environ.get("QUANT_RAW_ROOT") or "~/workspace/zc/data_lake").expanduser()


def _fetch(url: str, timeout: float) -> bytes:
    req = Request(url, headers={"User-Agent": "quant-research raw archiver"})
    with urlopen(req, timeout=timeout) as resp:
        return bytes(resp.read())


def archive(
    root: Path, *, refresh: bool = False, timeout: float = 120.0
) -> list[dict[str, object]]:
    """Fetch every source not yet archived under ``root/raw``; return the manifest rows written."""
    written: list[dict[str, object]] = []
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d")
    for vendor, name, url in SOURCES:
        vdir = root / "raw" / vendor
        target = vdir / name
        if target.exists():
            if not refresh:
                print(f"  skip {vendor}/{name} (archived; raw is append-only)")
                continue
            stem, dot, ext = name.partition(".")
            target = vdir / f"{stem}.{stamp}{dot}{ext}"
            if target.exists():
                print(f"  skip {vendor}/{target.name} (already refreshed today)")
                continue
        payload = _fetch(url, timeout)
        if not payload:
            raise SystemExit(f"{url} returned an empty body — nothing archived")
        vdir.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        tmp.write_bytes(payload)
        tmp.replace(target)
        row: dict[str, object] = {
            "file": target.name,
            "url": url,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "fetched_utc": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        }
        with (vdir / "manifest.jsonl").open("a") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        written.append(row)
        print(f"  wrote {vendor}/{target.name} ({len(payload):,} B, sha256 {row['sha256']})")
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=None, help="raw root (default $QUANT_RAW_ROOT / fornax)")
    ap.add_argument("--refresh", action="store_true", help="write a dated re-fetch next to each")
    args = ap.parse_args(argv)
    root = _root(args.root)
    print(f"carry raw archive -> {root}/raw")
    archive(root, refresh=args.refresh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
