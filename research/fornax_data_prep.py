"""Gather + clean every ~/dataset source on fornax into framework-ready panels.

Read-only over ``~/dataset``; writes cleaned parquet + a MANIFEST to
``research/data_cache/`` under the repo working tree (never committed — parquet).

The ``.npz`` markets (12 equity countries, FX, crypto) go through
:class:`quant.data.sources.npz_matrix_src.NpzMatrixSource` — the tested adapter that turns
the raw ``(tickers x times)`` matrices into a cleaned close panel (``.close_panel``). Those
panels are **severely survivor-biased** (the .npz ticker lists are a currently-listed
snapshot back-filled through history — qs-5kkj); read that adapter's class docstring before
using one for a cross-sectional verdict. Measured on the ``us`` dir only; the other equity
dirs come off the same vendor pipeline, so assume the same until someone measures them.
FX and crypto are unmeasured and a different question anyway — an FX cross or a dead token
does not "delist" the way a stock does, and the FX dir is mostly synthetic crosses (see
`reference_fornax_forex_audit`), so treat its coverage as its own open question rather than
as either clean or biased. CN A-share (via ``cn_panel``) and commodities
(World-Bank parquet) reuse their existing readers. Each cached panel gets a light audit
(a random sample through ``audit_bars``). Restartable: an existing cache file is skipped.

Run on fornax:
    conda run -n zc python research/fornax_data_prep.py            # everything
    conda run -n zc python research/fornax_data_prep.py us fx cn   # a subset
"""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

import pandas as pd

from quant.data.sources.npz_matrix_src import NpzMatrixSource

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
    span = (
        f"{panel.index.min().date()}..{panel.index.max().date()}" if len(panel.index) else "empty"
    )
    density = float(panel.notna().to_numpy().mean()) if panel.size else 0.0
    note(
        f"- **{name}**: {panel.shape[1]} tickers x {panel.shape[0]} days "
        f"({span}), density={density:.1%}, {_audit_sample(panel)} -> `{fp.name}`"
    )


def do_us() -> None:
    if (OUT / "us_close.parquet").exists():
        note("- **us_close**: cached, skipped")
        return
    src = NpzMatrixSource(DS / "stock_data" / "us", market_full="us.stock")
    _cache("us_close", src.close_panel(top_n=EQUITY_TOPN_US, min_days=EQUITY_MIN_DAYS))


def do_intl() -> None:
    for code in ["uk", "de", "hk", "ca", "fr", "kr", "au", "ch", "nl", "za", "hu"]:
        name = f"intl_{code}_close"
        if (OUT / f"{name}.parquet").exists():
            note(f"- **{name}**: cached, skipped")
            continue
        try:
            src = NpzMatrixSource(DS / "stock_data" / code, market_full=f"{code}.stock")
            _cache(name, src.close_panel(top_n=EQUITY_TOPN_INTL, min_days=EQUITY_MIN_DAYS))
        except Exception as e:
            note(f"- **{name}**: FAILED — {e}")


def do_fx() -> None:
    if (OUT / "fx_g10_close.parquet").exists():
        note("- **fx_g10_close**: cached, skipped")
        return
    src = NpzMatrixSource(DS / "fx_data", market_full="fx.spot")
    g10 = [p for p in src.available_tickers() if len(p) == 6 and p[:3] in G10 and p[3:] in G10]
    _cache("fx_g10_close", src.close_panel(tickers=g10, min_days=FX_MIN_DAYS))


def do_crypto() -> None:
    if (OUT / "crypto_liquid_close.parquet").exists():
        note("- **crypto_liquid_close**: cached, skipped")
        return
    src = NpzMatrixSource(DS / "crypto_data", market_full="crypto.spot")
    panel = src.close_panel(top_n=CRYPTO_TOPN, min_days=CRYPTO_MIN_DAYS)
    panel.columns = [c.replace("-USD.CC", "") for c in panel.columns]
    _cache("crypto_liquid_close", panel)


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
            _cache(f"{tag}_close", cn_panel(uni).close)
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
