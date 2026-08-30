"""qs-3jxz: local, network-touching probe of OKX's candle `ts` semantics via ccxt.

Not a CI test (network + wall-clock dependent) — run manually, output archived alongside this
script as qs-3jxz_okx_ts_probe.json/.txt. See the ticket's PR description for how this was used
to decide ccxt's okx-whitelist entry in tests/data/test_bar_timestamp_convention.py.

Method: fetch the most recent 1m and 1d candles for BTC/USDT and compare the LAST candle's `ts`
against the exchange's own server clock (`fetchTime`). If OKX stamps candle OPEN, the last
(still-forming or just-closed) candle's ts will trail "now" by less than one full bar width in a
way inconsistent with a CLOSE stamp — concretely: a bar whose ts is in the future relative to
"now" is impossible under an OPEN-time convention for a bar that has already been returned as
data, but IS possible under a CLOSE-time convention only once the bar has fully closed. The
sharper, unambiguous signal is OKX's own doc wording (cross-checked separately) plus: for 1m,
compare ts of the newest returned candle to server time — if `now - ts < 60s` consistently across
repeated polls where the candle keeps refreshing (same ts) until it flips, that is the OPEN-time
signature (a currently-forming candle is being served under the timestamp of when it STARTED).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import ccxt
import pandas as pd

OUT_JSON = Path(__file__).with_suffix("").as_posix() + ".json"
OUT_TXT = Path(__file__).with_suffix("").as_posix() + ".txt"


def probe() -> dict:
    ex = ccxt.okx({"enableRateLimit": True})
    result: dict = {"exchange": "okx", "polls": []}

    for i in range(3):
        server_ms = ex.milliseconds()
        row = {
            "poll": i,
            "server_now_utc": pd.Timestamp(server_ms, unit="ms", tz="UTC").isoformat(),
        }
        for tf in ("1m", "1d"):
            bars = ex.fetch_ohlcv("BTC/USDT", timeframe=tf, limit=3)
            row[tf] = [
                {
                    "ts_ms": b[0],
                    "ts_utc": pd.Timestamp(b[0], unit="ms", tz="UTC").isoformat(),
                    "o": b[1],
                    "h": b[2],
                    "l": b[3],
                    "c": b[4],
                    "v": b[5],
                }
                for b in bars
            ]
            last = bars[-1]
            gap_s = (server_ms - last[0]) / 1000.0
            row[f"{tf}_last_ts_to_now_seconds"] = gap_s
        result["polls"].append(row)
        if i < 2:
            time.sleep(20)
    return result


if __name__ == "__main__":
    out = probe()
    Path(OUT_JSON).write_text(json.dumps(out, indent=2))
    lines = [f"OKX ts probe (BTC/USDT), {len(out['polls'])} polls 20s apart"]
    for row in out["polls"]:
        lines.append(f"poll {row['poll']} server_now={row['server_now_utc']}")
        for tf in ("1m", "1d"):
            last = row[tf][-1]
            lines.append(
                f"  {tf} last candle ts={last['ts_utc']} "
                f"(now - ts = {row[f'{tf}_last_ts_to_now_seconds']:.1f}s)"
            )
    Path(OUT_TXT).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
