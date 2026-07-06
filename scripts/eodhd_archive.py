"""EODHD L0 raw-zone archiver — persist vendor-verbatim payloads into a local data lake.

Layer contract (see ``src/quant/data/DATA_SOURCES_REPORT.html``): this script writes the
**L0 / raw zone only** — vendor columns verbatim, no renames, no tz handling, no
adjustment logic. L1 canonical bars are derived later through the ``DataSource``
adapters; research code reads L2 panels. Keeping L0 immutable is what lets us re-audit
vendor adjustment bugs (the MO spinoff case) years after the fact.

Designed to run unattended on fornax (borrowed box, ~6.5T free on /home):

* standalone — stdlib + pandas/pyarrow only (the ``zc`` env data stack), no quant import;
* resumable — every completed fetch is checkpointed to ``_state/done.txt`` and described
  in ``_state/manifest.jsonl``; re-running skips finished work;
* budget-aware — EODHD meters ~100k API credits/day (eod=1, intraday=5, ...); the local
  spend estimate is periodically calibrated against the server-side truth
  (``/api/user``.``apiRequests``) so wrong weight guesses cannot blow the cap;
* ``--loop`` — when the daily budget is exhausted, sleep until the next UTC midnight and
  continue; a multi-day full archive is one tmux session.

Tiers (most perishable first — intraday history is a sliding window, EOD is not):

* ``lists`` — exchange symbol lists (US listed + delisted, FOREX, CC, GBOND, INDX);
* ``t0``   — intraday 1m/5m/1h for the priority universe (S&P 500 current members +
             core ETFs + FX majors + top crypto). 1m depth is only ~120 days: what is
             not pulled today is gone;
* ``t1``   — full-history EOD for all US Common Stock/ETF/Preferred (listed AND
             delisted — survivorship-free), all FOREX pairs, all CC, all GBOND, all INDX;
* ``t2``   — dividends + splits event tables for the t1 US equity set (spinoff-checker
             fodder);
* ``t3``   — news-sentiment daily aggregates for listed US common stocks.

Usage (fornax):
    python scripts/eodhd_archive.py --root ~/workspace/zc/data_lake \\
        --env-file ~/workspace/zc/quant/.env \\
        --sp500-csv ~/workspace/zc/quant/market_data/reference/sp500_constituents.csv \\
        --loop
Smoke (local):
    python scripts/eodhd_archive.py --root /tmp/lake --tiers lists,t1 --limit 3
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

BASE = "https://eodhd.com/api"

# Credit weight per endpoint family (EODHD "API consumption" doc). Guesses are fine:
# the budget is recalibrated against /api/user every CALIBRATE_EVERY requests.
WEIGHTS = {"list": 1, "eod": 1, "div": 1, "splits": 1, "intraday": 5, "sentiments": 10}
CALIBRATE_EVERY = 250

US_EQUITY_TYPES = {"Common Stock", "ETF", "Preferred Stock"}

CORE_ETFS = [
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "XLF",
    "XLE",
    "XLK",
    "XLV",
    "XLI",
    "XLP",
    "XLU",
    "XLY",
    "XLB",
    "GLD",
    "TLT",
    "IEF",
    "HYG",
    "LQD",
    "EEM",
    "EFA",
    "USO",
    "UNG",
]
FX_MAJORS = [
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "NZDUSD",
    "EURGBP",
    "EURJPY",
    "EURCHF",
]
CC_TOP = [
    "BTC-USD",
    "ETH-USD",
    "SOL-USD",
    "BNB-USD",
    "XRP-USD",
    "ADA-USD",
    "DOGE-USD",
    "LTC-USD",
    "DOT-USD",
    "AVAX-USD",
    "LINK-USD",
    "MATIC-USD",
]
# Observed depth boundaries (probed 2026-07-05): 1m ~120d, 5m ~600d, 1h from ~2020-10.
INTRADAY_PLAN = [
    ("1m", 118),
    ("5m", 595),
    ("1h", None),  # None -> from H1_EPOCH_START in <=595d chunks
]
H1_START = datetime(2020, 10, 1, tzinfo=UTC)


class BudgetExhaustedError(Exception):
    pass


class Budget:
    """Daily API-credit budget with server-side calibration."""

    def __init__(self, api_key: str, cap: int) -> None:
        self.api_key = api_key
        self.cap = cap
        self.spent = 0
        self._since_calibration = 0

    def charge(self, weight: int) -> None:
        if self.spent + weight > self.cap:
            raise BudgetExhaustedError(f"budget cap {self.cap} reached (spent~{self.spent})")
        self.spent += weight
        self._since_calibration += 1
        if self._since_calibration >= CALIBRATE_EVERY:
            self.calibrate()

    def calibrate(self) -> None:
        self._since_calibration = 0
        try:
            with urllib.request.urlopen(
                f"{BASE}/user?api_token={self.api_key}&fmt=json", timeout=30
            ) as resp:
                info = json.loads(resp.read())
            actual = int(info.get("apiRequests", self.spent))
            log(f"budget calibrate: local~{self.spent} server={actual}")
            self.spent = max(self.spent, actual)
        except Exception as exc:  # calibration is best-effort
            log(f"budget calibrate failed (keeping local estimate): {exc}")

    def reset(self) -> None:
        self.spent = 0
        self._since_calibration = 0


def log(msg: str) -> None:
    print(f"[{datetime.now(tz=UTC).isoformat(timespec='seconds')}] {msg}", flush=True)


def sleep_until_utc_reset() -> None:
    now = datetime.now(tz=UTC)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
    secs = (tomorrow - now).total_seconds()
    log(f"daily budget exhausted -> sleeping {secs / 3600:.1f}h until UTC reset")
    time.sleep(secs)


class Archiver:
    def __init__(self, root: Path, api_key: str, budget: Budget) -> None:
        self.root = root
        self.raw = root / "raw" / "eodhd"
        self.state = root / "_state"
        self.state.mkdir(parents=True, exist_ok=True)
        self.api_key = api_key
        self.budget = budget
        self._done_path = self.state / "done.txt"
        self.done: set[str] = (
            set(self._done_path.read_text().split()) if self._done_path.exists() else set()
        )
        self._manifest = (self.state / "manifest.jsonl").open("a")
        self._failures = (self.state / "failures.jsonl").open("a")

    # -- plumbing ---------------------------------------------------------------
    def _get(self, path: str, params: dict[str, Any], weight: int) -> Any | None:
        """GET an endpoint; returns parsed JSON, or None for a permanent no-data reply."""
        self.budget.charge(weight)
        qs = urllib.parse.urlencode({**params, "api_token": self.api_key, "fmt": "json"})
        url = f"{BASE}/{path}?{qs}"
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=90) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as err:
                if err.code in (402, 403, 404, 422):  # permanent for this key/symbol
                    return None
                if err.code == 429:
                    log(f"429 on {path} -> sleeping 65s")
                    time.sleep(65)
                    continue
                time.sleep(5 * 3**attempt)  # 5xx: 5/15/45s
            except (TimeoutError, urllib.error.URLError, json.JSONDecodeError):
                time.sleep(5 * 3**attempt)
        raise OSError(f"giving up on {path} after retries")

    def _finish(self, key: str, path: Path | None, meta: dict[str, Any]) -> None:
        self._manifest.write(
            json.dumps(
                {
                    "key": key,
                    "path": str(path.relative_to(self.root)) if path else None,
                    "fetched_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
                    **meta,
                }
            )
            + "\n"
        )
        self._manifest.flush()
        self.done.add(key)
        with self._done_path.open("a") as fh:
            fh.write(key + "\n")

    def _fail(self, key: str, exc: Exception) -> None:
        self._failures.write(
            json.dumps(
                {
                    "key": key,
                    "error": f"{type(exc).__name__}: {exc}",
                    "at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
                }
            )
            + "\n"
        )
        self._failures.flush()

    def _rows_to_parquet(self, rows: list[dict[str, Any]], path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        df = pd.DataFrame(rows)  # vendor columns verbatim — this is the L0 contract
        df.to_parquet(path, index=False)
        return len(df)

    # -- tiers ------------------------------------------------------------------
    def tier_lists(self) -> None:
        jobs = [
            ("US", {}),
            ("US", {"delisted": 1}),
            ("FOREX", {}),
            ("CC", {}),
            ("GBOND", {}),
            ("INDX", {}),
        ]
        for exchange, params in jobs:
            suffix = "_delisted" if params.get("delisted") else ""
            key = f"list/{exchange}{suffix}/{datetime.now(tz=UTC):%Y-%m}"
            if key in self.done:
                continue
            rows = self._get(f"exchange-symbol-list/{exchange}", params, WEIGHTS["list"])
            if rows is None:
                self._fail(key, OSError("forbidden/no-data"))
                continue
            path = self.raw / "symbol_lists" / f"{exchange}{suffix}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(rows))
            self._finish(key, path, {"count": len(rows)})
            log(f"list {exchange}{suffix}: {len(rows)} symbols")

    def _symbol_list(self, exchange: str, delisted: bool = False) -> list[dict[str, Any]]:
        suffix = "_delisted" if delisted else ""
        path = self.raw / "symbol_lists" / f"{exchange}{suffix}.json"
        if not path.exists():
            raise FileNotFoundError(f"{path} missing — run the 'lists' tier first")
        return json.loads(path.read_text())

    def us_equity_codes(self, *, include_delisted: bool = True) -> list[str]:
        rows = self._symbol_list("US")
        if include_delisted:
            rows = rows + self._symbol_list("US", delisted=True)
        codes = {r["Code"] for r in rows if r.get("Type") in US_EQUITY_TYPES}
        return sorted(codes)

    def sp500_current(self, csv_path: Path | None) -> list[str]:
        if csv_path is None or not csv_path.exists():
            log("no sp500 constituents csv — t0 falls back to core ETFs + majors only")
            return []
        df = pd.read_csv(csv_path)
        return sorted(df.loc[df["end_date"].isna(), "ticker"].astype(str))

    def tier_t0_intraday(self, sp500_csv: Path | None, limit: int | None) -> None:
        symbols = [f"{t}.US" for t in self.sp500_current(sp500_csv) + CORE_ETFS]
        symbols += [f"{p}.FOREX" for p in FX_MAJORS] + [f"{c}.CC" for c in CC_TOP]
        symbols = sorted(set(symbols))[:limit]
        today = f"{datetime.now(tz=UTC):%Y-%m-%d}"
        for sym in symbols:
            for interval, depth_days in INTRADAY_PLAN:
                key = f"intraday/{interval}/{sym}/{today}"
                if key in self.done:
                    continue
                try:
                    n = self._pull_intraday(sym, interval, depth_days)
                except BudgetExhaustedError:
                    raise
                except Exception as exc:
                    self._fail(key, exc)
                    continue
                path = self.raw / "intraday" / interval / f"{sym}.parquet"
                self._finish(key, path, {"rows": n})
                log(f"intraday {interval} {sym}: {n} rows")

    def _pull_intraday(self, sym: str, interval: str, depth_days: int | None) -> int:
        now = datetime.now(tz=UTC)
        start = now - timedelta(days=depth_days) if depth_days else H1_START
        frames, cursor = [], start
        while cursor < now:
            chunk_end = min(cursor + timedelta(days=595), now)
            rows = self._get(
                f"intraday/{sym}",
                {
                    "interval": interval,
                    "from": int(cursor.timestamp()),
                    "to": int(chunk_end.timestamp()),
                },
                WEIGHTS["intraday"],
            )
            if rows:
                frames.append(pd.DataFrame(rows))
            cursor = chunk_end
        path = self.raw / "intraday" / interval / f"{sym}.parquet"
        if not frames:
            return 0
        df = pd.concat(frames, ignore_index=True)
        if path.exists():  # forward accumulation: merge with what previous runs banked
            df = pd.concat([pd.read_parquet(path), df], ignore_index=True)
        ts_col = "timestamp" if "timestamp" in df.columns else df.columns[0]
        df = df.drop_duplicates(subset=[ts_col]).sort_values(ts_col)
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, index=False)
        return len(df)

    def tier_t1_eod(self, limit: int | None) -> None:
        jobs: list[tuple[str, list[str]]] = [
            ("US", self.us_equity_codes()),
            ("FOREX", [r["Code"] for r in self._symbol_list("FOREX")]),
            ("CC", [r["Code"] for r in self._symbol_list("CC")]),
            ("GBOND", [r["Code"] for r in self._symbol_list("GBOND")]),
            ("INDX", [r["Code"] for r in self._symbol_list("INDX")]),
        ]
        for exchange, codes in jobs:
            done_before = len(self.done)
            for code in codes[:limit]:
                key = f"eod/{exchange}/{code}"
                if key in self.done:
                    continue
                rows = self._get(f"eod/{code}.{exchange}", {"period": "d"}, WEIGHTS["eod"])
                path = self.raw / "eod" / exchange / f"{_safe(code)}.parquet"
                n = self._rows_to_parquet(rows, path) if rows else 0
                self._finish(key, path if rows else None, {"rows": n})
            log(f"eod {exchange}: +{len(self.done) - done_before} series this run")

    def tier_t2_events(self, limit: int | None) -> None:
        for kind in ("div", "splits"):
            done_before = len(self.done)
            for code in self.us_equity_codes()[:limit]:
                key = f"{kind}/US/{code}"
                if key in self.done:
                    continue
                rows = self._get(f"{kind}/{code}.US", {"from": "1990-01-01"}, WEIGHTS[kind])
                path = self.raw / kind / "US" / f"{_safe(code)}.json"
                if rows:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(rows))
                self._finish(key, path if rows else None, {"count": len(rows or [])})
            log(f"{kind} US: +{len(self.done) - done_before} this run")

    def tier_t3_sentiments(self, limit: int | None) -> None:
        listed = [r["Code"] for r in self._symbol_list("US") if r.get("Type") == "Common Stock"]
        done_before = len(self.done)
        for code in listed[:limit]:
            key = f"sentiments/US/{code}"
            if key in self.done:
                continue
            payload = self._get(
                "sentiments", {"s": f"{code}.US", "from": "2015-01-01"}, WEIGHTS["sentiments"]
            )
            rows = (payload or {}).get(f"{code}.US", [])
            path = self.raw / "sentiments" / "US" / f"{_safe(code)}.json"
            if rows:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(rows))
            self._finish(key, path if rows else None, {"count": len(rows)})
        log(f"sentiments US: +{len(self.done) - done_before} this run")


def _safe(code: str) -> str:
    return code.replace("/", "_")


def _load_key(env_file: Path | None) -> str:
    import os

    if env_file and env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("EODHD_API_KEY="):
                return line.split("=", 1)[1].strip()
    key = os.environ.get("EODHD_API_KEY", "")
    if not key:
        sys.exit("EODHD_API_KEY not found (pass --env-file or export it)")
    return key


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--env-file", type=Path, default=None)
    ap.add_argument("--sp500-csv", type=Path, default=None)
    ap.add_argument("--tiers", default="lists,t0,t1,t2,t3")
    ap.add_argument("--budget", type=int, default=90_000, help="daily API-credit cap")
    ap.add_argument("--limit", type=int, default=None, help="cap symbols per job (smoke)")
    ap.add_argument("--loop", action="store_true", help="sleep past daily resets until done")
    args = ap.parse_args()

    budget = Budget(_load_key(args.env_file), cap=args.budget)
    budget.calibrate()  # start from the server's view of today's spend
    arch = Archiver(args.root, budget.api_key, budget)
    tiers = [t.strip() for t in args.tiers.split(",") if t.strip()]

    while True:
        try:
            for tier in tiers:
                log(f"=== tier {tier} (spent~{budget.spent}/{budget.cap}) ===")
                if tier == "lists":
                    arch.tier_lists()
                elif tier == "t0":
                    arch.tier_t0_intraday(args.sp500_csv, args.limit)
                elif tier == "t1":
                    arch.tier_t1_eod(args.limit)
                elif tier == "t2":
                    arch.tier_t2_events(args.limit)
                elif tier == "t3":
                    arch.tier_t3_sentiments(args.limit)
                else:
                    sys.exit(f"unknown tier: {tier}")
            log(f"all tiers complete (spent~{budget.spent}); done={len(arch.done)} keys")
            return
        except BudgetExhaustedError:
            if not args.loop:
                log("budget exhausted — re-run tomorrow or use --loop")
                return
            sleep_until_utc_reset()
            budget.reset()
            budget.calibrate()


if __name__ == "__main__":
    main()
