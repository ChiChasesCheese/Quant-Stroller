"""Forward "where does money flow" targets — tradeable proxies, horizon h trading days.

A target at row ``t`` is the outcome over ``(t, t+h]``: a model trained on rows ≤ T must not
see rows whose outcome window ends after T — the trainer purges the last ``h`` rows.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TARGET_IDS: list[str] = ["SPX", "EEM", "BTC", "UST10Y", "DXY", "HYG", "LQD"]

TARGET_NAMES: dict[str, str] = {
    "spx": "US equity (SPX) forward return",
    "em_vs_us": "EEM minus SPX forward return (EM vs US flow)",
    "btc_vs_spx": "BTC minus SPX forward return (crypto vs equity flow)",
    "ust10y_chg": "10y yield change, pp (bond flow; + = out of bonds)",
    "dxy": "Dollar index forward return",
    "credit": "HYG minus LQD forward return (risk appetite)",
    "spx_fwd_rv": "SPX forward realized vol, annualized (the known macro law)",
}


def _fwd_log(p: pd.Series, h: int) -> pd.Series:
    lp = np.log(p.replace(0.0, np.nan))
    return lp.shift(-h) - lp


def build_targets(
    levels: pd.DataFrame, dates: pd.DatetimeIndex, *, horizon: int = 21
) -> pd.DataFrame:
    """``dates x target`` frame of forward outcomes (NaN in the last ``horizon`` rows)."""
    p = levels.reindex(levels.index.union(dates)).sort_index().ffill().reindex(dates)

    def col(name: str) -> pd.Series:
        return p[name] if name in p.columns else pd.Series(np.nan, index=dates, dtype=float)

    spx = _fwd_log(col("SPX"), horizon)
    out = pd.DataFrame(index=dates)
    out["spx"] = spx
    out["em_vs_us"] = _fwd_log(col("EEM"), horizon) - spx
    out["btc_vs_spx"] = _fwd_log(col("BTC"), horizon) - spx
    out["ust10y_chg"] = col("UST10Y").shift(-horizon) - col("UST10Y")
    out["dxy"] = _fwd_log(col("DXY"), horizon)
    out["credit"] = _fwd_log(col("HYG"), horizon) - _fwd_log(col("LQD"), horizon)
    r = np.log(col("SPX")).diff()
    out["spx_fwd_rv"] = r.rolling(horizon).std(ddof=0).shift(-horizon) * np.sqrt(252.0)
    return out.astype(float)
