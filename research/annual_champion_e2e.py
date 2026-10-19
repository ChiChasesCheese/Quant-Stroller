"""qs-bqsk: "buy last year's S&P 500 top performer every January" (Douyin @陆川投资笔记).

Video (no speech; read from the frames, aweme 7698194521738063089): at each year start put 100%
into the S&P 500 member with the highest total return over the previous calendar year, hold to
year-end, dividends reinvested, no costs. 2016-2025 picks NFLX, NVDA, ALGN, AMD, AMD, TSLA, DVN,
OXY, NVDA, PLTR; $10k -> $1,274,458 (127x) vs the S&P x4.0; starting one year earlier
(2015-2024) only $555,484. Data: Macrotrends total returns + Slickcharts member returns.

Test (written before the first run)
-----------------------------------
* membership PIT: ``SP500Universe`` (1996 ->), eligible = a member on the last session of Y-1;
  the ranking uses each member's FULL Y-1 total return from unmasked adjusted prices (a December
  joiner like TSLA 2020 is ranked on its whole year, as Slickcharts does).
* prices: the raw zone's adjusted closes (dividends folded) via ``raw_ohlcv_panels`` — survivorship
  free; a reused ticker resolves to the entity listed during the membership (``X`` or ``X_old``).
* hold from the close of the last session of Y-1 (≈ the January open) to the close of the last
  session of Y; a name that stops trading mid-year sits in cash at its last price.
* reproduce 2016-2025, then every 10-year window 1997-2006 .. 2016-2025, the full 1997-2025 run,
  and Top-N for N in {1, 3, 5, 10} (equal weight); 10 bp per side.
* gate: ``run_experiment`` (family ``annual_champion``, n_trials = 4 = the N grid) on a daily
  weight panel (weights fixed within each year — equal-weight rebalanced daily for N > 1, exact for
  N = 1) against the unmasked member panel; DSR is the arbiter.

Usage (fornax)::

    PYTHONPATH=src python research/annual_champion_e2e.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent / "annual_champion_results.json"
FAMILY = "annual_champion"
TOP_NS = (1, 3, 5, 10)
FEE = 10 / 1e4
VIDEO = {
    2016: "NFLX",
    2017: "NVDA",
    2018: "ALGN",
    2019: "AMD",
    2020: "AMD",
    2021: "TSLA",
    2022: "DVN",
    2023: "OXY",
    2024: "NVDA",
    2025: "PLTR",
}


def load() -> tuple[pd.DataFrame, pd.DataFrame, dict[str, str]]:
    """(adjusted close panel by membership ticker, PIT membership matrix, ticker -> lake code)."""
    from quant.data.raw import raw_ohlcv_panels
    from quant.data.universe import SP500Universe

    uni = SP500Universe()
    tickers = uni.tickers_in_range("1996-01-01", "2026-07-03")
    m = uni._df  # membership rows (ticker, start_date, end_date)
    cands = sorted(
        {t.replace(".", "-") for t in tickers} | {f"{t.replace('.', '-')}_old" for t in tickers}
    )
    from quant.data.artifacts import clean_panel

    raw = raw_ohlcv_panels("US", cands, start=pd.Timestamp("1995-01-01"))
    # corrupt prints would otherwise crown fake "champions": volume-aware repair + clean_panel
    px, _, dropped = clean_panel(raw["close"], volume=raw["volume"])
    print(f"clean_panel dropped {len(dropped)} codes: {dropped[:20]}")
    chosen: dict[str, str] = {}
    for t in tickers:
        rows = m[m["ticker"] == t]
        first = rows["start_date"].min()
        last = rows["end_date"].max() if rows["end_date"].notna().all() else px.index.max()
        best, best_cov = None, -1.0
        for code in (t.replace(".", "-"), f"{t.replace('.', '-')}_old"):
            if code not in px.columns:
                continue
            s = px[code].loc[first:last]
            cov = float(s.notna().mean()) if len(s) else 0.0
            if cov > best_cov:
                best, best_cov = code, cov
        if best is not None and best_cov > 0.5:
            chosen[t] = best
    close = pd.DataFrame({t: px[c] for t, c in chosen.items()}).sort_index()
    vol = pd.DataFrame({t: raw["volume"][c] for t, c in chosen.items()}).reindex(close.index)
    # The raw zone carries level-shift adjustment artifacts on old reused/merged tickers (FE 1997
    # x235 in one day, RRD 2001 x442, FBF 2002 x305, zero volume) that clean_panel blanks for a bar
    # but cannot undo. Chain-link daily returns and zero any |r| > 35% day that is not
    # volume-confirmed (>= 3x its 60d median) — an S&P 500 member essentially never moves that much
    # on ordinary volume; real crashes/jumps trade heavy volume and are kept.
    r = close.pct_change(fill_method=None)
    med = vol.rolling(60, min_periods=20).median().shift(1)
    artifact = (r.abs() > 0.35) & ~(vol >= 3.0 * med)
    print(
        f"zeroed {int(artifact.to_numpy().sum())} unconfirmed |r|>35% days "
        f"across {int(artifact.any().sum())} names"
    )
    r = r.mask(artifact, 0.0)
    close = (1.0 + r.fillna(0.0)).cumprod().where(close.notna())
    member = uni.membership_matrix(close.index).reindex(columns=close.columns, fill_value=False)
    return close, member, chosen


def year_ends(idx: pd.DatetimeIndex) -> pd.Series:
    s = pd.Series(idx, index=idx)
    return s.groupby(idx.year).max()


def picks(close: pd.DataFrame, member: pd.DataFrame, n: int) -> dict[int, list[tuple[str, float]]]:
    """Year Y -> top-n (ticker, Y-1 total return) among members on the last session of Y-1."""
    ye = year_ends(close.index)
    out: dict[int, list[tuple[str, float]]] = {}
    for y in ye.index[1:]:
        if y - 1 not in ye.index or y - 2 not in ye.index:
            continue
        t1, t0 = ye[y - 1], ye[y - 2]
        r = close.loc[t1] / close.loc[t0] - 1.0
        elig = member.loc[t1] & r.notna()
        top = r[elig].sort_values(ascending=False).head(n)
        out[int(y)] = [(str(k), float(v)) for k, v in top.items()]
    return out


def hold_return(close: pd.DataFrame, names: list[str], y: int) -> tuple[float, list[float]]:
    """Equal-weight buy-and-hold return over year y (cash at the last print if a name stops)."""
    ye = year_ends(close.index)
    if y not in ye.index or y - 1 not in ye.index:
        return float("nan"), []
    t0, t1 = ye[y - 1], ye[y]
    rets = []
    for k in names:
        s = close[k].loc[t0:t1].dropna()
        rets.append(float(s.iloc[-1] / s.iloc[0] - 1.0) if len(s) >= 2 else 0.0)
    gross = float(np.mean(rets)) if rets else 0.0
    return (1 + gross) * (1 - FEE) ** 2 - 1, rets


def main() -> None:
    from quant.data.raw import raw_bars

    close, member, chosen = load()
    print(f"panel {close.shape} {close.index.min().date()}..{close.index.max().date()}")
    spy = raw_bars("US", "SPY", basis="adjusted").set_index("ts")["close"]
    spy_ye = spy.groupby(spy.index.year).last()
    res: dict[str, Any] = {"family": FAMILY, "n_mapped": len(chosen)}

    by_n: dict[int, pd.Series] = {}
    for n in TOP_NS:
        pk = picks(close, member, n)
        yr: dict[int, float] = {}
        detail = {}
        for y, lst in pk.items():
            if y > 2025:
                continue
            r, each = hold_return(close, [k for k, _ in lst], y)
            yr[y] = r
            detail[y] = {
                "picks": [(k, round(v, 3)) for k, v in lst],
                "hold": round(r, 4),
                "each": [round(x, 4) for x in each],
            }
        by_n[n] = pd.Series(yr).sort_index()
        res[f"top{n}"] = {"years": detail}

    spy_y = (spy_ye / spy_ye.shift(1) - 1).loc[by_n[1].index]
    res["spy_yearly"] = {int(k): round(float(v), 4) for k, v in spy_y.items()}

    # 1) reproduce the video window
    t1 = res["top1"]["years"]
    repro = {
        y: {
            "video": VIDEO[y],
            "ours": t1[y]["picks"][0][0] if y in t1 else None,
            "ours_hold": t1.get(y, {}).get("hold"),
        }
        for y in VIDEO
    }
    v = by_n[1].loc[2016:2025]
    res["video_window_2016_2025"] = {
        "picks": repro,
        "multiple": float((1 + v).prod()),
        "spy_multiple": float((1 + spy_y.loc[2016:2025]).prod()),
    }
    print("video window:", json.dumps(res["video_window_2016_2025"], default=str))

    # 2) every 10-year window, every N
    windows = {}
    for n, s in by_n.items():
        w = {}
        for start in range(int(s.index.min()), 2017):
            seg = s.loc[start : start + 9]
            if len(seg) == 10:
                w[f"{start}-{start + 9}"] = round(float((1 + seg).prod()), 2)
        windows[f"top{n}"] = w
    spyw = {
        f"{a}-{a + 9}": round(float((1 + spy_y.loc[a : a + 9]).prod()), 2)
        for a in range(int(spy_y.index.min()), 2017)
        if len(spy_y.loc[a : a + 9]) == 10
    }
    windows["spy"] = spyw
    res["ten_year_windows"] = windows
    for k, w in windows.items():
        vals = np.array(list(w.values()))
        print(
            f"{k:6s} 10y multiple: median {np.median(vals):7.2f}  min {vals.min():6.2f}  "
            f"max {vals.max():8.2f}  share<SPY "
            f"{np.mean([w[x] < spyw[x] for x in w]) if k != 'spy' else float('nan'):.2f}"
        )

    # 3) full period stats
    full = {}
    for n, s in by_n.items():
        s = s.dropna()
        eq = (1 + s).cumprod()
        full[f"top{n}"] = {
            "years": f"{s.index.min()}-{s.index.max()}",
            "multiple": float(eq.iloc[-1]),
            "cagr": float(eq.iloc[-1] ** (1 / len(s)) - 1),
            "worst_year": float(s.min()),
            "max_dd_yearly": float((eq / eq.cummax() - 1).min()),
            "beat_spy_years": float((s > spy_y.loc[s.index]).mean()),
        }
    s = spy_y.loc[by_n[1].dropna().index]
    full["spy"] = {
        "multiple": float((1 + s).prod()),
        "cagr": float((1 + s).prod() ** (1 / len(s)) - 1),
    }
    res["full_period"] = full
    print("full:", json.dumps(full, default=str))

    # 4) the gate — daily weights fixed within each year
    from quant.experiment.harness import run_experiment
    from quant.experiment.ledger import LedgerRoot

    def make(n: int):
        def signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            cl, mem = b["close"], b["member"]
            ye = year_ends(cl.index)
            w = pd.DataFrame(0.0, index=cl.index, columns=cl.columns)
            for y in ye.index[2:]:
                t1, t0 = ye[y - 1], ye[y - 2]
                r = cl.loc[t1] / cl.loc[t0] - 1.0
                top = r[(mem.loc[t1] > 0) & r.notna()].sort_values(ascending=False).head(n).index
                # switched on the FIRST session of year y (ranked on data through Y-1's last
                # close): a bar that merely ends the sample is never mistaken for a year-end, so
                # the signal is truncation-invariant. Costs the video's Jan-1 entry one session.
                rows = (cl.index > t1) & (cl.index <= ye[y])
                w.loc[rows] = 0.0
                if len(top):
                    w.loc[rows, top] = 1.0 / len(top)
            return w

        return signal

    bundle = {"close": close, "member": member.astype(float)}
    gate = {}
    for n in TOP_NS:
        r = run_experiment(
            make(n),
            bundle,
            family=FAMILY,
            lookback=252,
            holding=252,
            n_trials=len(TOP_NS),
            ledger_root=LedgerRoot.canonical(),
            fee_bps=10.0,
            market="us.stock",
            exp_id=f"{FAMILY}__top{n}",
        )
        gate[f"top{n}"] = {
            "verdict": r.verdict,
            "oos_sharpe": r.sharpe,
            "gates": {g.name: f"{g.severity.value}: {g.message}" for g in r.gates},
        }
        print(f"top{n}: {r.verdict} OOS {r.sharpe:+.2f}")
        for k, vv in gate[f"top{n}"]["gates"].items():
            print("   ", k, vv)
    res["gate"] = gate
    OUT.write_text(json.dumps(res, indent=1, default=str))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
