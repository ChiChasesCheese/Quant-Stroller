"""Gather + clean every ~/dataset source on fornax into framework-ready panels.

Read-only over ``~/dataset``; writes cleaned parquet + a MANIFEST to
``research/data_cache/`` under the repo working tree (never committed — parquet).

Design:
* ``.npz`` markets (12 equity countries, FX, crypto) have no framework reader, so we
  load the (tickers x times) matrices in numpy, select a clean/liquid subset *before*
  building any DataFrame (memory-bounded), then cache columns=tickers, index=dates.
* parquet markets (CN A-share via ``cn_panel``, commodities) reuse the existing readers.
* Each cached panel gets a light audit (random sample through ``audit_bars`` + universe
  stats) recorded in the manifest. Restartable: an existing cache file is skipped.

Run on fornax:
    conda run -n zc python research/fornax_data_prep.py            # everything
    conda run -n zc python research/fornax_data_prep.py us fx cn   # a subset
"""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

DS = Path(os.path.expanduser("~/dataset"))
OUT = Path(__file__).resolve().parent / "data_cache"
OUT.mkdir(parents=True, exist_ok=True)

# --- cleaning knobs (清洗) ---
EQUITY_MIN_DAYS = 750  # >= ~3y of real observations to survive
EQUITY_TOPN_US = 3000  # keep the most liquid N (dollar-volume) per big market
EQUITY_TOPN_INTL = 1200
CRYPTO_MIN_DAYS = 400
CRYPTO_TOPN = 150
FX_MIN_DAYS = 750

