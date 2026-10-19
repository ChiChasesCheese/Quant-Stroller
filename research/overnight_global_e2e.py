"""qs-e80m: overnight vs intraday returns, re-run the way the 寒叔 video tells it.

Video (Douyin @寒叔聊投资, aweme 7697935247249296703, distilled in
``research/rejected/good_news_gaps.md``): SPX held only overnight 1993-2020 turns $10k into
$138.8k, held only intraday into $9.2k; NDX overnight +3400%, intraday -30%; across 20+ markets
overnight is up 10x+ and over half the markets lose 80%+ intraday; Shanghai is the mirror image
(overnight -86%, intraday ~18x) because of T+1, and CSI300 index futures (T+0) flip back to the
global pattern; costs (~10%/yr) make the round trip untradable.

What the repo already knows (not redone): ``research/rejected/overnight_anomaly.md`` and
``research/pods/podO_overnight_recheck`` — US-ETF overnight is real gross, break-even ~1.6-1.9
bps per side for the nightly round trip, REJECT on DSR. This script adds what was never tested:
the long SPY/QQQ history, global indices, China index vs T+0 futures, per-market break-evens.

Data (all through ``quant.data`` readers): US ETFs ``raw_bars("US", basis="adjusted")`` (open and
close on ONE basis — the mixed basis is the phantom-overnight trap podO documented); global
indices ``raw_bars("INDX")``; China ``cn_index_ohlc`` (jqdata) and dated index-futures contracts
``cn_futures_variety_daily`` — each day the contract with the largest PRIOR-day open interest,
overnight = that contract's open / its own prior close (no roll jumps, no settlement prices).

Open-price audit first: an index whose vendor "open" is just the prior close (stale) shows a
zero overnight and pushes everything into intraday. Per series: share of days with
|open/prior close - 1| < 1e-6, opens outside [low, high], |overnight| > 15%. A series with
> 5% stale opens is reported but excluded from the cross-market verdict.

Usage (fornax)::

    PYTHONPATH=src python research/overnight_global_e2e.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent / "overnight_global_results.json"
VIDEO_END = "2020-12-31"

US_ETFS = {
    "SPY": "S&P 500 (SPY)",
    "QQQ": "Nasdaq 100 (QQQ)",
    "IWM": "Russell 2000 (IWM)",
    "DIA": "Dow (DIA)",
}
INDICES = {
    "GSPC": "S&P 500",
    "NDX": "Nasdaq 100",
    "DJI": "Dow Jones",
    "N225": "Nikkei 225",
    "GDAXI": "DAX",
    "FCHI": "CAC 40",
    "STOXX50E": "Euro Stoxx 50",
    "IBEX": "IBEX 35",
    "AEX": "AEX",
    "SSMI": "SMI",
    "HSI": "Hang Seng",
    "SSEC": "Shanghai Composite (EODHD)",
    "KS11": "KOSPI",
    "TWII": "Taiwan Weighted",
    "AXJO": "ASX 200",
    "BSESN": "Sensex",
    "NSEI": "Nifty 50",
    "BVSP": "Bovespa",
    "GSPTSE": "TSX",
    "MXX": "IPC Mexico",
    "JKSE": "Jakarta Composite",
}
CN_INDEX = {
    "000001.XSHG": "上证综指",
    "000300.XSHG": "沪深300",
    "000016.XSHG": "上证50",
    "000905.XSHG": "中证500",
    "000852.XSHG": "中证1000",
}
CN_FUT = {"IF": "000300.XSHG", "IH": "000016.XSHG", "IC": "000905.XSHG", "IM": "000852.XSHG"}


def _legs(df: pd.DataFrame) -> pd.DataFrame:
    """ts-indexed overnight / intraday / close-to-close simple returns from [ts, open, close]."""
    d = df.set_index("ts").sort_index()
    prev = d["close"].shift(1)
    return pd.DataFrame(
        {
            "on": d["open"] / prev - 1.0,
            "id": d["close"] / d["open"] - 1.0,
            "cc": d["close"] / prev - 1.0,
        }
    ).iloc[1:]


def _audit(df: pd.DataFrame) -> dict[str, float]:
    d = df.set_index("ts").sort_index()
    prev = d["close"].shift(1)
    gap = (d["open"] / prev - 1.0).iloc[1:]
    out = {
        "n_days": len(gap),
        "stale_open_share": float((gap.abs() < 1e-6).mean()),
        "extreme_overnight_share": float((gap.abs() > 0.15).mean()),
    }
    if {"high", "low"} <= set(d.columns):
        o, h, lo = d["open"], d["high"], d["low"]
        out["open_outside_bar_share"] = float(((o > h * 1.0001) | (o < lo * 0.9999)).mean())
    return out


def _stats(legs: pd.DataFrame, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    x = legs.loc[start:end].dropna()
    if len(x) < 60:
        return {"n": len(x)}
    yrs = len(x) / 252
    res: dict[str, Any] = {
        "n": len(x),
        "from": str(x.index[0].date()),
        "to": str(x.index[-1].date()),
    }
    for leg in ("on", "id", "cc"):
        r = x[leg]
        growth = float((1 + r).prod())
        res[leg] = {
            "usd_10k_to": round(10_000 * growth, 0),
            "cagr": float(growth ** (1 / yrs) - 1),
            "mean_bps_day": float(r.mean() * 1e4),
            "t_mean": float(r.mean() / r.std() * np.sqrt(len(r))),
            "sharpe": float(r.mean() / r.std() * np.sqrt(252)),
        }
    yr = x.groupby(x.index.year)
    res["share_years_on_beats_id"] = float(
        (
            (yr["on"].apply(lambda s: (1 + s).prod())) > (yr["id"].apply(lambda s: (1 + s).prod()))
        ).mean()
    )
    # break-even one-way cost for the nightly round trip (2 sides/day, flat intraday)
    res["breakeven_bps_per_side"] = float(x["on"].mean() * 1e4 / 2)
    return res


def _dominant_futures(variety: str) -> pd.DataFrame:
    """Same-contract overnight/intraday on the contract with the largest prior-day OI."""
    from quant.data.sources.cn_futures_src import cn_futures_variety_daily

    raw = cn_futures_variety_daily(variety)
    if raw.empty:
        return pd.DataFrame(columns=["ts", "open", "close"])
    oi = raw.pivot_table(index="ts", columns="code", values="open_interest")
    op = raw.pivot_table(index="ts", columns="code", values="open")
    cl = raw.pivot_table(index="ts", columns="code", values="close")
    pick = oi.shift(1).idxmax(axis=1).dropna()  # causal: chosen from yesterday's OI
    rows = []
    for ts, code in pick.items():
        i = cl.index.get_loc(ts)
        if i == 0:
            continue
        pc, o, c = cl[code].iloc[i - 1], op[code].iloc[i], cl[code].iloc[i]
        if np.isfinite(pc) and np.isfinite(o) and np.isfinite(c) and pc > 0 and o > 0:
            rows.append((ts, o / pc - 1.0, c / o - 1.0, c / pc - 1.0, code))
    return pd.DataFrame(rows, columns=["ts", "on", "id", "cc", "code"]).set_index("ts")


def main() -> None:
    from quant.data.cn_ashare import cn_index_ohlc
    from quant.data.raw import raw_bars

    res: dict[str, Any] = {"video_window_end": VIDEO_END, "us": {}, "indices": {}, "china": {}}

    for code, name in US_ETFS.items():
        df = raw_bars("US", code, basis="adjusted")
        legs = _legs(df)
        res["us"][code] = {
            "name": name,
            "audit": _audit(df),
            "video_window": _stats(legs, None, VIDEO_END),
            "full": _stats(legs),
        }

    for code, name in INDICES.items():
        df = raw_bars("INDX", code, basis="raw")
        if df.empty:
            res["indices"][code] = {"name": name, "missing": True}
            continue
        legs = _legs(df)
        res["indices"][code] = {
            "name": name,
            "audit": _audit(df),
            "video_window": _stats(legs, None, VIDEO_END),
            "full": _stats(legs),
        }

    for code, name in CN_INDEX.items():
        df = cn_index_ohlc(code)
        if df.empty:
            res["china"][code] = {"name": name, "missing": True}
            continue
        legs = _legs(df)
        res["china"][code] = {
            "name": name,
            "audit": _audit(df),
            "video_window": _stats(legs, None, VIDEO_END),
            "full": _stats(legs),
        }
    for var, idx in CN_FUT.items():
        legs = _dominant_futures(var)
        if legs.empty:
            res["china"][f"{var}_fut"] = {"missing": True}
            continue
        # same dates as the index for an apples-to-apples comparison
        ix = _legs(cn_index_ohlc(idx)) if not cn_index_ohlc(idx).empty else None
        both = legs.index.intersection(ix.index) if ix is not None else legs.index
        res["china"][f"{var}_fut"] = {
            "name": f"{var} futures (dominant by prior OI)",
            "index": idx,
            "full": _stats(legs[["on", "id", "cc"]]),
            "same_dates_futures": _stats(legs.loc[both, ["on", "id", "cc"]]),
            "same_dates_index": _stats(ix.loc[both]) if ix is not None else None,
            "rolls": int((legs["code"] != legs["code"].shift(1)).sum()),
        }

    OUT.write_text(json.dumps(res, indent=1, default=str))

    def line(tag: str, name: str, st: dict[str, Any], au: dict[str, Any] | None) -> None:
        if "on" not in st:
            print(f"{tag:12s} {name:28s} n={st.get('n')}")
            return
        flag = ""
        if au and au.get("stale_open_share", 0) > 0.05:
            flag = f"  STALE-OPEN {au['stale_open_share']:.0%}"
        print(
            f"{tag:12s} {name:28s} {st['from']}..{st['to']}  $10k→ ON {st['on']['usd_10k_to']:>12,.0f}"
            f"  ID {st['id']['usd_10k_to']:>10,.0f}  ON {st['on']['mean_bps_day']:+6.2f}bp/d "
            f"(t {st['on']['t_mean']:+.1f})  ID {st['id']['mean_bps_day']:+6.2f}  "
            f"BE {st['breakeven_bps_per_side']:+.2f}bp/side{flag}"
        )

    print("== video window (to 2020-12-31)")
    for grp in ("us", "indices", "china"):
        for code, v in res[grp].items():
            if v.get("missing"):
                continue
            st = v.get("video_window") or v.get("same_dates_futures")
            line(code, v.get("name", code), st, v.get("audit"))
    print("== full history")
    for grp in ("us", "indices", "china"):
        for code, v in res[grp].items():
            if v.get("missing"):
                continue
            line(code, v.get("name", code), v["full"], v.get("audit"))
    for var in CN_FUT:
        v = res["china"].get(f"{var}_fut", {})
        if v.get("same_dates_index"):
            print(
                f"-- {var}: same dates  futures ON {v['same_dates_futures']['on']['mean_bps_day']:+.2f} "
                f"ID {v['same_dates_futures']['id']['mean_bps_day']:+.2f}  vs index ON "
                f"{v['same_dates_index']['on']['mean_bps_day']:+.2f} ID {v['same_dates_index']['id']['mean_bps_day']:+.2f} bp/d"
                f"  rolls={v['rolls']}"
            )
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
