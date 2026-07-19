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
  continue; a multi-day full archive is one tmux session;
* **natively incremental** — re-running IS the refresh, no operator judgment involved.
  What gets fetched is a pure function of the data's own state: file missing -> full
  history; symbol delisted -> frozen forever after the first pull; otherwise fetch from
  ``max stored date - 7d`` and **verify the overlap** against stored rows (EODHD
  restates close/adjusted_close across all history whenever a split/dividend lands —
  on mismatch the whole series is refetched, so one file never mixes two adjustment
  bases). Freshness stamps in checkpoint keys bound the refresh cadence: EOD daily,
  events/sentiments monthly, intraday daily.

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
import contextlib
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

BASE = "https://eodhd.com/api"

# Credit weight per endpoint family (EODHD "API consumption" doc). Guesses are fine:
# the budget is recalibrated against /api/user every CALIBRATE_EVERY requests.
WEIGHTS = {
    "list": 1,
    "eod": 1,
    "div": 1,
    "splits": 1,
    "intraday": 5,
    "sentiments": 10,
    "bulk": 1,
    "news": 5,
}
CALIBRATE_EVERY = 250

US_EQUITY_TYPES = {"Common Stock", "ETF", "Preferred Stock"}
FUND_TYPES = {"FUND", "Mutual Fund", "MUTUALFUND"}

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


