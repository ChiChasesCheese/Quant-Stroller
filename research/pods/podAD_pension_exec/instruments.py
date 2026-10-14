"""Pod AD shared layer: the tradable instrument for every leg of podAC's book, on one USD account.

podAC (qs-2ytu.14, #748) scored its book on research legs that cannot be traded directly: total
return indices (``INDX/SP500TR``, ``INDX/TRGSPTSE``, ``INDX/GDAXI``, EWU x FX) and constant-
maturity bond total returns built from yields (FRED ``DGS10``, ``GBOND/UK5Y|CA5Y|DE5Y``). This
module maps each leg to an exchange-traded fund and turns its prices into USD engine bars.

Sources (data check, README "Data check"):

* US legs -- the fornax raw SOT, ``quant.data.raw.raw_bars("US", code)``.
* UK / CA / DE legs -- the raw SOT has NO local-venue listing (its eod zone holds only ``US``,
  ``INDX``, ``FOREX``, ``GBOND``, ``CC``) and no international futures anywhere on fornax. The
  local-venue ETFs exist only in fornax's read-only EODHD archive
  ``cn_archive_root() / "eodhd" / "eod" / <LSE|TO|XETRA>``. Reading that archive is a declared,
  opt-in deviation from the raw SOT (README), audited per instrument with ``audit_bars``.
* FX -- the raw SOT ``FOREX/USD<ccy>`` (local units per USD), as in podAC.

The column names are podAC's (``US_EQ``, ``UK_BOND``, ...), so podAC's weight panel applies
unchanged: a column is a leg, and the instrument behind it is an implementation detail.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

LEGS = ("US_EQ", "US_BOND", "UK_EQ", "UK_BOND", "CA_EQ", "CA_BOND", "DE_EQ", "DE_BOND")

#: Candidate instruments per leg, fixed before the instrument study ran (README "Instrument
#: selection"). Rule: both legs of a sleeve list on the sleeve's OWN venue (the venue whose
#: calendar drives that sleeve's signal and window), domestic, continuous daily prices from before
#: the scored window (2011-05-10). The study picks the candidate with the lowest weekly tracking
#: error to the research leg in local currency. It never looks at strategy P&L.
CANDIDATES: dict[str, list[tuple[str, str]]] = {
    "US_EQ": [("US", "SPY"), ("US", "IVV")],
    "US_BOND": [("US", "IEF"), ("US", "IEI"), ("US", "SHY"), ("US", "TLT")],
    "UK_EQ": [("LSE", "ISF"), ("LSE", "CUKX")],
    "UK_BOND": [("LSE", "IGLT"), ("LSE", "IGLS"), ("LSE", "GILS")],
    "CA_EQ": [("TO", "XIU"), ("TO", "ZCN")],
    "CA_BOND": [("TO", "XGB"), ("TO", "XBB"), ("TO", "XSB"), ("TO", "ZFM")],
    "DE_EQ": [("XETRA", "EXS1"), ("XETRA", "DBXD")],
    "DE_BOND": [
        ("XETRA", "EXHB"),
        ("XETRA", "EXHC"),
        ("XETRA", "EXHD"),
        ("XETRA", "EXHE"),
        ("XETRA", "EXX6"),
        ("XETRA", "DBXG"),
    ],
}

#: Local currency per venue and the raw FOREX series (local units per USD) that converts it.
VENUE_CCY: dict[str, tuple[str, str | None]] = {
    "US": ("USD", None),
    "LSE": ("GBP", "USDGBP"),
    "TO": ("CAD", "USDCAD"),
    "XETRA": ("EUR", "USDEUR"),
}


@dataclass(frozen=True)
class Listing:
    exchange: str
    code: str

    @property
    def name(self) -> str:
        return f"{self.exchange}/{self.code}"


def _archive_eod_dir() -> Any:
    from quant.data.cn_ashare import cn_archive_root

    return cn_archive_root() / "eodhd" / "eod"


def _from_parquet(raw: pd.DataFrame) -> pd.DataFrame:
    """The raw-zone bar contract (``quant.data.raw.raw_bars``, ``basis="adjusted"``) applied to an
    archive file of the same EODHD schema: close := adjusted_close, o/h/l scaled by the same
    per-row vendor factor, duplicates keep the last appended row."""
    out = pd.DataFrame({"ts": pd.to_datetime(raw["date"], utc=True)})
    close = pd.to_numeric(raw["close"], errors="coerce")
    adj = pd.to_numeric(raw.get("adjusted_close", raw["close"]), errors="coerce")
    scale = adj / close
    for col in ("open", "high", "low"):
        out[col] = pd.to_numeric(raw[col], errors="coerce") * scale
    out["close"] = adj
    out["volume"] = pd.to_numeric(raw["volume"], errors="coerce").astype("float64")
    out = out.dropna(subset=["close"]).drop_duplicates(subset=["ts"], keep="last")
    return out.sort_values("ts").reset_index(drop=True)


def load_listing(lst: Listing) -> pd.DataFrame:
    """Adjusted (total-return) daily bars in the listing's quote units, weekends dropped."""
    if lst.exchange == "US":
        from quant.data.raw import raw_bars

        b = raw_bars("US", lst.code, basis="adjusted")
    else:
        fp = _archive_eod_dir() / lst.exchange / f"{lst.code}.parquet"
        if not fp.is_file():
            raise FileNotFoundError(f"{lst.name} not in the fornax EODHD archive")
        b = _from_parquet(pd.read_parquet(fp))
    if b.empty:
        raise FileNotFoundError(f"{lst.name} empty / not archived")
    b = b[pd.DatetimeIndex(b["ts"]).dayofweek < 5]
    return b[b["close"] > 0].reset_index(drop=True)


