"""PMData L0 archiver -- archive as much as the trial quota allows (vendor-verbatim parquet/zip).

PMData (pmdata.dev) is a paid vendor of tick-level Polymarket history; the current free trial
allows **15 day-archives/month + 1000 single-market (slug) downloads/month**. User decision
(2026-07-09): it is an alternative L0 feed and a second source for reconciling the self-built 12h
pipeline, used as test data to validate the architecture -- so this script must be
**budget-aware** (local monthly bookkeeping, refuses once the quota is spent) and **idempotent**
(already-archived items are skipped, never burning quota twice).

Endpoints (docs 2026-07-09):
  slug API: GET https://api.pmdata.dev/download/{data_type}/{slug}.parquet
  day  API: GET https://api.pmdata.dev/polymarket/{series}/{data_type}/{fname}.zip
  data_type in {poly_l2 (order-book snapshots + price changes), onchain_fills (on-chain fills)}
  auth: header ``api_key``, from ``$PMDATA_API_KEY`` (.env, never commit it).

Usage:
  python -m scripts.pmdata_archive --slugs fed-decision-in-july-825 --data-type onchain_fills
  python -m scripts.pmdata_archive --day xrp-5m:poly_l2:2026-06-22
Storage layout:
  <root>/raw/pmdata/<data_type>/<slug>.parquet     slug API output
  <root>/raw/pmdata/day/<fname>.zip                day API output
  <root>/raw/pmdata/budget.json                    local monthly bookkeeping
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import requests
from loguru import logger

from quant.data.raw import raw_root

PMDATA_BASE = "https://api.pmdata.dev"
SLUG_LIMIT = 1000  # free trial / month
DAY_LIMIT = 15  # free trial / month


class Budget:
    """Local monthly quota bookkeeping -- keeps an idempotency slip from burning through the
    trial limit (the vendor has no balance-query endpoint)."""

    def __init__(self, path: Path, *, slug_limit: int = SLUG_LIMIT, day_limit: int = DAY_LIMIT):
        self.path = path
        self.slug_limit = slug_limit
        self.day_limit = day_limit
        self.month = datetime.now(tz=UTC).strftime("%Y-%m")
        state = json.loads(path.read_text()) if path.exists() else {}
        if state.get("month") != self.month:
            state = {"month": self.month, "slug_used": 0, "day_used": 0}
        self.state = state

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state))

    def slug_remaining(self) -> int:
        return self.slug_limit - int(self.state["slug_used"]) if "slug_used" in self.state else 0

    def day_remaining(self) -> int:
        return self.day_limit - int(self.state["day_used"]) if "day_used" in self.state else 0

    def spend_slug(self) -> None:
        if self.slug_remaining() <= 0:
            raise RuntimeError(
                f"PMData slug quota exhausted ({self.slug_limit}/month); try again next month"
            )
        self.state["slug_used"] = int(self.state["slug_used"]) + 1
        self._save()

    def spend_day(self) -> None:
        if self.day_remaining() <= 0:
            raise RuntimeError(
                f"PMData day quota exhausted ({self.day_limit}/month); try again next month"
            )
        self.state["day_used"] = int(self.state["day_used"]) + 1
        self._save()


def plan_slug_pulls(slugs: list[str], *, data_type: str, root: Path | str | None) -> list[str]:
    """Idempotent: slugs already archived are skipped (never burn quota twice)."""
    out = raw_root(root) / "raw" / "pmdata" / data_type
    return [s for s in slugs if not (out / f"{s}.parquet").exists()]


def _api_key() -> str:
    # qs-6yyk.8: pmdata_api_key was Settings' only reader — retired (zero other readers) in
    # favor of a direct env read, consistent with the other data-plane env vars in CONTEXT.md's
    # whitelist.
    key = os.environ.get("PMDATA_API_KEY", "")
    if not key:
        raise RuntimeError(
            "PMDATA_API_KEY is not set (.env); the key belongs to the user's PMData trial account"
        )
    return key


def download_slugs(
    slugs: list[str], *, data_type: str, root: Path | str | None = None, timeout: float = 300.0
) -> list[Path]:
    base = raw_root(root) / "raw" / "pmdata"
    budget = Budget(base / "budget.json")
    todo = plan_slug_pulls(slugs, data_type=data_type, root=root)
    logger.info(
        "pmdata slugs: {} to pull ({} cached), {} remaining this month",
        len(todo),
        len(slugs) - len(todo),
        budget.slug_remaining(),
    )
    got: list[Path] = []
    for slug in todo:
        budget.spend_slug()
        resp = requests.get(
            f"{PMDATA_BASE}/download/{data_type}/{slug}.parquet",
            headers={"api_key": _api_key()},
            timeout=timeout,
        )
        if resp.status_code == 404:
            logger.warning(
                "pmdata: {} has no {} data (404); quota already counted", slug, data_type
            )
            continue
        resp.raise_for_status()
        f = base / data_type / f"{slug}.parquet"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(resp.content)
        got.append(f)
        logger.info("pmdata: {} -> {} ({} bytes)", slug, f, len(resp.content))
    return got


def download_day(
    series: str,
    data_type: str,
    date: str,
    *,
    root: Path | str | None = None,
    timeout: float = 600.0,
) -> Path | None:
    base = raw_root(root) / "raw" / "pmdata"
    fname = f"{series}_{data_type}_{date}.zip"
    f = base / "day" / fname
    if f.exists():
        logger.info("pmdata day: {} cached", fname)
        return f
    budget = Budget(base / "budget.json")
    budget.spend_day()
    resp = requests.get(
        f"{PMDATA_BASE}/polymarket/{series}/{data_type}/{fname}",
        headers={"api_key": _api_key()},
        timeout=timeout,
    )
    if resp.status_code == 404:
        logger.warning("pmdata day: {} does not exist (404); quota already counted", fname)
        return None
    resp.raise_for_status()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(resp.content)
    logger.info("pmdata day: {} ({} bytes)", f, len(resp.content))
    return f


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=None)
    ap.add_argument("--slugs", nargs="*", default=[])
    ap.add_argument("--data-type", default="onchain_fills", choices=["onchain_fills", "poly_l2"])
    ap.add_argument("--day", default=None, help="series:data_type:YYYY-MM-DD")
    args = ap.parse_args()
    if args.slugs:
        download_slugs(args.slugs, data_type=args.data_type, root=args.root)
    if args.day:
        series, dtype, date = args.day.split(":")
        download_day(series, dtype, date, root=args.root)


if __name__ == "__main__":
    main()
