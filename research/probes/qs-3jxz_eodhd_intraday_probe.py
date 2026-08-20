"""qs-3jxz: local, network-touching probe of EODHD's intraday `timestamp` semantics.

Not a CI test (needs EODHD_API_KEY + network) -- run manually, output archived alongside this
script (qs-3jxz_eodhd_intraday_probe.json/.txt).

Method: pull AAPL 1m bars for a known, ordinary recent trading day and look at the bars around
the regular session open. US cash equities open at 09:30 ET (13:30 UTC on 2026-07-21, daylight
time) with a printed opening-auction trade that carries visibly elevated volume relative to the
adjacent pre-market minutes. That volume spike is an external fact the vendor cannot shift: if
the elevated-volume bar is timestamped 13:30:00 UTC, the vendor labels a bar by its OPEN (the
09:30:00 auction print falls inside the bar stamped 13:30); if it is timestamped 13:29:00 UTC
(the bar covering 13:29-13:30), the vendor labels a bar by its CLOSE.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

from quant.config import settings

OUT_JSON = Path(__file__).with_suffix("").as_posix() + ".json"
OUT_TXT = Path(__file__).with_suffix("").as_posix() + ".txt"


def probe() -> dict:
    key = settings().eodhd_api_key
    assert key, "EODHD_API_KEY not set in .env"

    day = datetime(2026, 7, 21, tzinfo=UTC)
    lo = day
    hi = day + timedelta(days=1)

    resp = requests.get(
        "https://eodhd.com/api/intraday/AAPL.US",
        params={
            "api_token": key,
            "interval": "1m",
            "from": int(lo.timestamp()),
            "to": int(hi.timestamp()),
            "fmt": "json",
        },
        timeout=30,
    )
    resp.raise_for_status()
    rows = resp.json()
    assert rows, "no rows returned"

    df = pd.DataFrame(rows)
    df["ts_utc"] = pd.to_datetime(df["timestamp"], unit="s", utc=True)
    df = df.sort_values("ts_utc").reset_index(drop=True)

    window = df[(df["ts_utc"] >= "2026-07-21T13:25:00Z") & (df["ts_utc"] <= "2026-07-21T13:35:00Z")]
    bars = [
        {
            "ts_utc": pd.Timestamp(r["ts_utc"]).isoformat(),
            "open": r["open"],
            "close": r["close"],
            "volume": r["volume"],
        }
        for _, r in window.iterrows()
    ]
    vols = {b["ts_utc"]: b["volume"] for b in bars}
    peak_ts = max(vols, key=lambda k: vols[k]) if vols else None

    return {
        "date": "2026-07-21",
        "expected_session_open_utc_dst": "2026-07-21T13:30:00+00:00",
        "window_bars": bars,
        "peak_volume_bar_ts": peak_ts,
        "verdict": (
            "OPEN-stamped (peak-volume bar ts == 13:30:00, the auction print falls INSIDE it)"
            if peak_ts == "2026-07-21T13:30:00+00:00"
            else (
                "CLOSE-stamped (peak-volume bar ts == 13:29:00, covering 13:29-13:30, the "
                "auction print falls at its right edge)"
                if peak_ts == "2026-07-21T13:29:00+00:00"
                else f"inconclusive from this window, peak at {peak_ts}"
            )
        ),
    }


if __name__ == "__main__":
    out = probe()
    Path(OUT_JSON).write_text(json.dumps(out, indent=2))
    lines = [
        "EODHD intraday (1m, AAPL.US) ts semantics probe -- volume-spike-at-open method",
        f"date: {out['date']}",
        f"expected session open (DST, 09:30 ET): {out['expected_session_open_utc_dst']}",
        "bars 13:25-13:35 UTC:",
    ]
    for b in out["window_bars"]:
        lines.append(
            f"  {b['ts_utc']}  open={b['open']:<10} close={b['close']:<10} vol={b['volume']}"
        )
    lines.append(f"peak volume bar: {out['peak_volume_bar_ts']}")
    lines.append(f"verdict: {out['verdict']}")
    Path(OUT_TXT).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
