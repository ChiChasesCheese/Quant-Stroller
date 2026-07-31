"""How deep and how wide is IB's expired-futures history? — the only free unlock round 2 found.

    uv run python research/ib_probe_round3_futures.py

Round 2 settled three things and this probe follows the one that is actionable:

* options are blocked by a **market-data permission** ("No market data permissions for AMEX OPT"),
  not by an IB limitation — the contract resolved fine. That is a purchase decision, not a research
  finding, and it stays parked;
* ``CONTFUT`` is capped at ~1024 bars (back to 2022-06) no matter what duration you ask for, so IB's
  own continuous series is useless for a study that needs decades;
* **individual expired contracts DO return history** (ES 202606: 99 bars). So a real continuous
  series has to be *spliced by us* from expired contracts.

That matters because the campaign's trend measurement (net Sharpe 0.42 against a 0.342 bar) ran on
INDX **price indices** — instruments nobody can trade, with no roll return and no carry. Splicing
real futures would replace a stand-in with the tradable thing, and would additionally expose
**carry**, which price indices structurally cannot show.

Whether that is possible depends on two numbers this probe measures rather than assumes:

* **depth** — how far back do expired contracts go? IB is widely said to keep ~2 years. If that is
  true, a spliced series is too short for any gate here and the trend axis stays where it is;
* **breadth** — how many markets answer at all? A futures book is a cross-sectional claim; two
  markets is not a universe.

Both are asked as questions, not assumed from documentation.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

OUT = Path("research/ib_probe_round3_futures.json")
HOST, PORT = os.environ.get("IB_HOST", "127.0.0.1"), int(os.environ.get("IB_PORT", "4002"))
CLIENT_ID = int(os.environ.get("IB_CLIENT_ID", "79"))

#: One representative liquid contract per sector — a trend/carry book is a cross-sectional claim,
#: so the question is how much of a *universe* IB answers for, not whether ES works.
UNIVERSE: list[tuple[str, str, str]] = [
    ("ES", "CME", "USD"),  # US equity
    ("NQ", "CME", "USD"),
    ("RTY", "CME", "USD"),
    ("ZN", "CBOT", "USD"),  # rates
    ("ZB", "CBOT", "USD"),
    ("ZF", "CBOT", "USD"),
    ("CL", "NYMEX", "USD"),  # energy
    ("NG", "NYMEX", "USD"),
    ("GC", "COMEX", "USD"),  # metals
    ("SI", "COMEX", "USD"),
    ("HG", "COMEX", "USD"),
    ("ZC", "CBOT", "USD"),  # ags
    ("ZS", "CBOT", "USD"),
    ("ZW", "CBOT", "USD"),
    ("6E", "CME", "USD"),  # FX
    ("6J", "CME", "USD"),
    ("6B", "CME", "USD"),
    ("6A", "CME", "USD"),
]

#: Years to walk back on ES. Depth is the gate: a 2-year archive cannot carry a trend study.
DEPTH_YEARS = [2026, 2025, 2024, 2023, 2022, 2020, 2018, 2015, 2010, 2005]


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
            self.bars.setdefault(reqId, []).append(
                {"date": bar.date, "close": float(bar.close), "volume": float(bar.volume)}
            )

        def historicalDataEnd(self, reqId, start, end):  # noqa: N802, N803
            self.done.add(reqId)

    app = App()
    app.connect(HOST, PORT, clientId=CLIENT_ID)
    threading.Thread(target=app.run, daemon=True).start()
    t0 = time.time()
    while not app.ready and time.time() - t0 < 90:
        time.sleep(0.5)

    def fut(sym: str, exch: str, ccy: str, ym: str) -> Any:
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = sym, "FUT", exch, ccy
        c.lastTradeDateOrContractMonth, c.includeExpired = ym, True
        return c

    def ask(rid: int, contract: Any, duration: str = "1 Y", end: str = "") -> list[Any]:
        app.reqHistoricalData(rid, contract, end, duration, "1 day", "TRADES", 1, 1, False, [])
        t = time.time()
        while rid not in app.done and time.time() - t < 30:
            time.sleep(0.2)
        time.sleep(0.35)  # IB paces historical requests; going faster just earns error 162
        return app.bars.get(rid, [])

    out: dict[str, Any] = {"generated": datetime.now(tz=UTC).isoformat()}

    # --- depth: walk ES back until it stops answering -------------------------------------
    print("depth — ES quarterlies by year:")
    depth: list[dict[str, Any]] = []
    rid = 1000
    for yr in DEPTH_YEARS:
        rid += 1
        ym = f"{yr}03"
        bars = ask(rid, fut("ES", "CME", "USD", ym))
        row = {
            "contract": f"ES {ym}",
            "n_bars": len(bars),
            "first": bars[0]["date"] if bars else None,
            "last": bars[-1]["date"] if bars else None,
            "error": app.errors.get(rid, []),
        }
        depth.append(row)
        print(f"  ES {ym}: {len(bars):4d} bars  {row['first']} -> {row['last']}  {row['error']}")
    out["depth_es"] = depth

    # --- breadth: one recent expired quarter across the sector universe --------------------
    print("\nbreadth — 202606 across the universe:")
    breadth: list[dict[str, Any]] = []
    for sym, exch, ccy in UNIVERSE:
        rid += 1
        bars = ask(rid, fut(sym, exch, ccy, "202606"))
        row = {
            "symbol": sym,
            "exchange": exch,
            "n_bars": len(bars),
            "first": bars[0]["date"] if bars else None,
            "error": app.errors.get(rid, []),
        }
        breadth.append(row)
        flag = "ok " if len(bars) > 20 else "MISS"
        print(f"  {flag} {sym:4} {exch:6} {len(bars):4d} bars  {row['error']}")
    out["breadth_202606"] = breadth

    # --- equity total return: is ADJUSTED_LAST available? ---------------------------------
    spy = Contract()
    spy.symbol, spy.secType, spy.exchange, spy.currency = "SPY", "STK", "SMART", "USD"
    rid += 1
    app.reqHistoricalData(rid, spy, "", "20 Y", "1 day", "ADJUSTED_LAST", 1, 1, False, [])
    t = time.time()
    while rid not in app.done and time.time() - t < 60:
        time.sleep(0.2)
    adj = app.bars.get(rid, [])
    out["equity_adjusted_last"] = {
        "n_bars": len(adj),
        "first": adj[0]["date"] if adj else None,
        "error": app.errors.get(rid, []),
    }
    print(f"\nADJUSTED_LAST SPY 20Y: {len(adj)} bars, first={out['equity_adjusted_last']['first']}")

    n_ok = sum(1 for r in breadth if r["n_bars"] > 20)
    deepest = next((r for r in reversed(depth) if r["n_bars"] > 20), None)
    out["summary"] = {
        "markets_answering": n_ok,
        "markets_asked": len(UNIVERSE),
        "deepest_contract": deepest["contract"] if deepest else None,
        "deepest_first_bar": deepest["first"] if deepest else None,
    }
    OUT.write_text(json.dumps(out, indent=2, default=str))
    print(
        f"\n{n_ok}/{len(UNIVERSE)} markets answered; deepest = {out['summary']['deepest_contract']}"
    )
    print(f"wrote {OUT}")
    app.disconnect()


if __name__ == "__main__":
    main()
