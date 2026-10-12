"""podV — validate the long-history carry sources BEFORE the rerun (data only, no strategy P&L).

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podV_carry_data/validate_sources.py

Reads only data: no weights, no returns of the book, no ledger. It answers, per gap the
pre-registration fills, "is this source the object we think it is, and how far is it from the
measured source where both exist?" — so the fill rule can be fixed before the rerun is seen.
Writes ``results_source_validation.json`` next to this file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from quant.core.financing import year_fractions
from quant.data.index_carry import (
    INDX_CARRY_SPECS,
    etf_distribution_yield,
    indx_carry_convention,
    tr_pair_credit,
)
from quant.data.macro.rates import short_rate_series
from quant.data.panel import cross_market_close_panel
from quant.data.raw_carry import (
    dtb3_short_rate,
    french_country_dividend_credit,
    shiller_dividend_yield,
)

HERE = Path(__file__).resolve().parent
OUT = HERE / "results_source_validation.json"
UNIVERSE = [
    "GSPC",
    "N225",
    "GDAXI",
    "HSI",
    "KS11",
    "TWII",
    "AORD",
    "GSPTSE",
    "AEX",
    "SPGSCI",
    "NYICDX",
]
OOS_START, OOS_END = "1978-07-20", "2026-07-06"  # qs-kuuy.9's scored window (union calendar)


def _annual(credit: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    """Accrued credit per calendar year (sum of credit·Δt), only years >= 90% covered."""
    dt = year_fractions(idx)
    acc = (credit * dt).groupby(idx.year).sum(min_count=1)
    cov = credit.notna().groupby(idx.year).mean()
    return acc.where(cov >= 0.9)


def _compare(a: pd.Series, b: pd.Series) -> dict[str, Any]:
    j = pd.concat({"a": a, "b": b}, axis=1).dropna()
    if j.empty:
        return {"n_years": 0}
    d = j["a"] - j["b"]
    return {
        "n_years": len(j),
        "years": f"{int(j.index[0])}-{int(j.index[-1])}",
        "mean_a": float(j["a"].mean()),
        "mean_b": float(j["b"].mean()),
        "mean_diff": float(d.mean()),
        "mad": float(d.abs().mean()),
        "corr": float(j["a"].corr(j["b"])) if len(j) > 2 else float("nan"),
    }


def main() -> None:
    close, _traded, _audit = cross_market_close_panel(UNIVERSE, min_years=35.0)
    if close.empty:
        raise SystemExit("INDX not archived on this host — run on fornax")
    full = pd.DatetimeIndex(close.index)
    idx = full[
        (full >= pd.Timestamp(OOS_START, tz="UTC")) & (full <= pd.Timestamp(OOS_END, tz="UTC"))
    ]
    out: dict[str, Any] = {
        "index": {"start": str(idx[0].date()), "end": str(idx[-1].date()), "n_bars": len(idx)}
    }

    # --- 1. rate: DTB3 (BEY) vs the committed UST3M on their overlap; pre-1990 levels -------
    dtb3 = dtb3_short_rate(full)
    dtb3_disc = dtb3_short_rate(full, basis="discount")
    ust, ust_label = short_rate_series(full)
    measured = ust.where(full >= pd.Timestamp("1990-01-09", tz="UTC"))
    from quant.data.index_carry import irx_short_rate

    irx = irx_short_rate(full)
    ov = pd.concat({"ust": measured, "bey": dtb3, "disc": dtb3_disc, "irx": irx}, axis=1).dropna()
    pre = idx[idx < pd.Timestamp("1990-01-09", tz="UTC")]
    out["rate"] = {
        "ust3m_label": ust_label,
        "overlap_bars": len(ov),
        "ust3m_minus_dtb3_bey_bp": float((ov["ust"] - ov["bey"]).mean() * 1e4),
        "ust3m_minus_dtb3_discount_bp": float((ov["ust"] - ov["disc"]).mean() * 1e4),
        "ust3m_minus_irx_bp": float((ov["ust"] - ov["irx"]).mean() * 1e4),
        "pre1990_mean": {
            "dtb3_bey": float(dtb3.reindex(pre).mean()),
            "dtb3_discount": float(dtb3_disc.reindex(pre).mean()),
            "irx": float(irx.reindex(pre).mean()),
            "default": 0.04,
        },
        "pre1990_dtb3_coverage": float(dtb3.reindex(pre).notna().mean()),
    }

    # --- 2. per-leg credit coverage on the OOS index: podQ convention vs + history fills ----
    legacy = indx_carry_convention(UNIVERSE, idx)
    hist = indx_carry_convention(UNIVERSE, idx, history=True)
    cov: dict[str, Any] = {}
    for code in UNIVERSE:
        spec = INDX_CARRY_SPECS[code]
        if legacy.credit is None or code not in legacy.credit.columns:
            cov[code] = {"class": spec.carry_class, "note": "no credit column (class earns none)"}
            continue
        assert hist.credit is not None
        cov[code] = {
            "class": spec.carry_class,
            "index_coverage_before": float(legacy.credit[code].notna().mean()),
            "index_coverage_after": float(hist.credit[code].notna().mean()),
            "first_measured_after": str(hist.credit[code].first_valid_index()),
            "source_after": hist.sources.get(code),
        }
    out["coverage"] = cov

    # --- 3. identity / bias of each fill where it overlaps a measured source ----------------
    cmp: dict[str, Any] = {}
    hsi_tr = tr_pair_credit("HSI", "HSIDV", full)
    cmp["HSIDV_vs_EWH"] = _compare(
        _annual(hsi_tr, full), _annual(etf_distribution_yield("EWH", full), full)
    )
    refs = {
        "HongKong": ("EWH", etf_distribution_yield("EWH", full)),
        "Japan": ("EWJ", etf_distribution_yield("EWJ", full)),
        "Nethrlnd": ("EWN", etf_distribution_yield("EWN", full)),
        "Austrlia": ("AXJOA", tr_pair_credit("AXJO", "AXJOA", full)),
    }
    for country, (ref_name, ref) in refs.items():
        fr = _annual(french_country_dividend_credit(country, full), full)
        cmp[f"french:{country}_vs_{ref_name}"] = _compare(fr, _annual(ref, full))
    cmp["french:HongKong_vs_HSIDV"] = _compare(
        _annual(french_country_dividend_credit("HongKong", full), full), _annual(hsi_tr, full)
    )
    cmp["shiller_vs_SP500TR"] = _compare(
        _annual(shiller_dividend_yield(full), full),
        _annual(tr_pair_credit("GSPC", "SP500TR", full), full),
    )
    out["overlap_checks"] = cmp

    # --- 4. the fills' own level in the window they fill (annual mean) ------------------------
    lvl: dict[str, Any] = {}
    for name, s in {
        "shiller_1978_1987": shiller_dividend_yield(full),
        "french_Japan_1978_1996": french_country_dividend_credit("Japan", full),
        "french_HongKong_1982_1989": french_country_dividend_credit("HongKong", full),
        "HSIDV_1990_1996": hsi_tr,
        "french_Nethrlnd_1983_1996": french_country_dividend_credit("Nethrlnd", full),
        "french_Austrlia_1982_2000": french_country_dividend_credit("Austrlia", full),
    }.items():
        lo, hi = name.rsplit("_", 2)[-2:]
        a = _annual(s, full)
        lvl[name] = float(a.loc[int(lo) : int(hi)].mean())
    out["fill_levels"] = lvl

    print(json.dumps(out, indent=2, default=str))
    OUT.write_text(json.dumps(out, indent=2, default=str) + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
