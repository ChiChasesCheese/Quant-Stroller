"""Round 3c — the same futures question with the end-date format IB's own error message endorses.

    uv run python research/ib_probe_round3c_futures.py

Round 3b's "End Date/Time ... is invalid" rejections were spurious in an instructive way: the byte
-for-byte identical end string ``20260628 23:59:59 US/Eastern`` was accepted for CL and rejected for
ES in the same run. A rejection that depends on the contract is not a date-format rejection, so the
message cannot be taken at face value — but it also cannot be ignored, because the requests it hit
returned nothing. This round removes the variable entirely by using the ``yyyymmdd-hh:mm:ss`` UTC
notation the message itself recommends.

One depth result already survives both rounds and is not in doubt, because its error is about the
**contract** rather than the date and reproduced identically each time: everything at or before
**ES 202403 answers "No security definition has been found"**. IB has purged those contract
definitions. What is still unmeasured is where exactly the boundary sits inside the last two years,
which is what decides whether spliced futures could ever reach the length a gate needs.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

OUT = Path("research/ib_probe_round3c_futures.json")
HOST, PORT = os.environ.get("IB_HOST", "127.0.0.1"), int(os.environ.get("IB_PORT", "4002"))
CLIENT_ID = int(os.environ.get("IB_CLIENT_ID", "81"))

#: Quarterly ES contracts across the plausible boundary, plus two known-purged controls.
DEPTH: list[str] = ["202609", "202606", "202603", "202512", "202509", "202506", "202503", "202412"]

#: The markets round 3b could not reach, with months that exist for each product.
BREADTH: list[tuple[str, str, str]] = [
    ("ES", "CME", "202606"),
    ("NQ", "CME", "202606"),
    ("ZN", "CBOT", "202606"),
    ("ZB", "CBOT", "202606"),
    ("ZC", "CBOT", "202607"),
    ("ZS", "CBOT", "202607"),
    ("ZW", "CBOT", "202607"),
    ("EUR", "CME", "202606"),
    ("GBP", "CME", "202606"),
    ("JPY", "CME", "202606"),
    ("AUD", "CME", "202606"),
]


def main() -> None:
    from ibapi.client import EClient
    from ibapi.contract import Contract
    from ibapi.wrapper import EWrapper

    class App(EWrapper, EClient):
        def __init__(self) -> None:
            EClient.__init__(self, self)
            self.bars: dict[int, list[Any]] = {}
            self.done: set[int] = set()
            self.errors: dict[int, list[str]] = {}
            self.ready = False

        def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson=""):  # noqa: N803
            if errorCode in (2104, 2106, 2158):
                self.ready = True
                return
            if errorCode in (2107, 2119, 2100, 2150, 10167, 10197):
                return
            self.errors.setdefault(int(reqId), []).append(f"[{errorCode}] {errorString[:90]}")
            if isinstance(reqId, int) and reqId > 0:
                self.done.add(reqId)

        def historicalData(self, reqId, bar):  # noqa: N802, N803
            self.bars.setdefault(reqId, []).append({"date": bar.date, "close": float(bar.close)})

        def historicalDataEnd(self, reqId, start, end):  # noqa: N802, N803
            self.done.add(reqId)

    app = App()
    app.connect(HOST, PORT, clientId=CLIENT_ID)
    threading.Thread(target=app.run, daemon=True).start()
    t0 = time.time()
    while not app.ready and time.time() - t0 < 90:
        time.sleep(0.5)

    def fut(sym: str, exch: str, ym: str) -> Any:
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = sym, "FUT", exch, "USD"
        c.lastTradeDateOrContractMonth, c.includeExpired = ym, True
        return c

    def ask(rid: int, c: Any, end: str, duration: str = "1 Y") -> list[Any]:
        app.reqHistoricalData(rid, c, end, duration, "1 day", "TRADES", 1, 1, False, [])
        t = time.time()
        while rid not in app.done and time.time() - t < 30:
            time.sleep(0.2)
        time.sleep(1.2)  # generous — a spurious-looking error is worth ruling pacing out for
        return app.bars.get(rid, [])

    def classify(bars: list[Any], err: list[str]) -> str:
        if bars:
            return "ok"
        if any("security definition" in e for e in err):
            return "definition purged"
        if any("no data" in e.lower() for e in err):
            return "bars purged"
        if any("End Date" in e for e in err):
            return "date rejected"
        return "empty"

    out: dict[str, Any] = {"generated": datetime.now(tz=UTC).isoformat()}
    rid = 3000

    print("depth — ES quarterlies, UTC dash end format:")
    depth = []
    for ym in DEPTH:
        rid += 1
        bars = ask(rid, fut("ES", "CME", ym), f"{ym}28-23:59:59")
        err = app.errors.get(rid, [])
        kind = classify(bars, err)
        depth.append(
            {
                "contract": f"ES {ym}",
                "n_bars": len(bars),
                "first": bars[0]["date"] if bars else None,
                "last": bars[-1]["date"] if bars else None,
                "kind": kind,
            }
        )
        print(f"  ES {ym}: {len(bars):4d} bars  {kind:18} {bars[0]['date'] if bars else ''}")
    out["depth_es"] = depth

    print("\nbreadth — the markets round 3b could not reach:")
    breadth = []
    for sym, exch, ym in BREADTH:
        rid += 1
        bars = ask(rid, fut(sym, exch, ym), f"{ym}28-23:59:59", "6 M")
        err = app.errors.get(rid, [])
        kind = classify(bars, err)
        breadth.append(
            {"symbol": sym, "month": ym, "n_bars": len(bars), "kind": kind, "error": err}
        )
        print(f"  {'ok ' if len(bars) > 20 else 'MISS'} {sym:4} {ym} {len(bars):4d}  {kind}")
    out["breadth"] = breadth

    ok = [d for d in depth if d["n_bars"] > 20]
    out["summary"] = {
        "oldest_with_data": ok[-1]["contract"] if ok else None,
        "oldest_first_bar": ok[-1]["first"] if ok else None,
        "markets_answering": sum(1 for b in breadth if b["n_bars"] > 20),
        "markets_asked": len(BREADTH),
    }
    OUT.write_text(json.dumps(out, indent=2, default=str))
    print(f"\nsummary: {out['summary']}")
    print(f"wrote {OUT}")
    app.disconnect()


if __name__ == "__main__":
    main()
