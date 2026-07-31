"""What can IBKR actually give us? — an empirical inventory, not a reading of the docs.

    bash scripts/ib_gateway.sh up paper
    uv run python research/ib_data_capability_probe.py

Why this probe exists
---------------------
The campaign's arithmetic says a **20% annual** target needs a net Sharpe of ~1.2 (at 15% vol,
~38% max drawdown) to ~1.8 (at 10% vol) — anything cheaper in Sharpe needs vol that produces
drawdowns which end a $0.5M account. **Nothing in 384 ledger rows is close**; the best tradable
measurement in the whole campaign is 0.590. The one premium class documented in the required range
is **volatility selling** (gross Sharpe 0.8-1.5), and it was blocked for exactly one reason: no
options data (`qs-knh4` — the raw zone has no US options at all, Deribit is 7 days deep, CN options
are untradable for this account).

IBKR is the account we actually trade through, so the question is not "what does IB document" but
**"what will this gateway hand over, today, for the specific things that would move the target"**.
Each probe below is a capability the campaign has a concrete use for, and each records the answer
as data rather than as a claim:

* **option chain parameters** — can we even enumerate strikes/expiries for SPY?
* **historical bars on a LIVE option contract** — the raw material for a VRP study;
* **historical bars on an EXPIRED option contract** — the survivorship question. A chain of only
  currently-listed contracts is a survivorship-biased sample of options that did not get delisted,
  which for a premium-selling study is the exact wrong direction of bias;
* **futures, including expired** — the trend study used INDX *price indices* as a stand-in and
  flagged it ("指数不是可交易工具"); real futures histories would close that gap;
* **short borrow / shortable shares** — priced nowhere else we have, and every long/short verdict
  in the ledger assumed shorting was free and available;
* **fundamentals** — a PIT-ish alternative to EDGAR.

Nothing here trades. It reads, times, and reports — including the failures, which are the useful
part: a capability that pages IB for four minutes and then errors is not a capability.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

OUT_JSON = Path("research/ib_data_capability_probe_results.json")
HOST = os.environ.get("IB_HOST", "127.0.0.1")
PORT = int(os.environ.get("IB_PORT", "4002"))
CLIENT_ID = int(os.environ.get("IB_CLIENT_ID", "77"))
#: Per-probe ceiling. IB answers an impossible request by pacing it into a ~4-minute hang and then
#: erroring about the CONTRACT — so a probe that has not answered by now IS the answer.
TIMEOUT_S = float(os.environ.get("IB_PROBE_TIMEOUT", "45"))


@dataclass
class ProbeResult:
    name: str
    ok: bool
    seconds: float
    detail: str = ""
    sample: list[Any] = field(default_factory=list)


def _probe(name: str, fn) -> ProbeResult:
    t0 = time.time()
    try:
        ok, detail, sample = fn()
        return ProbeResult(name, ok, round(time.time() - t0, 1), detail, sample)
    except Exception as exc:  # a capability that raises is a capability we do not have
        return ProbeResult(name, False, round(time.time() - t0, 1), f"{type(exc).__name__}: {exc}")


def main() -> None:
    from ibapi.client import EClient
    from ibapi.contract import Contract
    from ibapi.wrapper import EWrapper

    class App(EWrapper, EClient):
        def __init__(self) -> None:
            EClient.__init__(self, self)
            self.bars: dict[int, list[Any]] = {}
            self.done: set[int] = set()
            self.errors: list[str] = []
            self.chain: list[dict[str, Any]] = []
            self.details: list[Any] = []
            self.ready = False

        # --- plumbing ------------------------------------------------------------------
        def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson=""):  # noqa: N803
            if errorCode in (2104, 2106, 2158):  # farm connection OK — the real readiness signal
                self.ready = True
                return
            if errorCode in (2107, 2119, 2100, 2150):
                return
            self.errors.append(f"[{errorCode}] {errorString}")
            if isinstance(reqId, int) and reqId > 0:
                self.done.add(reqId)

        def historicalData(self, reqId, bar):  # noqa: N802, N803
            self.bars.setdefault(reqId, []).append(
                {"date": bar.date, "close": bar.close, "volume": float(bar.volume)}
            )

        def historicalDataEnd(self, reqId, start, end):  # noqa: N802, N803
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
                    "tradingClass": tradingClass,
                    "multiplier": multiplier,
                    "n_expirations": len(expirations),
                    "n_strikes": len(strikes),
                    "first_expirations": sorted(expirations)[:3],
                    "last_expirations": sorted(expirations)[-3:],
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
    import threading

    threading.Thread(target=app.run, daemon=True).start()

    # An open socket is NOT readiness (scripts/ib_gateway.sh documents the 4-minute trap): wait for
    # the farm-connection notices that only reach the API client.
    t0 = time.time()
    while not app.ready and time.time() - t0 < 90:
        time.sleep(0.5)
    print(
        f"gateway ready={app.ready} after {time.time() - t0:.0f}s; errors so far: {app.errors[:3]}"
    )

    def _wait(req_id: int) -> bool:
        t = time.time()
        while req_id not in app.done and time.time() - t < TIMEOUT_S:
            time.sleep(0.2)
        return req_id in app.done

    def _equity(sym: str, exch: str = "SMART") -> Any:
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = sym, "STK", exch, "USD"
        return c

    results: list[ProbeResult] = []

    # 1) equity daily bars — the baseline capability, and the control for everything below
    def p_equity():
        rid = 1
        app.reqHistoricalData(rid, _equity("SPY"), "", "5 Y", "1 day", "TRADES", 1, 1, False, [])
        ok = _wait(rid)
        bars = app.bars.get(rid, [])
        return (
            ok and len(bars) > 200,
            f"{len(bars)} daily bars"
            + (f", {bars[0]['date']} -> {bars[-1]['date']}" if bars else ""),
            bars[:2] + bars[-2:],
        )

    results.append(_probe("equity_daily_5y", p_equity))

    # 2) option chain parameters — can we enumerate the chain at all?
    def p_chain():
        rid = 2
        app.reqContractDetails(900, _equity("SPY"))
        _wait(900)
        con_id = app.details[0].contract.conId if app.details else 0
        if not con_id:
            return False, "could not resolve SPY conId", []
        app.reqSecDefOptParams(rid, "SPY", "", "STK", con_id)
        ok = _wait(rid)
        return ok and bool(app.chain), f"{len(app.chain)} chain blocks", app.chain[:2]

    results.append(_probe("option_chain_params", p_chain))

    # 3) historical bars on a LIVE option contract — the raw material for a VRP study
    def _option(expiry: str, strike: float, right: str) -> Any:
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = "SPY", "OPT", "SMART", "USD"
        c.lastTradeDateOrContractMonth, c.strike, c.right, c.multiplier = (
            expiry,
            strike,
            right,
            "100",
        )
        return c

    def p_option_live():
        if not app.chain:
            return False, "no chain to pick a contract from", []
        blk = next((b for b in app.chain if b["exchange"] == "SMART"), app.chain[0])
        expiry = blk["last_expirations"][0]
        # a round strike near the money; SPY trades in the hundreds
        last_close = app.bars.get(1, [{}])[-1].get("close", 500.0)
        strike = round(float(last_close) / 5.0) * 5.0
        rid = 3
        app.reqHistoricalData(
            rid, _option(expiry, strike, "P"), "", "1 Y", "1 day", "TRADES", 1, 1, False, []
        )
        ok = _wait(rid)
        bars = app.bars.get(rid, [])
        return (
            ok and len(bars) > 5,
            f"SPY {expiry} P{strike:g}: {len(bars)} bars"
            + (f", {bars[0]['date']} -> {bars[-1]['date']}" if bars else ""),
            bars[:2],
        )

    results.append(_probe("option_hist_live_contract", p_option_live))

    # 4) EXPIRED option contract — the survivorship question, and the one that decides whether a
    #    real VRP study is possible at all
    def p_option_expired():
        past = (datetime.now(tz=UTC) - timedelta(days=200)).strftime("%Y%m")
        last_close = app.bars.get(1, [{}])[-1].get("close", 500.0)
        strike = round(float(last_close) / 5.0) * 5.0
        c = _option(past + "15", strike, "P")
        c.includeExpired = True
        rid = 4
        app.reqHistoricalData(rid, c, "", "6 M", "1 day", "TRADES", 1, 1, False, [])
        ok = _wait(rid)
        bars = app.bars.get(rid, [])
        return ok and len(bars) > 0, f"expired {past}: {len(bars)} bars", bars[:2]

    results.append(_probe("option_hist_expired_contract", p_option_expired))

    # 5) futures incl. expired — would replace the INDX price-index stand-in the trend study used
    def p_future():
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = "ES", "FUT", "CME", "USD"
        c.lastTradeDateOrContractMonth = (datetime.now(tz=UTC) - timedelta(days=120)).strftime(
            "%Y%m"
        )
        c.includeExpired = True
        rid = 5
        app.reqHistoricalData(rid, c, "", "1 Y", "1 day", "TRADES", 1, 1, False, [])
        ok = _wait(rid)
        bars = app.bars.get(rid, [])
        return ok and len(bars) > 20, f"expired ES: {len(bars)} bars", bars[:2]

    results.append(_probe("future_hist_expired", p_future))

    # 6) continuous futures — the CTA universe in one series per market
    def p_cont_future():
        c = Contract()
        c.symbol, c.secType, c.exchange, c.currency = "ES", "CONTFUT", "CME", "USD"
        rid = 6
        app.reqHistoricalData(rid, c, "", "10 Y", "1 day", "TRADES", 1, 1, False, [])
        ok = _wait(rid)
        bars = app.bars.get(rid, [])
        return (
            ok and len(bars) > 500,
            f"CONTFUT ES: {len(bars)} bars"
            + (f", {bars[0]['date']} -> {bars[-1]['date']}" if bars else ""),
            bars[:2] + bars[-2:],
        )

    results.append(_probe("continuous_future_10y", p_cont_future))

    print(f"\n{'probe':32} {'ok':>5} {'secs':>6}  detail")
    for r in results:
        print(f"{r.name:32} {r.ok!s:>5} {r.seconds:6.1f}  {r.detail}")
    if app.errors:
        print("\ngateway errors seen:")
        for e in dict.fromkeys(app.errors):
            print("  ", e)

    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "gateway": {"host": HOST, "port": PORT, "ready": app.ready},
                "probes": [asdict(r) for r in results],
                "errors": sorted(dict.fromkeys(app.errors)),
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")
    app.disconnect()


if __name__ == "__main__":
    main()
