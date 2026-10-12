"""Archive what IBKR actually provides, in the tiers the probes proved it comes in.

    bash scripts/ib_gateway.sh up paper
    uv run python research/ib_archive.py            # tiers A + B
    uv run python research/ib_archive.py --tier a   # ETFs only (fast, ~5 min)
    uv run python research/ib_archive.py --tier fx  # forex daily + hourly, 14 pairs, ~4.5 h, resumable
    uv run python research/ib_archive.py --tier fx --universe config/ib_forex_universe.csv \
        --whats MIDPOINT --bars both     # then --whats BID,ASK --bars 1d, then --bars 1h (~30 h total)

Four probe rounds established what is and is not there, and the answers split the archive cleanly:

**Tier FX — IDEALPRO cash pairs, 21 years daily + hourly, three quote fields.** Measured
2026-08-17: ``reqHeadTimeStamp`` says EURUSD MIDPOINT/BID/ASK all begin 2005-03-09; one ``30 Y``
daily request returns the whole series (5564 bars) and one ``1 hour`` request accepts ``2 Y``
(12402 bars), so a full hourly history is ~11 paged requests per pair per field. Pairs are the
14 the ``raw/histdata`` tick archive already carries, so the three vendors (HistData tick, EODHD,
IB) can be reconciled on the same names — that reconciliation is the reason this tier exists.
``--universe config/ib_forex_universe.csv`` widens it to the 114 pairs IB lists as tradable on
IDEALPRO (xch's 2026-08-18 list, with the EODHD code / inverse flag per pair). IB serves big
hourly pages to one account essentially serially (3 concurrent ``5 Y`` pages took 687 s each vs
66 s alone), so the universe run is one worker phased ``--whats MIDPOINT --bars both`` ->
``--whats BID,ASK --bars 1d`` -> ``--bars 1h``, each phase resumable and mirrorable on its own.
``BID`` and ``ASK`` are archived next to ``MIDPOINT`` because the spread is the FX cost input the
cost-profile discipline needs and neither of the other two vendors gives it. Files are
vendor-verbatim (IB's ``date`` field kept as delivered, epoch seconds for intraday) plus a UTC
``ts``; layout ``forex/<PAIR>/<1d|1h>/<MIDPOINT|BID|ASK>.parquet``, mirrored to the fornax raw
zone as ``raw/ib/forex/…`` and read back through :mod:`quant.data.raw_ib`.

**Tier A — ETF total return, 20 years.** ``ADJUSTED_LAST`` returns 5025 daily bars back to
2006-08 for SPY, and it is dividend-adjusted, and ETFs are instruments a $0.5M account can actually
hold. This is the tier that matters most, because the campaign's cross-asset trend measurement ran
on **INDX price indices** — untradable, dividend-free stand-ins whose returns are not the returns
anyone earns. At 22.6 years the gate sits at Sharpe 0.455 and that study measured 0.42, so the
proxy-vs-tradable difference is the same size as the distance to the bar. Re-running it on
instruments that can be held is not a refinement; it is the difference between a measurement and a
claim about an instrument that does not exist.

**Tier B — futures, 2.85 years, six sectors.** ``reqContractDetails(includeExpired=True)`` lists
every contract IB still knows, and the oldest is consistently 2024-08/09 across ES, CL, ZC and 6E:
IB keeps roughly two years of expired contract definitions, each carrying about a year of its own
history, so a spliced series reaches back to about 2023-09 and no further. That is 2.85 years, and
at 2.85 years the gate is **Sharpe 1.285** — higher than the 1.18 a 20%-at-15%-vol target implies.
This tier therefore **cannot confirm the target even if the target is real**; what it can do is
measure the basis between the untradable proxies and the real thing, and expose **carry**, which a
price index structurally cannot show.

Nothing here trades and nothing here is committed: bars go to the gitignored cache
(``QUANT_DATA_CACHE`` / ``.baseline_cache``) exactly as ``market_data/README.md`` requires.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

HOST, PORT = os.environ.get("IB_HOST", "127.0.0.1"), int(os.environ.get("IB_PORT", "4002"))
CLIENT_ID = int(os.environ.get("IB_CLIENT_ID", "90"))
#: IB allows 60 historical requests per 10 minutes. Anything faster earns error 162 and, worse,
#: silently truncated series — so the archiver is deliberately slow rather than subtly wrong.
PACE_S = float(os.environ.get("IB_PACE_S", "10.5"))


def archive_root() -> Path:
    """Bars are never committed (``market_data/README.md``) — this follows the baseline cache."""
    base = os.environ.get("QUANT_DATA_CACHE") or ".baseline_cache"
    return Path(base) / "ib"


#: Tier A: tradable cross-asset total return. The point is that every line is an instrument a
#: $0.5M account can hold, unlike the INDX price indices these replace.
ETFS: list[tuple[str, str]] = [
    ("SPY", "us_equity"),
    ("QQQ", "us_equity"),
    ("IWM", "us_equity_small"),
    ("EFA", "intl_equity"),
    ("EEM", "em_equity"),
    ("TLT", "rates_long"),
    ("IEF", "rates_mid"),
    ("SHY", "rates_short"),
    ("LQD", "credit_ig"),
    ("HYG", "credit_hy"),
    ("GLD", "metals"),
    ("SLV", "metals"),
    ("DBC", "commodity_broad"),
    ("USO", "energy"),
    ("VNQ", "reits"),
    ("UUP", "fx_usd"),
    ("FXE", "fx_eur"),
    ("FXY", "fx_jpy"),
]

#: Tier B: one liquid contract per sector, using IB's own symbols (``EUR`` not the ``6E`` floor
#: code) and each product's real listing cycle — both learned the hard way in round 3.
FUTURES: list[tuple[str, str, str]] = [
    ("ES", "CME", "equity"),
    ("NQ", "CME", "equity"),
    ("RTY", "CME", "equity"),
    ("ZN", "CBOT", "rates"),
    ("ZB", "CBOT", "rates"),
    ("ZF", "CBOT", "rates"),
    ("CL", "NYMEX", "energy"),
    ("NG", "NYMEX", "energy"),
    ("GC", "COMEX", "metals"),
    ("HG", "COMEX", "metals"),
    ("ZC", "CBOT", "ags"),
    ("ZS", "CBOT", "ags"),
    ("ZW", "CBOT", "ags"),
    ("EUR", "CME", "fx"),
    ("GBP", "CME", "fx"),
    ("JPY", "CME", "fx"),
    ("AUD", "CME", "fx"),
]


#: Tier FX: the same 14 pairs the HistData tick archive carries (``raw/histdata/<PAIR>/tick``),
#: so IB / EODHD / HistData reconcile on identical names. IB quotes them on IDEALPRO as CASH
#: contracts: ``symbol`` = base, ``currency`` = quote.
FX_PAIRS: list[str] = [
    "EURUSD",
    "GBPUSD",
    "AUDUSD",
    "NZDUSD",
    "USDJPY",
    "USDCHF",
    "USDCAD",
    "USDSEK",
    "USDNOK",
    "USDCZK",
    "USDHUF",
    "USDPLN",
    "USDMXN",
    "USDZAR",
]
#: Quote fields archived per pair. FX has no trades, so ``TRADES`` is meaningless; ``MIDPOINT``
#: is the research series, ``BID``/``ASK`` carry the spread the cost model needs.
FX_WHATS: tuple[str, ...] = ("MIDPOINT", "BID", "ASK")
#: Largest hourly window IB accepted in the 2026-08-18 probe: `5 Y` -> 31056 bars in one reply
#: (2026-08-17 had established `2 Y` -> 12402); ~5 pages cover the 2005 head.
FX_HOURLY_DURATION = "5 Y"
FX_HOURLY_STEP = timedelta(days=5 * 365)


def fx_contract_fields(pair: str) -> dict[str, str]:
    """IB contract fields for an IDEALPRO cash pair (pure; ``Contract`` is built by the caller)."""
    if len(pair) != 6 or not pair.isalpha():
        raise ValueError(f"pair must be 6 letters like EURUSD, got {pair!r}")
    return {
        "symbol": pair[:3].upper(),
        "currency": pair[3:].upper(),
        "secType": "CASH",
        "exchange": "IDEALPRO",
    }


def hourly_end_stamps(head: datetime, now: datetime, step: timedelta = FX_HOURLY_STEP) -> list[str]:
    """``endDateTime`` strings for paging hourly history from ``now`` back to ``head``.

    First page ends at ``now`` (IB's empty-string form), every later page ends where the previous
    window began, until the window start is at or before ``head``. Strings use IB's own
    ``yyyymmdd-HH:MM:SS`` UTC form — the ``US/Eastern`` variant is the one that lied to us in the
    futures round.
    """
    ends: list[str] = [""]
    end = now
    while end - step > head:
        end = end - step
        ends.append(end.strftime("%Y%m%d-%H:%M:%S"))
    return ends


def bars_frame(rows: list[dict[str, Any]], *, intraday: bool) -> pd.DataFrame:
    """Vendor-verbatim rows -> frame with a UTC ``ts`` column, deduplicated and sorted.

    Daily bars arrive with ``date='YYYYMMDD'`` (``formatDate=1``); intraday ones with epoch
    seconds (``formatDate=2``), which is why the two are parsed differently. IB's own ``date``
    is kept alongside — the archive is the vendor's answer, not our reading of it.
    """
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    if intraday:
        df["ts"] = pd.to_datetime(df["date"].astype(int), unit="s", utc=True)
    else:
        df["ts"] = pd.to_datetime(df["date"].astype(str), format="%Y%m%d", utc=True)
    return df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


@dataclass
class Pull:
    key: str
    n_bars: int
    first: str | None
    last: str | None
    error: list[str]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", choices=["a", "b", "both", "fx"], default="both")
    ap.add_argument(
        "--no-resume",
        action="store_true",
        help="tier fx: re-pull files that already exist (default skips them, so a killed run resumes)",
    )
    ap.add_argument(
        "--universe",
        default=None,
        help="tier fx: CSV with a `pair` column (e.g. config/ib_forex_universe.csv, the 114 pairs "
        "IB lists as tradable) instead of the 14 built-in FX_PAIRS",
    )
    ap.add_argument(
        "--pairs",
        default=None,
        help="tier fx: comma-separated pairs (EURUSD,USDJPY) — overrides --universe and FX_PAIRS",
    )
    ap.add_argument(
        "--whats",
        default=",".join(FX_WHATS),
        help="tier fx: comma-separated quote fields to archive (default MIDPOINT,BID,ASK)",
    )
    ap.add_argument(
        "--bars",
        choices=["1d", "1h", "both"],
        default="both",
        help="tier fx: which bar sizes to pull (phase a big universe: MIDPOINT both -> BID/ASK 1d -> 1h)",
    )
    ap.add_argument(
        "--exclude",
        default="",
        help="tier fx: comma-separated pairs to skip (e.g. EURSAR — IB never answers its history "
        "request and every later request on the account hangs behind it; EURQAR — 406 not allowed)",
    )
    ap.add_argument(
        "--tag",
        default=None,
        help="tier fx: manifest suffix (forex/manifest_<tag>.json) so parallel workers on disjoint "
        "pair subsets do not overwrite each other's manifest",
    )
    args = ap.parse_args()
    fx_pairs = list(FX_PAIRS)
    if args.universe:
        fx_pairs = [str(p).upper() for p in pd.read_csv(args.universe)["pair"].dropna()]
    if args.pairs:
        fx_pairs = [p.strip().upper() for p in args.pairs.split(",") if p.strip()]
    fx_whats = tuple(w.strip().upper() for w in args.whats.split(",") if w.strip())
    excluded = {p.strip().upper() for p in args.exclude.split(",") if p.strip()}
    fx_pairs = [p for p in fx_pairs if p not in excluded]

    from ibapi.client import EClient
    from ibapi.contract import Contract
    from ibapi.wrapper import EWrapper

    class App(EWrapper, EClient):
        def __init__(self) -> None:
            EClient.__init__(self, self)
            self.bars: dict[int, list[dict[str, Any]]] = {}
            self.det: dict[int, list[Any]] = {}
            self.head: dict[int, str] = {}
            self.done: set[int] = set()
            self.errors: dict[int, list[str]] = {}
            self.ready = False

        def nextValidId(self, orderId):  # noqa: N802, N803# noqa: N802, N803
            # The canonical "API connection is live" signal. The 2104/2106/2158 farm notices are
            # only emitted on a state *change*, so a gateway that has been up a while can hand a
            # new client a perfectly working connection and never send them — which is exactly how
            # the first archive run died after connecting successfully.
            self.ready = True

        def error(self, reqId, *args):  # noqa: N803
            # nautilus-ibapi 10.30 calls (reqId, errorCode, errorString, advancedOrderRejectJson);
            # newer upstream ibapi inserts errorTime before errorCode. Accept both by shape so
            # the informational farm codes below are recognised (a shifted signature turned them
            # into fake per-request errors on 2026-08-18 — data was fine, error text was not).
            rest = list(args)
            if len(rest) >= 2 and isinstance(rest[1], int):  # (errorTime, errorCode, ...) form
                rest = rest[1:]
            error_code = int(rest[0]) if rest and str(rest[0]).lstrip("-").isdigit() else -1
            error_string = str(rest[1]) if len(rest) > 1 else ""
            if error_code in (2104, 2106, 2158):
                self.ready = True
                return
            if error_code in (
                2107,
                2119,
                2100,
                2150,
                10167,
                10197,
                366,
            ):  # 366 = echo of our cancel
                return
            self.errors.setdefault(int(reqId), []).append(f"[{error_code}] {error_string[:80]}")
            if isinstance(reqId, int) and reqId > 0:
                self.done.add(reqId)

        def historicalData(self, reqId, bar):  # noqa: N802, N803
            self.bars.setdefault(reqId, []).append(
                {
                    "date": bar.date,
                    "open": float(bar.open),
                    "high": float(bar.high),
                    "low": float(bar.low),
                    "close": float(bar.close),
                    "volume": float(bar.volume),
                    "wap": float(bar.wap),
                    "barCount": int(bar.barCount),
                }
            )

        def historicalDataEnd(self, reqId, start, end):  # noqa: N802, N803
            self.done.add(reqId)

        def contractDetails(self, reqId, contractDetails):  # noqa: N802, N803
            self.det.setdefault(reqId, []).append(contractDetails.contract)

        def contractDetailsEnd(self, reqId):  # noqa: N802, N803
            self.done.add(reqId)

        def headTimestamp(self, reqId, headTimestamp):  # noqa: N802, N803
            self.head[reqId] = headTimestamp
            self.done.add(reqId)

    app = App()

    def connect(timeout: float = 90.0) -> None:
        app.ready = False
        app.connect(HOST, PORT, clientId=CLIENT_ID)
        threading.Thread(target=app.run, daemon=True).start()
        t = time.time()
        while not app.ready and time.time() - t < timeout:
            time.sleep(0.5)
        if not app.ready:
            raise SystemExit("gateway never reported a farm connection — is it up?")

    def ensure_connected() -> None:
        """Reconnect after the gateway's nightly re-login drops the client.

        Measured 2026-08-19 04:25 UTC: IB restarted the session, the gateway logged back in on
        its own, and every request of the old client timed out as a silent ``0 bars`` for the
        rest of the run. ``EClient.run`` ends when the socket closes, so ``isConnected()`` is the
        honest probe; retry with backoff because the gateway takes a minute or two to come back.
        """
        if app.isConnected():
            return
        for attempt in range(1, 31):
            print(f"  [reconnect] client lost — attempt {attempt}")
            with contextlib.suppress(Exception):
                app.disconnect()
            time.sleep(min(60.0 * attempt, 300.0))
            try:
                connect(90.0)
                return
            except SystemExit:
                continue
        raise SystemExit("could not reconnect to the gateway after 30 attempts")

    connect()

    root = archive_root()
    (root / "etf").mkdir(parents=True, exist_ok=True)
    (root / "futures").mkdir(parents=True, exist_ok=True)
    rid = 0
    pulls: list[Pull] = []

    def wait(r: int, timeout: float = 60.0) -> None:
        t = time.time()
        while r not in app.done and time.time() - t < timeout:
            time.sleep(0.2)
        if r not in app.done:
            # A timed-out request is still queued on IB's side. Left alone, every later request
            # waits behind it, times out too, and the queue never drains (measured 2026-08-19
            # after the gateway's nightly re-login: head/history requests answered nothing for
            # an hour). Cancel it so the backlog cannot build.
            with contextlib.suppress(Exception):
                app.cancelHistoricalData(r)
            app.done.add(r)

    def save(path: Path, rows: list[dict[str, Any]]) -> None:
        df = pd.DataFrame(rows)
        df["ts"] = pd.to_datetime(df["date"], format="%Y%m%d", utc=True)
        df = df.drop(columns=["date"]).set_index("ts").sort_index()
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path)

    # --- tier A ---------------------------------------------------------------------------
    if args.tier in ("a", "both"):
        print(f"tier A — {len(ETFS)} ETFs, 20Y ADJUSTED_LAST -> {root / 'etf'}")
        for sym, sector in ETFS:
            rid += 1
            c = Contract()
            c.symbol, c.secType, c.exchange, c.currency = sym, "STK", "SMART", "USD"
            app.reqHistoricalData(rid, c, "", "20 Y", "1 day", "ADJUSTED_LAST", 1, 1, False, [])
            wait(rid)
            rows = app.bars.get(rid, [])
            if rows:
                save(root / "etf" / f"{sym}.csv", rows)
            p = Pull(
                f"etf/{sym}",
                len(rows),
                rows[0]["date"] if rows else None,
                rows[-1]["date"] if rows else None,
                app.errors.get(rid, []),
            )
            pulls.append(p)
            print(f"  {sym:5} {sector:16} {p.n_bars:5d} bars  {p.first} -> {p.last}  {p.error}")
            time.sleep(PACE_S)

    # --- tier B ---------------------------------------------------------------------------
    if args.tier in ("b", "both"):
        print(
            f"\ntier B — {len(FUTURES)} futures, every contract IB still keeps -> {root / 'futures'}"
        )
        today = datetime.now(tz=UTC).date()
        horizon = today + timedelta(days=120)  # front months plus a little, not the 2031 tail
        for sym, exch, sector in FUTURES:
            rid += 1
            c = Contract()
            c.symbol, c.secType, c.exchange, c.currency = sym, "FUT", exch, "USD"
            c.includeExpired = True
            app.reqContractDetails(rid, c)
            wait(rid, 45)
            months = sorted(
                {x.lastTradeDateOrContractMonth for x in app.det.get(rid, []) if x.multiplier}
            )
            wanted = [m for m in months if datetime.strptime(m, "%Y%m%d").date() <= horizon]
            print(f"  {sym:4} {sector:8} {len(months)} listed, pulling {len(wanted)}")
            time.sleep(1.0)
            for m in wanted:
                rid += 1
                fc = Contract()
                fc.symbol, fc.secType, fc.exchange, fc.currency = sym, "FUT", exch, "USD"
                fc.lastTradeDateOrContractMonth, fc.includeExpired = m, True
                end = (datetime.strptime(m, "%Y%m%d") + timedelta(days=1)).strftime(
                    "%Y%m%d-23:59:59"
                )
                app.reqHistoricalData(rid, fc, end, "1 Y", "1 day", "TRADES", 1, 1, False, [])
                wait(rid)
                rows = app.bars.get(rid, [])
                if rows:
                    save(root / "futures" / sym / f"{m}.csv", rows)
                pulls.append(
                    Pull(
                        f"futures/{sym}/{m}",
                        len(rows),
                        rows[0]["date"] if rows else None,
                        rows[-1]["date"] if rows else None,
                        app.errors.get(rid, []),
                    )
                )
                print(f"    {sym} {m}: {len(rows):4d} bars {app.errors.get(rid, []) or ''}")
                time.sleep(PACE_S)

    # --- tier FX --------------------------------------------------------------------------
    manifest_path = root / "manifest.json"
    if args.tier == "fx":
        fx_root = root / "forex"
        manifest_path = fx_root / (f"manifest_{args.tag}.json" if args.tag else "manifest.json")
        now = datetime.now(tz=UTC)
        print(f"tier FX — {len(fx_pairs)} IDEALPRO pairs x {fx_whats}, daily + hourly -> {fx_root}")

        suspect = [0]

        def pull_fx(
            pair: str, bar: str, what: str, end: str, duration: str, _retry: bool = True
        ) -> list[dict[str, Any]]:
            nonlocal rid
            ensure_connected()
            rid += 1
            c = Contract()
            for k, v in fx_contract_fields(pair).items():
                setattr(c, k, v)
            fmt = 1 if bar == "1 day" else 2
            app.reqHistoricalData(rid, c, end, duration, bar, what, 0, fmt, False, [])
            wait(rid, 900 if bar != "1 day" else 180)
            time.sleep(PACE_S)
            rows = app.bars.get(rid, [])
            if not rows and not app.errors.get(rid) and not app.isConnected() and _retry:
                # Empty + no error + dead socket = the gateway dropped us mid-request (nightly
                # re-login). Not "no data": reconnect and ask once more.
                return pull_fx(pair, bar, what, end, duration, _retry=False)
            if not rows and not app.errors.get(rid):
                # Empty + no error + live socket: either a pair IB silently ignores (EURSAR) or
                # the account's history queue is jammed behind one. Two in a row = jammed — only
                # a disconnect plus ~15 minutes of silence clears it (measured 2026-08-19; the
                # same requests answered in seconds once drained).
                suspect[0] += 1
                if suspect[0] >= 2:
                    print(
                        "  [drain] two unanswered requests in a row — disconnect, 15 min silence, reconnect"
                    )
                    with contextlib.suppress(Exception):
                        app.disconnect()
                    time.sleep(900)
                    connect(120.0)
                    suspect[0] = 0
            else:
                suspect[0] = 0
            return rows

        heads: dict[str, datetime] = {}

        def head_of(pair: str) -> datetime:
            """Head timestamp bounds the hourly paging; asked once per pair (MIDPOINT)."""
            nonlocal rid
            if pair in heads:
                return heads[pair]
            ensure_connected()
            rid += 1
            c = Contract()
            for k, v in fx_contract_fields(pair).items():
                setattr(c, k, v)
            app.reqHeadTimeStamp(rid, c, "MIDPOINT", 0, 2)
            wait(rid, 60)
            head_raw = app.head.get(rid)
            # Head requests ARE historical requests for pacing. Bursting ~50 of them at 2 s on a
            # resume is what jammed the account on 2026-08-19: TWS 10.x queues pacing overflow
            # instead of raising 162, so the next real request silently waited >10 min.
            time.sleep(PACE_S)
            heads[pair] = (
                datetime.fromtimestamp(int(head_raw), tz=UTC)
                if head_raw and head_raw.isdigit()
                else now - timedelta(days=25 * 365)
            )
            print(f"  {pair}: head {heads[pair].date()} ({head_raw!r})")
            return heads[pair]

        # Field-major order: every pair's MIDPOINT (the reconciliation series) lands before any
        # BID/ASK, so a partial run is already useful and can be mirrored early.
        for what in fx_whats:
            for pair in fx_pairs:
                daily_path = fx_root / pair / "1d" / f"{what}.parquet"
                if args.bars == "1h":
                    pass
                elif daily_path.exists() and not args.no_resume:
                    print(f"    {pair} 1d {what}: exists, skip")
                else:
                    rows = pull_fx(pair, "1 day", what, "", "30 Y")
                    df = bars_frame(rows, intraday=False)
                    if not df.empty:
                        daily_path.parent.mkdir(parents=True, exist_ok=True)
                        df.to_parquet(daily_path, index=False)
                    pulls.append(
                        Pull(
                            f"forex/{pair}/1d/{what}",
                            len(df),
                            str(df["ts"].iloc[0]) if len(df) else None,
                            str(df["ts"].iloc[-1]) if len(df) else None,
                            app.errors.get(rid, []),
                        )
                    )
                    print(
                        f"    {pair} 1d {what}: {len(df):5d} bars {pulls[-1].first} -> "
                        f"{pulls[-1].last} {pulls[-1].error or ''}"
                    )
                hourly_path = fx_root / pair / "1h" / f"{what}.parquet"
                if args.bars == "1d":
                    continue
                if hourly_path.exists() and not args.no_resume:
                    print(f"    {pair} 1h {what}: exists, skip")
                    continue
                pages: list[dict[str, Any]] = []
                errs: list[str] = []
                head = head_of(pair)  # lazily: a fully archived pair costs zero requests
                for end in hourly_end_stamps(head, now):
                    rows = pull_fx(pair, "1 hour", what, end, FX_HOURLY_DURATION)
                    errs += app.errors.get(rid, [])
                    if not rows:
                        break
                    pages += rows
                df = bars_frame(pages, intraday=True)
                if not df.empty:
                    hourly_path.parent.mkdir(parents=True, exist_ok=True)
                    df.to_parquet(hourly_path, index=False)
                pulls.append(
                    Pull(
                        f"forex/{pair}/1h/{what}",
                        len(df),
                        str(df["ts"].iloc[0]) if len(df) else None,
                        str(df["ts"].iloc[-1]) if len(df) else None,
                        errs,
                    )
                )
                print(
                    f"    {pair} 1h {what}: {len(df):6d} bars {pulls[-1].first} -> "
                    f"{pulls[-1].last} {errs or ''}"
                )

    manifest = {
        "generated": datetime.now(tz=UTC).isoformat(),
        "root": str(root),
        "pace_seconds": PACE_S,
        "pulls": [p.__dict__ for p in pulls],
        "n_ok": sum(1 for p in pulls if p.n_bars > 0),
        "n_total": len(pulls),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))
    print(
        f"\n{manifest['n_ok']}/{manifest['n_total']} pulls returned data; manifest at {manifest_path}"
    )
    app.disconnect()


if __name__ == "__main__":
    main()
