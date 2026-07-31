"""Archive what IBKR actually provides, in the two tiers the probes proved it comes in.

    bash scripts/ib_gateway.sh up paper
    uv run python research/ib_archive.py            # both tiers
    uv run python research/ib_archive.py --tier a   # ETFs only (fast, ~5 min)

Four probe rounds established what is and is not there, and the answers split the archive cleanly:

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


@dataclass
class Pull:
    key: str
    n_bars: int
    first: str | None
    last: str | None
    error: list[str]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", choices=["a", "b", "both"], default="both")
    args = ap.parse_args()

    from ibapi.client import EClient
    from ibapi.contract import Contract
    from ibapi.wrapper import EWrapper

    class App(EWrapper, EClient):
        def __init__(self) -> None:
            EClient.__init__(self, self)
            self.bars: dict[int, list[dict[str, Any]]] = {}
            self.det: dict[int, list[Any]] = {}
            self.done: set[int] = set()
            self.errors: dict[int, list[str]] = {}
            self.ready = False

        def nextValidId(self, orderId):  # noqa: N802, N803# noqa: N802, N803
            # The canonical "API connection is live" signal. The 2104/2106/2158 farm notices are
            # only emitted on a state *change*, so a gateway that has been up a while can hand a
            # new client a perfectly working connection and never send them — which is exactly how
            # the first archive run died after connecting successfully.
            self.ready = True

        def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson=""):  # noqa: N803
            if errorCode in (2104, 2106, 2158):
                self.ready = True
                return
            if errorCode in (2107, 2119, 2100, 2150, 10167, 10197):
                return
            self.errors.setdefault(int(reqId), []).append(f"[{errorCode}] {errorString[:80]}")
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
                }
            )

        def historicalDataEnd(self, reqId, start, end):  # noqa: N802, N803
            self.done.add(reqId)

        def contractDetails(self, reqId, contractDetails):  # noqa: N802, N803
            self.det.setdefault(reqId, []).append(contractDetails.contract)

        def contractDetailsEnd(self, reqId):  # noqa: N802, N803
            self.done.add(reqId)

    app = App()
    app.connect(HOST, PORT, clientId=CLIENT_ID)
    threading.Thread(target=app.run, daemon=True).start()
    t0 = time.time()
    while not app.ready and time.time() - t0 < 90:
        time.sleep(0.5)
    if not app.ready:
        raise SystemExit("gateway never reported a farm connection — is it up?")

    root = archive_root()
    (root / "etf").mkdir(parents=True, exist_ok=True)
    (root / "futures").mkdir(parents=True, exist_ok=True)
    rid = 0
    pulls: list[Pull] = []

    def wait(r: int, timeout: float = 60.0) -> None:
        t = time.time()
        while r not in app.done and time.time() - t < timeout:
            time.sleep(0.2)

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

    manifest = {
        "generated": datetime.now(tz=UTC).isoformat(),
        "root": str(root),
        "pace_seconds": PACE_S,
        "pulls": [p.__dict__ for p in pulls],
        "n_ok": sum(1 for p in pulls if p.n_bars > 0),
        "n_total": len(pulls),
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
    print(f"\n{manifest['n_ok']}/{manifest['n_total']} pulls returned data; manifest at {root}")
    app.disconnect()


if __name__ == "__main__":
    main()