G10 = {"USD", "EUR", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD", "NOK", "SEK"}

_manifest: list[str] = []


def log(m: str) -> None:
    print(m, flush=True)


def note(m: str) -> None:
    log(m)
    _manifest.append(m)


# --------------------------------------------------------------------------- npz
def _load_matrix(d: Path, field: str) -> np.ndarray | None:
    fp = d / f"{field}.npz"
    if not fp.exists():
        return None
    return np.load(fp, allow_pickle=True)["data"]  # (tickers, times)


def _dates(d: Path) -> pd.DatetimeIndex:
    t = np.load(d / "timestamps.npy", allow_pickle=True)
    return pd.to_datetime(pd.Index(t), utc=True)


def _tickers(d: Path) -> list[str]:
    return [x.strip() for x in open(d / "pairs.txt") if x.strip()]


def _clean_npz_equity(d: Path, topn: int, min_days: int) -> pd.DataFrame:
    """adjusted_close (tickers x times) -> cleaned (dates x tickers) close panel.

    Selection is done in numpy before any DataFrame is built (US is 51k x 16k)."""
    close = _load_matrix(d, "adjusted_close")
    if close is None:
        raise FileNotFoundError(f"{d}/adjusted_close.npz")
    close = close.astype("float64")
    vol = _load_matrix(d, "volume")
    tickers = np.array(_tickers(d))
    dates = _dates(d)
    # align defensive: matrix rows == tickers, cols == dates
    n_t, n_d = close.shape
    tickers = tickers[:n_t]
    dates = dates[:n_d]
    close = close[:, : len(dates)]

    with np.errstate(invalid="ignore"):
        obs = np.sum(np.isfinite(close) & (close > 0), axis=1)
        # dollar volume proxy for liquidity ranking
        if vol is not None:
            vol = vol.astype("float64")[:n_t, : len(dates)]
            dv = np.nanmedian(np.where(np.isfinite(close), close, np.nan) * vol, axis=1)
        else:
            dv = np.nanmedian(np.where(np.isfinite(close), close, np.nan), axis=1)
    ok = obs >= min_days
    dv = np.where(ok, dv, -np.inf)
    keep = np.argsort(dv)[::-1][:topn]
    keep = keep[np.isfinite(dv[keep])]

    sub = close[keep, :].T  # (dates x kept)
    panel = pd.DataFrame(sub, index=dates, columns=tickers[keep])
    panel = panel.replace(0.0, np.nan).dropna(how="all", axis=0).dropna(how="all", axis=1)
    return panel.sort_index()


def _clean_npz_generic(d: Path, topn: int, min_days: int, suffix_strip: str = "") -> pd.DataFrame:
    close = _load_matrix(d, "adjusted_close")
    if close is None:
        close = _load_matrix(d, "close")
    if close is None:
        raise FileNotFoundError(f"{d}/(adjusted_)close.npz")
    close = close.astype("float64")
    vol = _load_matrix(d, "volume")
    tickers = np.array(_tickers(d))
    dates = _dates(d)
    n_t = close.shape[0]
    tickers = tickers[:n_t]
    dates = dates[: close.shape[1]]
    with np.errstate(invalid="ignore"):
        obs = np.sum(np.isfinite(close) & (close > 0), axis=1)
        base = np.where(np.isfinite(close), close, np.nan)
        dv = (
            np.nanmedian(base * vol.astype("float64")[:n_t], axis=1)
            if vol is not None
            else np.nanmedian(base, axis=1)
        )
    ok = obs >= min_days
    dv = np.where(ok, dv, -np.inf)
    keep = np.argsort(dv)[::-1][:topn]
    keep = keep[np.isfinite(dv[keep])]
    names = [t.replace(suffix_strip, "") for t in tickers[keep]]
    panel = pd.DataFrame(close[keep, : len(dates)].T, index=dates, columns=names)
    return (
        panel.replace(0.0, np.nan).dropna(how="all", axis=0).dropna(how="all", axis=1).sort_index()
    )


# ----------------------------------------------------------------------- readers
def _audit_sample(panel: pd.DataFrame, k: int = 24) -> str:
    """Random-sample columns through audit_bars; summarize pass/warn/fail."""
    from quant.data.quality import Severity, audit_bars

    cols = list(panel.columns)
    step = max(1, len(cols) // k)
    picks = cols[::step][:k]
    sev = {"OK": 0, "WARN": 0, "FAIL": 0}
    for c in picks:
        s = panel[c].dropna()
        if s.empty:
            continue
        df = pd.DataFrame(
            {
                "ts": s.index,
                "open": s.values,
                "high": s.values,
                "low": s.values,
                "close": s.values,
                "volume": 1.0,
            }
        )
        rep = audit_bars(df)
        worst = max((ck.severity for ck in rep.checks), default=Severity.OK)
        sev[worst.name] += 1
    return f"audit sample(n={len(picks)}): OK={sev['OK']} WARN={sev['WARN']} FAIL={sev['FAIL']}"


def _cache(name: str, panel: pd.DataFrame) -> None:
    fp = OUT / f"{name}.parquet"
    panel.to_parquet(fp)
    span = f"{panel.index.min().date()}..{panel.index.max().date()}" if len(panel.index) else "empty"
    density = float(panel.notna().to_numpy().mean()) if panel.size else 0.0
    note(
        f"- **{name}**: {panel.shape[1]} tickers x {panel.shape[0]} days "
        f"({span}), density={density:.1%}, {_audit_sample(panel)} → `{fp.name}`"
    )


def do_us() -> None:
    if (OUT / "us_close.parquet").exists():
        note("- **us_close**: cached, skipped")
        return
    _cache("us_close", _clean_npz_equity(DS / "stock_data" / "us", EQUITY_TOPN_US, EQUITY_MIN_DAYS))


def do_intl() -> None:
    for code in ["uk", "de", "hk", "ca", "fr", "kr", "au", "ch", "nl", "za", "hu"]:
        name = f"intl_{code}_close"
        if (OUT / f"{name}.parquet").exists():
            note(f"- **{name}**: cached, skipped")
            continue
        try:
            _cache(
                name, _clean_npz_equity(DS / "stock_data" / code, EQUITY_TOPN_INTL, EQUITY_MIN_DAYS)
            )
        except Exception as e:
            note(f"- **{name}**: FAILED — {e}")


def do_fx() -> None:
    if (OUT / "fx_g10_close.parquet").exists():
        note("- **fx_g10_close**: cached, skipped")
        return
    d = DS / "fx_data"
    close = _load_matrix(d, "close").astype("float64")
    tickers = np.array(_tickers(d))
    dates = _dates(d)[: close.shape[1]]
    g10_idx = [
        i
        for i, p in enumerate(tickers[: close.shape[0]])
        if len(p) == 6 and p[:3] in G10 and p[3:] in G10
    ]
    with np.errstate(invalid="ignore"):
        obs = np.sum(np.isfinite(close), axis=1)
    g10_idx = [i for i in g10_idx if obs[i] >= FX_MIN_DAYS]
    panel = pd.DataFrame(close[g10_idx, : len(dates)].T, index=dates, columns=tickers[g10_idx])
    panel = (
        panel.replace(0.0, np.nan).dropna(how="all", axis=0).dropna(how="all", axis=1).sort_index()
    )
    _cache("fx_g10_close", panel)


def do_crypto() -> None:
    if (OUT / "crypto_liquid_close.parquet").exists():
        note("- **crypto_liquid_close**: cached, skipped")
        return
    _cache(
        "crypto_liquid_close",
        _clean_npz_generic(
            DS / "crypto_data", CRYPTO_TOPN, CRYPTO_MIN_DAYS, suffix_strip="-USD.CC"
        ),
    )


def do_commodities() -> None:
    if (OUT / "commodities_close.parquet").exists():
        note("- **commodities_close**: cached, skipped")
        return
    base = DS / "commodities"
    cols = {}
    for fp in sorted(base.glob("*.parquet")):
        name = fp.stem
        if name.startswith("ALL_COMMODITIES"):
            continue
        df = pd.read_parquet(fp)
        vals = (df["value"] if "value" in df.columns else df.iloc[:, 0]).to_numpy()
        idx = pd.to_datetime(df["date"] if "date" in df.columns else df.index, utc=True)
        cols[name] = pd.Series(vals, index=idx).sort_index()
    _cache("commodities_close", pd.DataFrame(cols).sort_index())


def do_cn() -> None:
    from quant.data.cn_ashare import cn_panel

    for uni, tag in [
        ("hs300+zz500", "cn_hs300_zz500"),
        ("zz1000", "cn_zz1000"),
        ("sz50", "cn_sz50"),
    ]:
        if (OUT / f"{tag}_close.parquet").exists():
            note(f"- **{tag}_close**: cached, skipped")
            continue
        try:
            panel = cn_panel(uni).close
            _cache(f"{tag}_close", panel)
        except Exception as e:
            note(f"- **{tag}_close**: FAILED — {e}\n{traceback.format_exc(limit=2)}")


JOBS = {
    "cn": do_cn,
    "us": do_us,
    "intl": do_intl,
    "fx": do_fx,
    "crypto": do_crypto,
    "commodities": do_commodities,
}


def main(argv: list[str]) -> None:
    which = argv or list(JOBS)
    note("# fornax data cache — clean, framework-ready panels\n")
    note(f"source: `~/dataset` (read-only) · cache: `{OUT}` · jobs: {which}\n")
    for j in which:
        if j not in JOBS:
            log(f"unknown job {j!r}; known: {list(JOBS)}")
            continue
        log(f"\n===== {j} =====")
        try:
            JOBS[j]()
        except Exception as e:
            note(f"- **{j}**: JOB CRASHED — {e}\n{traceback.format_exc(limit=3)}")
    (OUT / "MANIFEST.md").write_text("\n".join(_manifest) + "\n")
    log(f"\nMANIFEST written to {OUT / 'MANIFEST.md'}")


if __name__ == "__main__":
    main(sys.argv[1:])