class RateLimiter:
    """Thread-safe token bucket: cap request STARTS at ``max_per_min`` across all workers.

    EODHD allows ~1000 req/min; concurrent archiving must stay under that ceiling
    regardless of worker count. Clock/sleep are injectable for deterministic tests.
    """

    def __init__(
        self,
        max_per_min: int,
        *,
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.capacity = float(max_per_min)
        self.tokens = float(max_per_min)
        self.refill_per_sec = max_per_min / 60.0
        self._now = now
        self._sleep = sleep
        self._last = now()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                t = self._now()
                self.tokens = min(
                    self.capacity, self.tokens + (t - self._last) * self.refill_per_sec
                )
                self._last = t
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait = (1.0 - self.tokens) / self.refill_per_sec
            self._sleep(wait)


class Budget:
    """Daily API-credit budget with server-side calibration (thread-safe)."""

    def __init__(self, api_key: str, cap: int) -> None:
        self.api_key = api_key
        self.cap = cap
        self.spent = 0
        self._since_calibration = 0
        self._lock = threading.Lock()

    def charge(self, weight: int) -> None:
        with self._lock:
            if self.spent + weight > self.cap:
                raise BudgetExhaustedError(f"budget cap {self.cap} reached (spent~{self.spent})")
            self.spent += weight
            self._since_calibration += 1
            due = self._since_calibration >= CALIBRATE_EVERY
        if due:
            self.calibrate()

    def calibrate(self) -> None:
        with self._lock:
            self._since_calibration = 0
        try:
            with urllib.request.urlopen(
                f"{BASE}/user?api_token={self.api_key}&fmt=json", timeout=30
            ) as resp:
                info = json.loads(resp.read())
            actual = int(info.get("apiRequests", self.spent))
            log(f"budget calibrate: local~{self.spent} server={actual}")
            with self._lock:
                self.spent = max(self.spent, actual)
        except Exception as exc:  # calibration is best-effort
            log(f"budget calibrate failed (keeping local estimate): {exc}")

    def reset(self) -> None:
        with self._lock:
            self.spent = 0
            self._since_calibration = 0


def _assert_dates_naive(df: pd.DataFrame, context: str) -> None:
    """Write-end tz-contract enforcement (qs-eeg): the EOD/event zones declare
    ``timezone: naive (exchange date)`` — a ``date`` column carrying a tz offset
    (positive, negative, or Z) means the vendor drifted; fail loud instead of
    silently baking it into raw. Dtype-level checks first: O(1) for datetime64."""
    if "date" not in df.columns or df.empty:
        return
    col = df["date"]
    if isinstance(col.dtype, pd.DatetimeTZDtype):
        raise ValueError(
            f"{context}: `date` column is tz-aware ({col.dtype.tz}) but the contract "
            "declares naive exchange dates — vendor drift, refusing to write raw."
        )
    if col.dtype.kind == "M":  # naive datetime64 — matches the declaration
        return
    as_str = col.astype(str)
    tainted = as_str.str.contains(r"[+-]\d{2}:?\d{2}$|[Zz]$", regex=True, na=False)
    if bool(tainted.any()):
        example = as_str[tainted].iloc[0]
        raise ValueError(
            f"{context}: `date` values carry a timezone offset (e.g. {example!r}) but the "
            "contract declares naive exchange dates — vendor drift, refusing to write raw."
        )


def _assert_intraday_epoch(df: pd.DataFrame, sym: str) -> None:
    """The intraday contract is ``timezone: UTC (via timestamp)`` — the integer unix
    ``timestamp`` column IS the timezone carrier. Enforced on the FRESH vendor frame
    (no silent ``df.columns[0]`` fallback); the merge with previously banked parquet
    stays tolerant so a legacy file can't permanently brick a symbol's accumulation."""
    if "timestamp" not in df.columns or df["timestamp"].dtype.kind not in "iu":
        raise ValueError(
            f"intraday {sym}: no integer unix `timestamp` column (got "
            f"{list(df.columns)[:6]}) — the contract carries UTC via that column, "
            "refusing to write raw."
        )


def log(msg: str) -> None:
    print(f"[{datetime.now(tz=UTC).isoformat(timespec='seconds')}] {msg}", flush=True)


def sleep_until_utc_reset() -> None:
    now = datetime.now(tz=UTC)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
    secs = (tomorrow - now).total_seconds()
    log(f"daily budget exhausted -> sleeping {secs / 3600:.1f}h until UTC reset")
    time.sleep(secs)


class Archiver:
    def __init__(
        self,
        root: Path,
        api_key: str,
        budget: Budget,
        *,
        workers: int = 1,
        rate: RateLimiter | None = None,
    ) -> None:
        self.root = root
        self.raw = root / "raw" / "eodhd"
        self.state = root / "_state"
        self.state.mkdir(parents=True, exist_ok=True)
        self.api_key = api_key
        self.budget = budget
        self.workers = workers
        self.rate = rate
        self._lock = threading.Lock()  # guards done set + manifest/failures files
        self._exhausted = threading.Event()
        self._done_path = self.state / "done.txt"
        self.done: set[str] = (
            set(self._done_path.read_text().split()) if self._done_path.exists() else set()
        )
        self._manifest = (self.state / "manifest.jsonl").open("a")
        self._failures = (self.state / "failures.jsonl").open("a")

    def _run_pool(self, items: Iterable[Any], worker: Callable[[Any], None]) -> None:
        """Map ``worker`` over ``items`` on ``self.workers`` threads. A worker that
        hits the daily budget sets the exhausted flag; remaining items short-circuit,
        and the flag is re-raised after the pool drains so ``--loop`` sleeps to reset."""

        def guarded(item: Any) -> None:
            if self._exhausted.is_set():
                return
            try:
                worker(item)
            except BudgetExhaustedError:
                self._exhausted.set()

        if self.workers <= 1:
            for it in items:
                guarded(it)
        else:
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                list(pool.map(guarded, items))
        if self._exhausted.is_set():
            raise BudgetExhaustedError("daily budget reached mid-tier")

    # -- plumbing ---------------------------------------------------------------
    def _get(self, path: str, params: dict[str, Any], weight: int) -> Any | None:
        """GET an endpoint; returns parsed JSON, or None for a permanent no-data reply."""
        self.budget.charge(weight)
        if self.rate is not None:
            self.rate.acquire()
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
        with self._lock:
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
        with self._lock:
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
        _assert_dates_naive(df, str(path))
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

    # -- all-exchange (warehouse) coverage --------------------------------------
    # The core `lists`/`t1` tiers cover six exchanges (US/FOREX/CC/GBOND/INDX). For the full
    # data warehouse, `listsx`/`eodx` cover every stock exchange EODHD carries at this tier —
    # fetched once from the registry, then archived like US (per-exchange list, per-ticker EOD).

    def all_exchanges(self) -> list[dict[str, Any]]:
        """The EODHD exchange registry (Code/Name/Country/Currency), cached to raw (monthly)."""
        path = self.raw / "symbol_lists" / "_exchanges.json"
        key = f"exchanges/{datetime.now(tz=UTC):%Y-%m}"
        if path.exists() and key in self.done:
            return json.loads(path.read_text())  # type: ignore[no-any-return]
        rows = self._get("exchanges-list/", {}, WEIGHTS["list"])
        if not rows:
            if path.exists():
                return json.loads(path.read_text())  # type: ignore[no-any-return]
            raise OSError("exchanges-list returned nothing")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows))
        if key not in self.done:
            self._finish(key, path, {"count": len(rows)})
        log(f"exchanges registry: {len(rows)} exchanges")
        return rows

    def _exchange_codes(self, spec: str) -> list[str]:
        """Resolve --exchanges: 'all' -> every stock exchange in the registry (minus the core
        virtual ones already covered); else the comma list verbatim (e.g. 'TW,SA,MX')."""
        if spec == "all":
            core = {"US", "FOREX", "CC", "GBOND", "INDX", "MONEY", "EUFUND"}
            return sorted(
                str(r["Code"])
                for r in self.all_exchanges()
                if r.get("Code") and r["Code"] not in core
            )
        return [c.strip() for c in spec.split(",") if c.strip()]

    def tier_lists_global(self, exchanges: list[str]) -> None:
        """Symbol lists for arbitrary stock exchanges — **listed AND delisted**.

        Pulling only the listed feed would make every non-US cross-section survivorship-biased
        (names that later died are invisible), so each exchange archives both feeds exactly like
        US does."""
        month = f"{datetime.now(tz=UTC):%Y-%m}"
        for exchange in exchanges:
            for suffix, params in (("", {}), ("_delisted", {"delisted": 1})):
                key = f"list/{exchange}{suffix}/{month}"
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

    def _global_delisted_set(self, exchange: str) -> set[str]:
        """Codes on an exchange whose history is frozen (delisted and not re-listed)."""
        try:
            listed = {r["Code"] for r in self._symbol_list(exchange)}
            dead = self._symbol_list(exchange, delisted=True)
        except FileNotFoundError:
            return set()
        return {
            r["Code"] for r in dead if r.get("Type") in US_EQUITY_TYPES and r["Code"] not in listed
        }

    def tier_eod_global(self, exchanges: list[str], limit: int | None) -> None:
        """Full-history EOD for arbitrary stock exchanges' equities (warehouse breadth).

        Reuses ``_refresh_eod`` (exchange-generic). Non-US lists carry no delisted feed, so
        every code is refreshable (daily freshness key); US keeps its frozen-delisted path via
        the dedicated ``t1`` tier. Run ``listsx`` first so the symbol lists exist."""
        today = f"{datetime.now(tz=UTC):%Y-%m-%d}"
        for exchange in exchanges:
            try:
                rows = self._symbol_list(exchange)
            except FileNotFoundError:
                log(f"eodx {exchange}: no symbol list — run listsx first")
                continue
            delisted = self._global_delisted_set(exchange)  # survivorship-free: include the dead
            with contextlib.suppress(FileNotFoundError):
                # delisted feed not archived yet → listed-only for this exchange
                rows = rows + self._symbol_list(exchange, delisted=True)
            codes = sorted({r["Code"] for r in rows if r.get("Type") in US_EQUITY_TYPES})
            counter = {"series": 0, "new_rows": 0}

            def work(
                code: str,
                exchange: str = exchange,
                counter: dict[str, int] = counter,
                delisted: set[str] = delisted,
            ) -> None:
                path = self.raw / "eod" / exchange / f"{_safe(code)}.parquet"
                frozen = code in delisted
                if frozen and path.exists():  # delisted history never changes
                    return
                key = f"eod/{exchange}/{code}" if frozen else f"eod/{exchange}/{code}/{today}"
                if key in self.done:
                    return
                try:
                    n, mode = self._refresh_eod(exchange, code, path)
                except BudgetExhaustedError:
                    raise
                except Exception as exc:  # per-symbol contract/IO failure: record, move on
                    self._fail(key, exc)
                    return
                self._finish(key, path if path.exists() else None, {"rows": n, "mode": mode})
                with self._lock:
                    counter["series"] += 1
                    counter["new_rows"] += n

            self._run_pool(_select(codes, limit, None), work)
            log(f"eod {exchange}: {counter['series']} touched, +{counter['new_rows']} rows")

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

    def us_delisted_set(self) -> set[str]:
        """Codes whose history is frozen: archive once, never refresh.

        A code present in BOTH lists is treated as listed (relisted names keep
        refreshing).
        """
        listed = {r["Code"] for r in self._symbol_list("US")}
        return {
            r["Code"]
            for r in self._symbol_list("US", delisted=True)
            if r.get("Type") in US_EQUITY_TYPES and r["Code"] not in listed
        }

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
        _assert_intraday_epoch(df, sym)  # fresh vendor rows must carry the epoch column
        if path.exists():  # forward accumulation: merge with what previous runs banked
            df = pd.concat([pd.read_parquet(path), df], ignore_index=True)
        df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, index=False)
        return len(df)

    # Incremental refresh is *data-state-driven*, never judgment-driven: what gets
    # fetched is a pure function of (file exists?, symbol delisted?, max stored date).
    # EODHD restates close/adjusted_close across ALL history whenever a new split or
    # dividend lands, so naive appending would mix two adjustment bases in one file —
    # every incremental pull therefore re-fetches an OVERLAP_DAYS window and compares
    # it to the stored rows: match -> append, mismatch -> refetch the full history.
    OVERLAP_DAYS = 7

    def _refresh_eod(self, exchange: str, code: str, path: Path) -> tuple[int, str]:
        """Bring one EOD series up to date. Returns (new_rows, mode)."""
        endpoint, full_params = f"eod/{code}.{exchange}", {"period": "d"}
        if not path.exists():
            rows = self._get(endpoint, full_params, WEIGHTS["eod"])
            return self._rows_to_parquet(rows, path) if rows else 0, "full"
        stored = pd.read_parquet(path)
        if stored.empty or "date" not in stored.columns:
            rows = self._get(endpoint, full_params, WEIGHTS["eod"])
            return self._rows_to_parquet(rows, path) if rows else 0, "full-rewrite"
        last = str(stored["date"].max())
        frm = (pd.Timestamp(last) - pd.Timedelta(days=self.OVERLAP_DAYS)).date().isoformat()
        rows = self._get(endpoint, {**full_params, "from": frm}, WEIGHTS["eod"])
        if not rows:
            return 0, "no-new"
        fresh = pd.DataFrame(rows)
        _assert_dates_naive(fresh, str(path))  # only this run's new rows need the check
        if not _basis_matches(stored[stored["date"] >= frm], fresh[fresh["date"] <= last]):
            rows = self._get(endpoint, full_params, WEIGHTS["eod"])
            return self._rows_to_parquet(rows, path) if rows else 0, "full-basis-change"
        merged = (
            pd.concat([stored, fresh], ignore_index=True)
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
        )
        merged.to_parquet(path, index=False)
        return int((fresh["date"] > last).sum()), "incremental"

    def tier_t1_eod(self, limit: int | None, only: set[str] | None) -> None:
        delisted = self.us_delisted_set()
        jobs: list[tuple[str, list[str]]] = [
            ("US", self.us_equity_codes()),
            ("FOREX", [r["Code"] for r in self._symbol_list("FOREX")]),
            ("CC", [r["Code"] for r in self._symbol_list("CC")]),
            ("GBOND", [r["Code"] for r in self._symbol_list("GBOND")]),
            ("INDX", [r["Code"] for r in self._symbol_list("INDX")]),
        ]
        today = f"{datetime.now(tz=UTC):%Y-%m-%d}"
        for exchange, codes in jobs:
            counter = {"series": 0, "new_rows": 0}

            def work(
                code: str, exchange: str = exchange, counter: dict[str, int] = counter
            ) -> None:
                path = self.raw / "eod" / exchange / f"{_safe(code)}.parquet"
                frozen = exchange == "US" and code in delisted
                if frozen and path.exists():  # delisted history never changes
                    return
                key = f"eod/{exchange}/{code}" if frozen else f"eod/{exchange}/{code}/{today}"
                if key in self.done:
                    return
                try:
                    n, mode = self._refresh_eod(exchange, code, path)
                except BudgetExhaustedError:
                    raise
                except Exception as exc:  # per-symbol contract/IO failure: record, move on
                    self._fail(key, exc)
                    return
                self._finish(key, path if path.exists() else None, {"rows": n, "mode": mode})
                with self._lock:
                    counter["series"] += 1
                    counter["new_rows"] += n

            self._run_pool(_select(codes, limit, only), work)
            log(f"eod {exchange}: {counter['series']} touched, +{counter['new_rows']} rows")

    def tier_t2_events(self, limit: int | None, only: set[str] | None) -> None:
        """div/splits tables are tiny: refresh = full replace (always self-consistent).

        Listed codes re-pull at most once per month (month-stamped key); delisted
        histories are frozen after the first pull.
        """
        delisted = self.us_delisted_set()
        month = f"{datetime.now(tz=UTC):%Y-%m}"
        for kind in ("div", "splits"):
            done_before = len(self.done)

            def work(code: str, kind: str = kind) -> None:
                path = self.raw / kind / "US" / f"{_safe(code)}.json"
                frozen = code in delisted
                if frozen and path.exists():
                    return
                key = f"{kind}/US/{code}" if frozen else f"{kind}/US/{code}/{month}"
                if key in self.done:
                    return
                rows = self._get(f"{kind}/{code}.US", {"from": "1990-01-01"}, WEIGHTS[kind])
                if rows:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(rows))
                self._finish(key, path if rows else None, {"count": len(rows or [])})

            self._run_pool(_select(self.us_equity_codes(), limit, only), work)
            log(f"{kind} US: +{len(self.done) - done_before} this run")

    def tier_t3_sentiments(self, limit: int | None, only: set[str] | None) -> None:
        """Daily sentiment rows are append-only facts: incremental from the last
        stored date, de-duplicated on date, refreshed at most monthly."""
        listed = [r["Code"] for r in self._symbol_list("US") if r.get("Type") == "Common Stock"]
        month = f"{datetime.now(tz=UTC):%Y-%m}"
        done_before = len(self.done)

        def work(code: str) -> None:
            key = f"sentiments/US/{code}/{month}"
            if key in self.done:
                return
            path = self.raw / "sentiments" / "US" / f"{_safe(code)}.json"
            stored: list[dict[str, Any]] = json.loads(path.read_text()) if path.exists() else []
            frm = max((r["date"] for r in stored), default="2015-01-01")
            payload = self._get(
                "sentiments", {"s": f"{code}.US", "from": frm}, WEIGHTS["sentiments"]
            )
            fresh = (payload or {}).get(f"{code}.US", [])
            merged = {r["date"]: r for r in stored}
            merged.update({r["date"]: r for r in fresh})
            if merged:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(sorted(merged.values(), key=lambda r: r["date"])))
            self._finish(key, path if merged else None, {"count": len(merged)})

        self._run_pool(_select(sorted(listed), limit, only), work)
        log(f"sentiments US: +{len(self.done) - done_before} this run")

    def tier_bulk(self, exchanges: list[str]) -> None:
        """Whole-exchange last-day EOD in one call — cheap daily freshness across all markets.

        Archives ``bulk/<EX>/<date>.json`` (the vendor per-exchange snapshot). One request
        refreshes an entire exchange vs per-ticker eod; keyed by calendar day so a given day
        is pulled once. Defaults to US when no ``--exchanges`` given."""
        for exchange in exchanges or ["US"]:
            runkey = f"bulk/{exchange}/{datetime.now(tz=UTC):%Y-%m-%d}"
            if runkey in self.done:
                continue
            rows = self._get(f"eod-bulk-last-day/{exchange}", {}, WEIGHTS["bulk"])
            if not rows:
                self._fail(runkey, OSError("bulk: forbidden/no-data"))
                continue
            date = (rows[0].get("date") if isinstance(rows[0], dict) else None) or runkey.split(
                "/"
            )[-1]
            path = self.raw / "bulk" / exchange / f"{date}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(rows))
            self._finish(runkey, path, {"count": len(rows), "date": date})
            log(f"bulk {exchange} {date}: {len(rows)} rows")

    def tier_funds(self, limit: int | None) -> None:
        """US mutual-fund NAV via the eod endpoint (close = NAV, adjusted_close = adjusted NAV).

        The core ``t1`` tier excludes FUND-type symbols; this archives them under ``eod/US/`` so
        ``raw_bars`` reads a fund NAV series like any ticker."""
        rows = self._symbol_list("US")
        codes = sorted({r["Code"] for r in rows if r.get("Type") in FUND_TYPES})
        today = f"{datetime.now(tz=UTC):%Y-%m-%d}"
        counter = {"series": 0, "new_rows": 0}

        def work(code: str, counter: dict[str, int] = counter) -> None:
            path = self.raw / "eod" / "US" / f"{_safe(code)}.parquet"
            key = f"eod/US/{code}/{today}"
            if key in self.done:
                return
            try:
                n, mode = self._refresh_eod("US", code, path)
            except BudgetExhaustedError:
                raise
            except Exception as exc:  # per-symbol contract/IO failure: record, move on
                self._fail(key, exc)
                return
            self._finish(key, path if path.exists() else None, {"rows": n, "mode": mode})
            with self._lock:
                counter["series"] += 1
                counter["new_rows"] += n

        self._run_pool(_select(codes, limit, None), work)
        log(f"funds US: {counter['series']} touched, +{counter['new_rows']} rows")

    def tier_news(self, limit: int | None, only: set[str] | None) -> None:
        """US news articles (fulltext + per-article sentiment) — the multimodal text axis.

        Incremental per code from the last stored article date, deduped on ``link``, refreshed
        at most monthly. Archives ``news/US/<code>.json`` (listed US common stock)."""
        listed = [r["Code"] for r in self._symbol_list("US") if r.get("Type") == "Common Stock"]
        month = f"{datetime.now(tz=UTC):%Y-%m}"
        done_before = len(self.done)

        def work(code: str) -> None:
            key = f"news/US/{code}/{month}"
            if key in self.done:
                return
            path = self.raw / "news" / "US" / f"{_safe(code)}.json"
            stored: list[dict[str, Any]] = json.loads(path.read_text()) if path.exists() else []
            frm = max((str(a.get("date", ""))[:10] for a in stored), default="2015-01-01")
            fresh = self._get(
                "news", {"s": f"{code}.US", "from": frm, "limit": 1000}, WEIGHTS["news"]
            )
            merged = {a.get("link"): a for a in stored}
            merged.update({a.get("link"): a for a in (fresh or [])})
            if merged:
                path.parent.mkdir(parents=True, exist_ok=True)
                ordered = sorted(merged.values(), key=lambda a: str(a.get("date", "")))
                path.write_text(json.dumps(ordered))
            self._finish(key, path if merged else None, {"count": len(merged)})

        self._run_pool(_select(sorted(listed), limit, only), work)
        log(f"news US: +{len(self.done) - done_before} this run")


