"""Round 2: separate "we lack the subscription" from "IB has no history" from "I asked wrong".

    uv run python research/ib_probe_round2.py

Round 1 produced three failures and they are not the same kind of thing. Reporting them together
as "IB can't do options" would have been wrong, and the difference decides whether the volatility
axis — the only premium documented in the Sharpe range a 20% target needs — costs a subscription
or is simply unavailable:

* ``option_hist_live_contract`` failed with **"No data of type EODChart is available for the
  exchange 'BEST' and the security type 'Option'"**. The contract RESOLVED (an unresolvable one
  answers "No security definition"), so this is about **data entitlement or availability**, not
  about the contract;
* ``option_hist_expired_contract`` failed with **"No security definition has been found"** — that
  is a contract error, and it is mine: the probe built ``<YYYYMM>15`` as an expiry, which is not a
  real SPY expiry date;
* ``future_hist_expired`` used a guessed month rather than a real ES quarterly (H/M/U/Z).

So this round re-asks each one properly, and adds the question that actually separates the cases:
**can we get a live (delayed) option quote at all?** If delayed quotes work but history does not,
the block is historical-data entitlement. If neither works, there is no options entitlement on this
account and the volatility axis has a price tag before it has a backtest.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

OUT_JSON = Path("research/ib_probe_round2_results.json")
HOST, PORT = os.environ.get("IB_HOST", "127.0.0.1"), int(os.environ.get("IB_PORT", "4002"))
CLIENT_ID = int(os.environ.get("IB_CLIENT_ID", "78"))
TIMEOUT_S = float(os.environ.get("IB_PROBE_TIMEOUT", "40"))


def main() -> None:
    from ibapi.client import EClient
    from ibapi.contract import Contract
    from ibapi.wrapper import EWrapper

    class App(EWrapper, EClient):
        def __init__(self) -> None:
            EClient.__init__(self, self)
            self.bars: dict[int, list[Any]] = {}
            self.ticks: dict[int, dict[str, float]] = {}
            self.done: set[int] = set()
            self.errors: dict[int, list[str]] = {}
            self.chain: list[dict[str, Any]] = []
            self.details: list[Any] = []
            self.ready = False

        def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson=""):  # noqa: N803
            if errorCode in (2104, 2106, 2158):
                self.ready = True
                return
            if errorCode in (2107, 2119, 2100, 2150, 10167, 10197):
                return  # informational / delayed-data notices
            self.errors.setdefault(int(reqId), []).append(f"[{errorCode}] {errorString}")
            if isinstance(reqId, int) and reqId > 0:
                self.done.add(reqId)

        def historicalData(self, reqId, bar):  # noqa: N802, N803
            self.bars.setdefault(reqId, []).append({"date": bar.date, "close": bar.close})

        def historicalDataEnd(self, reqId, start, end):  # noqa: N802, N803
            self.done.add(reqId)

        def tickPrice(self, reqId, tickType, price, attrib):  # noqa: N802, N803
            if price and price > 0:
                self.ticks.setdefault(reqId, {})[str(tickType)] = float(price)

        def tickSnapshotEnd(self, reqId):  # noqa: N802, N803
            self.done.add(reqId)

        def securityDefinitionOptionParameter(  # noqa: N802
            self,
            reqId,  # noqa: N803
            exchange,
            underlyingConId,  # noqa: N803
            tradingClass,  # noqa: N803
            multiplier,
            expirations,
            strikes,
        ):
            self.chain.append(
                {
                    "exchange": exchange,
                    "expirations": sorted(expirations),
                    "strikes": sorted(strikes),
                }
            )

        def securityDefinitionOptionParameterEnd(self, reqId):  # noqa: N802, N803
            self.done.add(reqId)

        def contractDetails(self, reqId, contractDetails):  # noqa: N802, N803
            self.details.append(contractDetails)

        def contractDetailsEnd(self, reqId):  # noqa: N802, N803
            self.done.add(reqId)

    app = App()
    app.connect(HOST, PORT, clientId=CLIENT_ID)
    threading.Thread(target=app.run, daemon=True).start()
    t0 = time.time()
    while not app.ready and time.time() - t0 < 90:
        time.sleep(0.5)

    def wait(rid: int, timeout: float = TIMEOUT_S) -> bool:
        t = time.time()
        while rid not in app.done and time.time() - t < timeout:
            time.sleep(0.2)
        return rid in app.done

    out: dict[str, Any] = {"generated": datetime.now(tz=UTC).isoformat(), "probes": {}}

    def record(name: str, ok: bool, detail: str, extra: Any = None) -> None:
        out["probes"][name] = {"ok": ok, "detail": detail, "extra": extra}
        print(f"{name:34} {ok!s:>5}  {detail}")

    # --- underlying + the REAL chain -------------------------------------------------------
    spy = Contract()
    spy.symbol, spy.secType, spy.exchange, spy.currency = "SPY", "STK", "SMART", "USD"
    app.reqHistoricalData(1, spy, "", "1 M", "1 day", "TRADES", 1, 1, False, [])
    wait(1)
    spot = app.bars.get(1, [{}])[-1].get("close", 0.0)
    app.reqContractDetails(900, spy)
    wait(900)
    con_id = app.details[0].contract.conId if app.details else 0
    app.reqSecDefOptParams(2, "SPY", "", "STK", con_id)
    wait(2)
    blk = next((b for b in app.chain if b["exchange"] in ("SMART", "AMEX", "NASDAQOM")), None)
    if blk is None or not spot:
        record("chain_resolution", False, "no chain / no spot — cannot continue")
        OUT_JSON.write_text(json.dumps(out, indent=2, default=str))
        app.disconnect()
        return
    # nearest expiry at least a week out, and the listed strike closest to spot
    expiry = blk["expirations"][min(5, len(blk["expirations"]) - 1)]
    strike = min(blk["strikes"], key=lambda s: abs(float(s) - float(spot)))
    record(
        "chain_resolution", True, f"SPY spot {spot:.2f}; using expiry {expiry} strike {strike:g}"
    )

    def option(exp: str, k: float, right: str = "P", exch: str = "SMART") -> Any:
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = "SPY", "OPT", exch, "USD"
        c.lastTradeDateOrContractMonth, c.strike, c.right, c.multiplier = (
            exp,
            float(k),
            right,
            "100",
        )
        return c

    # 1) does the option CONTRACT resolve? (separates "bad contract" from "no data")
    app.reqContractDetails(3, option(expiry, strike))
    ok3 = wait(3)
    n_details = len(app.details)
    record(
        "option_contract_resolves",
        ok3 and n_details > 1,
        f"contractDetails rows now {n_details}; errors={app.errors.get(3, [])}",
    )

    # 2) DELAYED quote on that option — the entitlement question
    app.reqMarketDataType(3)  # 3 = delayed
    app.reqMktData(4, option(expiry, strike), "", True, False, [])
    wait(4, 25)
    ticks = app.ticks.get(4, {})
    record(
        "option_delayed_quote",
        bool(ticks),
        f"ticks={ticks or 'none'}; errors={app.errors.get(4, [])}",
    )

    # 3) historical bars on that SAME resolved contract, both exchanges
    for i, exch in enumerate(("SMART", "AMEX")):
        rid = 10 + i
        app.reqHistoricalData(
            rid, option(expiry, strike, exch=exch), "", "1 M", "1 day", "TRADES", 1, 1, False, []
        )
        wait(rid)
        record(
            f"option_hist_{exch.lower()}",
            len(app.bars.get(rid, [])) > 0,
            f"{len(app.bars.get(rid, []))} bars; errors={app.errors.get(rid, [])}",
        )

    # 4) MIDPOINT instead of TRADES — options often have no trade prints but do have quotes
    app.reqHistoricalData(
        20, option(expiry, strike), "", "1 M", "1 day", "MIDPOINT", 1, 1, False, []
    )
    wait(20)
    record(
        "option_hist_midpoint",
        len(app.bars.get(20, [])) > 0,
        f"{len(app.bars.get(20, []))} bars; errors={app.errors.get(20, [])}",
    )

    # 5) a REAL expired ES quarterly (H/M/U/Z), not a guessed month
    now = datetime.now(tz=UTC)
    q = [3, 6, 9, 12]
    prev_q = max([m for m in q if m < now.month] or [12])
    yr = now.year if prev_q < now.month else now.year - 1
    es = Contract()
    es.symbol, es.secType, es.exchange, es.currency = "ES", "FUT", "CME", "USD"
    es.lastTradeDateOrContractMonth, es.includeExpired = f"{yr}{prev_q:02d}", True
    app.reqHistoricalData(30, es, "", "6 M", "1 day", "TRADES", 1, 1, False, [])
    wait(30)
    record(
        "future_expired_real_quarter",
        len(app.bars.get(30, [])) > 0,
        f"ES {yr}{prev_q:02d}: {len(app.bars.get(30, []))} bars; errors={app.errors.get(30, [])}",
    )

    # 6) how DEEP does equity history actually go? (round 1 asked for exactly 5Y and got 5Y)
    app.reqHistoricalData(40, spy, "", "20 Y", "1 day", "TRADES", 1, 1, False, [])
    wait(40, 60)
    b = app.bars.get(40, [])
    record(
        "equity_hist_depth_20y",
        len(b) > 2000,
        f"{len(b)} bars"
        + (f", {b[0]['date']} -> {b[-1]['date']}" if b else "")
        + f"; errors={app.errors.get(40, [])}",
    )

    # 7) continuous futures depth — round 1 got only 4y asking for 10y
    esc = Contract()
    esc.symbol, esc.secType, esc.exchange, esc.currency = "ES", "CONTFUT", "CME", "USD"
    app.reqHistoricalData(50, esc, "", "30 Y", "1 day", "TRADES", 1, 1, False, [])
    wait(50, 60)
    b = app.bars.get(50, [])
    record(
        "contfut_depth_30y",
        len(b) > 2000,
        f"{len(b)} bars" + (f", {b[0]['date']} -> {b[-1]['date']}" if b else ""),
    )

    out["all_errors"] = {str(k): v for k, v in app.errors.items()}
    OUT_JSON.write_text(json.dumps(out, indent=2, default=str))
    print(f"\nwrote {OUT_JSON}")
    app.disconnect()


if __name__ == "__main__":
    main()
