"""SEC EDGAR bulk raw-zone archiver — quarterly Financial Statement Data Sets.

Writes the **raw zone only** (vendor-verbatim zips, no parsing, no renames) under
``<root>/raw/edgar/…`` following the ``data/raw.py`` zone convention; parsing to
the normalized record schema happens on read in ``quant.data.fundamentals.bulk``.
Never commit the data — the raw zone is gitignored/local (fornax default root, or
``--root`` / ``$QUANT_RAW_ROOT`` anywhere else).

Tiers:

* ``fsds``        — ``<yyyy>q<q>.zip`` quarterly flat files (~30-130MB each; the whole
                    market's numeric XBRL facts per quarter). Resumable: existing zips
                    are skipped, a 404 (future quarter not yet published) is skipped.
* ``tickers``     — ``company_tickers.json`` (cik -> ticker map), refreshed each run.
* ``submissions`` — ``data.sec.gov/submissions/CIK{cik}.json`` for the requested CIKs
                    (incremental freshness probe between quarterly drops; verbatim JSON).

SEC fair-access policy: every request carries a User-Agent identifying us, and the
loop stays far below 10 req/s (sequential + sleep).

Usage:
    uv run python scripts/edgar_bulk_archive.py --root ~/workspace/zc/data_lake \\
        --start 2010q1 --end 2026q1
    uv run python scripts/edgar_bulk_archive.py --root <root> --tiers submissions \\
        --ciks 0000320193,0000789019
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# scripts/ is not a package; make src/quant importable when run directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.data.fundamentals.bulk import fsds_dir, quarter_ids

FSDS_URL = "https://www.sec.gov/files/dera/data/financial-statement-data-sets/{q}.zip"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
USER_AGENT = "quant-research chizhang2048@gmail.com"
SLEEP_S = 0.3  # sequential + 0.3s pause: ~3 req/s worst case, well under SEC's 10/s


def _get(url: str, timeout: float = 600.0) -> bytes | None:
    """Fetch one URL politely; None on HTTP 404 (future quarter), raise otherwise."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()  # type: ignore[no-any-return]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def archive_fsds(root: Path, start: str, end: str) -> int:
    dest = fsds_dir(root)
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for q in quarter_ids(start, end):
        out = dest / f"{q}.zip"
        if out.exists() and out.stat().st_size > 0:
            print(f"skip {q} (already archived)")
            continue
        data = _get(FSDS_URL.format(q=q))
        if data is None:
            print(f"skip {q} (404 — not yet published)")
            continue
        tmp = out.with_suffix(".zip.part")
        tmp.write_bytes(data)  # atomic-ish: partial downloads never look complete
        os.replace(tmp, out)
        n += 1
        print(f"ok   {q} ({len(data) / 1e6:.0f} MB)")
        time.sleep(SLEEP_S)
    return n


def archive_tickers(root: Path) -> None:
    data = _get(TICKERS_URL, timeout=60.0)
    if data is None:
        raise RuntimeError("company_tickers.json returned 404")
    out = Path(root).expanduser() / "raw" / "edgar" / "company_tickers.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"ok   company_tickers.json ({len(data) / 1e6:.1f} MB)")


def archive_submissions(root: Path, ciks: list[str]) -> None:
    dest = Path(root).expanduser() / "raw" / "edgar" / "submissions"
    dest.mkdir(parents=True, exist_ok=True)
    for cik in ciks:
        cik10 = f"{int(cik):010d}"
        data = _get(SUBMISSIONS_URL.format(cik=cik10), timeout=60.0)
        if data is None:
            print(f"skip CIK{cik10} (404)")
            continue
        (dest / f"CIK{cik10}.json").write_bytes(data)
        print(f"ok   CIK{cik10}.json")
        time.sleep(SLEEP_S)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True, help="raw-zone root (…/raw/edgar/ lives under it)")
    ap.add_argument("--tiers", default="fsds,tickers", help="comma list: fsds,tickers,submissions")
    ap.add_argument("--start", default="2010q1")
    ap.add_argument("--end", default=f"{time.gmtime().tm_year}q4")
    ap.add_argument("--ciks", default="", help="comma list of CIKs for the submissions tier")
    args = ap.parse_args()

    root = Path(args.root).expanduser()
    tiers = {t.strip() for t in args.tiers.split(",") if t.strip()}
    if "fsds" in tiers:
        archive_fsds(root, args.start, args.end)
    if "tickers" in tiers:
        archive_tickers(root)
    if "submissions" in tiers:
        ciks = [c for c in args.ciks.split(",") if c.strip()]
        if not ciks:
            ap.error("--tiers submissions needs --ciks")
        archive_submissions(root, ciks)


if __name__ == "__main__":
    main()