def fx_local_per_usd(series: str) -> pd.Series:
    from quant.data.raw import raw_bars

    fx = raw_bars("FOREX", series, basis="raw").set_index("ts")["close"].astype(float)
    fx = fx[(fx.index.dayofweek < 5) & (fx > 0)]
    fx.index = pd.DatetimeIndex(fx.index).tz_convert(None).normalize()
    return fx[~fx.index.duplicated(keep="last")]


def pence_divisor(b: pd.DataFrame, exchange: str) -> float:
    """LSE quotes some lines in GBX (pence). A UK ETF trading above 200 in its quote unit is in
    pence (no UK ETF in the candidate list trades above GBP 200); /100 gives GBP. Only the share
    price level (lot granularity) depends on this; returns do not."""
    if exchange != "LSE":
        return 1.0
    return 100.0 if float(np.nanmedian(b["close"].to_numpy())) > 200.0 else 1.0


def to_usd_bars(
    b: pd.DataFrame, exchange: str, fx: dict[str, pd.Series] | None = None
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Listing bars -> USD engine bars on the listing's own dates (``ts`` UTC midnight).

    OHLC are divided by the venue FX (local per USD) carried to the listing's date (the last
    FX print at or before it). The account holds both legs of a sleeve in the same local
    currency, so the sleeve is FX-neutral to first order; the FX path only enters the P&L
    through the (small) residual of a long/short pair. Volume is kept in shares."""
    ccy, series = VENUE_CCY[exchange]
    out = b.copy()
    div = pence_divisor(b, exchange)
    info: dict[str, Any] = {"ccy": ccy, "pence_divisor": div}
    for col in ("open", "high", "low", "close"):
        out[col] = out[col] / div
    if series is not None:
        f = (fx or {}).get(series)
        if f is None:
            f = fx_local_per_usd(series)
        d = pd.DatetimeIndex(out["ts"]).tz_convert(None).normalize()
        on = f.reindex(f.index.union(d)).ffill().reindex(d).to_numpy()
        for col in ("open", "high", "low", "close"):
            out[col] = out[col].to_numpy() / on
        info["fx"] = series
        info["fx_missing_rows"] = int(np.isnan(on).sum())
    out = out.dropna(subset=["close"]).reset_index(drop=True)
    return out, info


def abdi_ranaldo_spread_bps(b: pd.DataFrame) -> float:
    """Abdi-Ranaldo (2017) close/high/low full-sample spread estimate
    ``sqrt(max(0, mean 4(c_t - eta_t)(c_t - eta_t+1)))`` in bps (quoted round-trip spread; the
    one-way cost is half). Report-only cost realism for thin listings: EODHD high/low on thin
    ETFs are noisy, so this is an order of magnitude, not a quote."""
    c = np.log(b["close"].to_numpy(dtype=float))
    eta = 0.5 * (np.log(b["high"].to_numpy(dtype=float)) + np.log(b["low"].to_numpy(dtype=float)))
    s2 = 4.0 * (c[1:-1] - eta[1:-1]) * (c[1:-1] - eta[2:])
    s2 = s2[np.isfinite(s2)]
    return float(np.sqrt(max(float(s2.mean()), 0.0)) * 1e4) if len(s2) else float("nan")