def _basis_matches(stored: pd.DataFrame, fresh: pd.DataFrame) -> bool:
    """True iff the vendor's overlap rows agree with what we stored — i.e. no
    retroactive adjustment-basis restatement since the last pull."""
    if stored.empty:
        return True
    if fresh.empty:  # vendor lost rows we have -> suspicious -> full refetch
        return False
    m = stored.merge(fresh, on="date", suffixes=("_a", "_b"))
    if len(m) < len(stored):  # a stored date vanished from the vendor's view
        return False
    for col in ("close", "adjusted_close"):
        a, b = f"{col}_a", f"{col}_b"
        if a in m.columns and b in m.columns:
            av = pd.to_numeric(m[a], errors="coerce")
            bv = pd.to_numeric(m[b], errors="coerce")
            if not ((av - bv).abs() <= av.abs() * 1e-3 + 1e-6).all():
                return False
    return True


def _select(codes: list[str], limit: int | None, only: set[str] | None) -> list[str]:
    if only is not None:
        codes = [c for c in codes if c in only]
    return codes[:limit]


def _safe(code: str) -> str:
    return code.replace("/", "_")


def inventory(root: Path, api_key: str) -> dict[str, Any]:
    """One JSON snapshot answering "what have we banked, what did it cost today".

    The machine ledger is ``_state/manifest.jsonl`` (one line per fetch); this
    aggregates it with the filesystem so progress reporting is a command, not an
    ad-hoc ssh/du session."""
    raw = root / "raw" / "eodhd"
    zones: dict[str, dict[str, float]] = {}
    if raw.exists():
        for zone in sorted(p for p in raw.iterdir() if p.is_dir()):
            files = [f for f in zone.rglob("*") if f.is_file()]
            zones[zone.name] = {
                "files": len(files),
                "mb": round(sum(f.stat().st_size for f in files) / 1e6, 1),
            }
    done_path = root / "_state" / "done.txt"
    keys: dict[str, int] = {}
    if done_path.exists():
        for line in done_path.read_text().split():
            prefix = line.split("/", 1)[0]
            keys[prefix] = keys.get(prefix, 0) + 1
    budget = Budget(api_key, cap=0)
    budget.calibrate()
    return {
        "as_of": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "zones": zones,
        "done_keys": keys,
        "credits_spent_today": budget.spent,
    }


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
    ap.add_argument("--only", default=None, help="comma-separated codes to restrict t1-t3 to")
    ap.add_argument(
        "--exchanges", default=None, help="'all' or comma list (TW,SA,...) for listsx/eodx tiers"
    )
    ap.add_argument("--loop", action="store_true", help="sleep past daily resets until done")
    ap.add_argument("--workers", type=int, default=12, help="concurrent fetch threads (t1-t3)")
    ap.add_argument("--rate", type=int, default=600, help="max requests/min (EODHD cap ~1000)")
    ap.add_argument(
        "--inventory", action="store_true", help="print a JSON inventory of the lake and exit"
    )
    args = ap.parse_args()
    only = {c.strip() for c in args.only.split(",")} if args.only else None

    if args.inventory:
        print(json.dumps(inventory(args.root, _load_key(args.env_file)), indent=1))
        return

    budget = Budget(_load_key(args.env_file), cap=args.budget)
    budget.calibrate()  # start from the server's view of today's spend
    arch = Archiver(
        args.root,
        budget.api_key,
        budget,
        workers=args.workers,
        rate=RateLimiter(args.rate),
    )
    tiers = [t.strip() for t in args.tiers.split(",") if t.strip()]
    exchanges: list[str] = []
    if args.exchanges and {"listsx", "eodx", "bulk"} & set(tiers):
        exchanges = arch._exchange_codes(args.exchanges)
        log(f"warehouse exchanges: {len(exchanges)} ({args.exchanges})")

    while True:
        try:
            for tier in tiers:
                log(f"=== tier {tier} (spent~{budget.spent}/{budget.cap}) ===")
                if tier == "lists":
                    arch.tier_lists()
                elif tier == "t0":
                    arch.tier_t0_intraday(args.sp500_csv, args.limit)
                elif tier == "t1":
                    arch.tier_t1_eod(args.limit, only)
                elif tier == "t2":
                    arch.tier_t2_events(args.limit, only)
                elif tier == "t3":
                    arch.tier_t3_sentiments(args.limit, only)
                elif tier == "listsx":
                    arch.tier_lists_global(exchanges)
                elif tier == "eodx":
                    arch.tier_eod_global(exchanges, args.limit)
                elif tier == "bulk":
                    arch.tier_bulk(exchanges)
                elif tier == "funds":
                    arch.tier_funds(args.limit)
                elif tier == "news":
                    arch.tier_news(args.limit, only)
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
