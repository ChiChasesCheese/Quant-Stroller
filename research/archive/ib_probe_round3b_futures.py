"""Round 3b — re-ask the futures depth question with a window that actually covers the contract.

    uv run python research/ib_probe_round3b_futures.py

Round 3's depth column was mine, not IB's. It asked ``duration="1 Y"`` with an empty ``end``, which
means *one year back from today* — a window that does not overlap a contract which expired in March
2025 at all. "0 bars" there measured my request, not IB's retention. The tell was in the row that
did work: ES 202603 returned ``20250731 -> 20260326`` — the start is exactly one year before today,
so the window, not the archive, was binding.

This version anchors ``end`` to each contract's own expiry, which is the only way the question
"how far back does the archive go" can be asked at all. Two error strings distinguish the answers:

* ``No security definition has been found`` — IB has purged the **contract definition**; nothing can
  bring it back and that year is genuinely gone;
* ``HMDS query returned no data`` — the contract still exists but its **bars** are gone.

Breadth is also re-asked: round 3's misses were contract-month and symbol errors of mine, not IB
limits. Grains do not have a June contract at all (corn/soy/wheat trade H/K/N/U/Z), IB names the FX
futures ``EUR``/``GBP``/``JPY``/``AUD`` rather than the ``6E``-style floor codes, and silver needs a
multiplier because COMEX lists both the 5000oz and the mini.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

OUT = Path("research/ib_probe_round3b_futures.json")
HOST, PORT = os.environ.get("IB_HOST", "127.0.0.1"), int(os.environ.get("IB_PORT", "4002"))
CLIENT_ID = int(os.environ.get("IB_CLIENT_ID", "80"))

#: (symbol, exchange, contract month) — months chosen per product's real listing cycle.
BREADTH: list[tuple[str, str, str, str]] = [
    ("ES", "CME", "202606", ""),
    ("NQ", "CME", "202606", ""),
    ("ZN", "CBOT", "202606", ""),
    ("ZB", "CBOT", "202606", ""),
    ("CL", "NYMEX", "202606", ""),
    ("NG", "NYMEX", "202606", ""),
    ("GC", "COMEX", "202606", ""),
    ("SI", "COMEX", "202607", "5000"),  # COMEX lists 5000oz and mini -> multiplier disambiguates
    ("HG", "COMEX", "202607", ""),
    ("ZC", "CBOT", "202607", ""),  # grains: H K N U Z — there is no June corn
    ("ZS", "CBOT", "202607", ""),
    ("ZW", "CBOT", "202607", ""),
    ("EUR", "CME", "202606", ""),  # IB names FX futures by currency, not the 6E floor code
    ("GBP", "CME", "202606", ""),
    ("JPY", "CME", "202606", ""),
    ("AUD", "CME", "202606", ""),
]

#: March contracts walked back. ``end`` is anchored to each contract's own expiry month.
DEPTH_YEARS = [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2018, 2015, 2010]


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
            self.errors.setdefault(int(reqId), []).append(f"[{errorCode}] {errorString}")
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

    def ask(rid: int, c: Any, duration: str, end: str) -> list[Any]:
        app.reqHistoricalData(rid, c, end, duration, "1 day", "TRADES", 1, 1, False, [])
        t = time.time()
        while rid not in app.done and time.time() - t < 30:
            time.sleep(0.2)
        time.sleep(0.35)
        return app.bars.get(rid, [])

    def fut(sym: str, exch: str, ym: str, mult: str = "") -> Any:
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = sym, "FUT", exch, "USD"
        c.lastTradeDateOrContractMonth, c.includeExpired = ym, True
        if mult:
            c.multiplier = mult
        return c

    out: dict[str, Any] = {"generated": datetime.now(tz=UTC).isoformat()}
    rid = 2000

    print("depth — ES March contracts, window anchored to each contract's own expiry:")
    depth = []
    for yr in DEPTH_YEARS:
        rid += 1
        ym = f"{yr}03"
        # a March contract expires mid-March; end just after it, and look back a year from there
        bars = ask(rid, fut("ES", "CME", ym), "1 Y", f"{yr}0331 23:59:59 US/Eastern")
        err = app.errors.get(rid, [])
        kind = (
            "ok"
            if bars
            else (
                "definition purged" if any("security definition" in e for e in err) else "no bars"
            )
        )
        depth.append(
            {
                "contract": f"ES {ym}",
                "n_bars": len(bars),
                "first": bars[0]["date"] if bars else None,
                "last": bars[-1]["date"] if bars else None,
                "kind": kind,
                "error": err,
            }
        )
        print(f"  ES {ym}: {len(bars):4d} bars  {kind:18} {bars[0]['date'] if bars else ''}")
    out["depth_es"] = depth

    print("\nbreadth — real contract months, IB's own symbols:")
    breadth = []
    for sym, exch, ym, mult in BREADTH:
        rid += 1
        bars = ask(rid, fut(sym, exch, ym, mult), "6 M", f"{ym}28 23:59:59 US/Eastern")
        err = app.errors.get(rid, [])
        breadth.append({"symbol": sym, "month": ym, "n_bars": len(bars), "error": err})
        print(f"  {'ok ' if len(bars) > 20 else 'MISS'} {sym:4} {ym} {len(bars):4d} bars  {err}")
    out["breadth"] = breadth

    ok_years = [d for d in depth if d["n_bars"] > 20]
    n_ok = sum(1 for b in breadth if b["n_bars"] > 20)
    out["summary"] = {
        "oldest_contract_with_data": ok_years[-1]["contract"] if ok_years else None,
        "oldest_first_bar": ok_years[-1]["first"] if ok_years else None,
        "markets_answering": n_ok,
        "markets_asked": len(BREADTH),
    }
    OUT.write_text(json.dumps(out, indent=2, default=str))
    print(f"\noldest ES contract with data: {out['summary']['oldest_contract_with_data']}")
    print(f"{n_ok}/{len(BREADTH)} markets answered")
    print(f"wrote {OUT}")
    app.disconnect()


if __name__ == "__main__":
    main()
