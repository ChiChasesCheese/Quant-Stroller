"""Long-history carry inputs from the raw zone — the ``fred`` / ``french`` / ``shiller`` backends.

Same contract as :mod:`quant.data.raw` (EODHD) and :mod:`quant.data.raw_ib`: the raw is
vendor-verbatim under ``<root>/raw/<vendor>/`` (written by ``scripts/carry_raw_archive.py``,
append-only, every file's sha256 in ``<vendor>/manifest.jsonl``); the series below are derived
on read. Off-host (no raw root) every reader returns an all-``NaN`` series on the caller's
index — the carry convention then books that credit as unmeasured, never as an imputed number.

What each vendor fills, and why it is the right object (qs-2ytu.7):

* ``fred/DTB3.csv`` — the 3-month T-bill secondary-market rate, 1954->. FRED quotes it on a
  **discount** basis; the committed ``UST3M`` series it is spliced in front of is on a
  bond-equivalent basis. Measured over their 9033-day 1990-2026 overlap, ``UST3M - DTB3`` is
  +5.5bp on average and grows with the rate level (+0.4bp below 2%, +13.9bp above 5%) exactly as
  the discount->BEY formula predicts, while ``UST3M - BEY(DTB3)`` is -1.4bp flat across levels.
  So :func:`dtb3_short_rate` returns ``BEY = 365·d / (360 - 91·d)`` by default: splicing the raw
  discount yield would understate 1978-1989 financing by ~35bp/yr (BEY mean 9.24% vs 8.89%).
  ``INDX/IRX`` — the splice used before this backend existed — is also a discount yield.
* ``french/F-F_International_Countries{,_Wout_Div}.zip`` — Kenneth French's value-weighted
  country market portfolios in **local currency**, monthly, 1975->, with and without dividends.
  ``with - without`` is that country's realized monthly dividend return: the same ``TR - price``
  object :func:`quant.data.index_carry.tr_pair_credit` measures per bar, on a broad country
  portfolio instead of the exact index (a sibling, not the index itself — the ledger says so).
* ``shiller/ie_data.xls`` — Robert Shiller's S&P Composite monthly price ``P`` and (12-month,
  annual-rate) dividend ``D``; ``D / P`` is the S&P 500's own dividend yield, 1871->. Reading the
  ``.xls`` needs ``xlrd`` (present in the fornax ``zc`` env, where the raw zone lives); without it
  the reader degrades to ``NaN`` like any other missing source.

Credits are realized P&L components, not signals: month ``m``'s dividend return is credited over
month ``m``'s bars, the same contemporaneous convention as the per-bar TR-sibling credit.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd

from quant.core.financing import year_fractions
from quant.data.raw import raw_root

_FRENCH_WITH = "F-F_International_Countries.zip"
_FRENCH_WITHOUT = "F-F_International_Countries_Wout_Div.zip"
#: The block header French uses for the local-currency, all-firms monthly returns.
_FRENCH_BLOCK = ("Local", "Returns", "Not Reqd")
_FRENCH_MISSING = (-99.99, -999.0)
#: A monthly with-minus-without gap beyond this is a file error, not a dividend.
_MAX_MONTHLY_DIVIDEND = 0.05
_DAYS_PER_YEAR = 365.25


def carry_raw_dir(vendor: str, root: Path | str | None = None) -> Path:
    """``<raw root>/raw/<vendor>``."""
    return raw_root(root) / "raw" / vendor


def _nan(index: pd.DatetimeIndex) -> pd.Series:
    return pd.Series(np.nan, index=index, dtype=float)


def _month_key(index: pd.DatetimeIndex) -> pd.PeriodIndex:
    naive = index.tz_convert(None) if index.tz is not None else index
    return naive.to_period("M")


def _monthly_to_bars(monthly: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Map a ``Period[M]``-indexed series onto ``index`` by calendar month (``NaN`` elsewhere)."""
    if monthly.empty or len(index) == 0:
        return _nan(index)
    vals = monthly.reindex(_month_key(index))
    return pd.Series(vals.to_numpy(dtype=float), index=index, dtype=float)


# --- FRED -----------------------------------------------------------------------------------


def discount_to_bond_equivalent(d: pd.Series, days: int = 91) -> pd.Series:
    """T-bill discount yield -> bond-equivalent yield (decimals): ``365·d / (360 - days·d)``."""
    return (365.0 * d / (360.0 - days * d)).astype(float)


def dtb3_short_rate(
    index: pd.DatetimeIndex,
    *,
    basis: Literal["bond_equivalent", "discount"] = "bond_equivalent",
    root: Path | str | None = None,
) -> pd.Series:
    """FRED ``DTB3`` as an annual decimal, as-of ``index`` (``NaN`` before 1954 / off-host).

    ``basis="bond_equivalent"`` (default) matches the committed ``UST3M`` convention — see the
    module docstring for the overlap measurement that fixes this choice.
    """
    path = carry_raw_dir("fred", root) / "DTB3.csv"
    if not path.is_file() or len(index) == 0:
        return _nan(index)
    from quant.data.macro.sources.fred_csv_src import parse_fred_csv

    frame = parse_fred_csv(path.read_text(errors="replace"), "DTB3")
    if frame.empty:
        return _nan(index)
    d = frame.set_index("date")["value"].astype(float) / 100.0
    d = d[~d.index.duplicated(keep="last")].sort_index()
    rate = discount_to_bond_equivalent(d) if basis == "bond_equivalent" else d
    return rate.reindex(index.union(rate.index)).ffill().reindex(index).astype(float)


def fred_daily(series_id: str, *, root: Path | str | None = None) -> pd.Series:
    """``raw/fred/<series_id>.csv`` as a UTC-dated float series in FRED's units (empty off-host).

    FRED's ``.`` missing prints are dropped, never zero-filled; a duplicated date keeps the last
    row (the archive's append order)."""
    path = carry_raw_dir("fred", root) / f"{series_id}.csv"
    if not path.is_file():
        return pd.Series(dtype=float)
    from quant.data.macro.sources.fred_csv_src import parse_fred_csv

    frame = parse_fred_csv(path.read_text(errors="replace"), series_id)
    if frame.empty:
        return pd.Series(dtype=float)
    s = frame.set_index("date")["value"].astype(float)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.name = series_id
    return s


_AUCTIONS_FILE = "auctions_query_notes_bonds.csv"
_AUCTIONS_PAGE_CAP = 10_000
_AUCTION_DATES = ("announcemt_date", "auction_date", "issue_date", "maturity_date")
_AUCTION_FLAGS = ("reopening", "inflation_index_security", "floating_rate")
_AUCTION_OPTIONAL_DATES = ("first_int_payment_date",)
_AUCTION_OPTIONAL_NUMS = ("int_rate", "currently_outstanding", "est_pub_held_mat_by_type_amt")


def treasury_auctions(*, root: Path | str | None = None) -> pd.DataFrame:
    """``raw/fiscaldata/auctions_query_notes_bonds.csv`` as a typed event table (qs-2ytu.27).

    One row per Treasury note/bond auction (Fiscal Data ``auctions_query``, 1979->). Columns:
    ``cusip``, ``security_type``, ``security_term``, ``original_security_term`` (falls back to
    ``security_term`` when the vendor leaves it blank), the four dates ``announcemt_date`` /
    ``auction_date`` / ``issue_date`` / ``maturity_date`` (UTC midnight), ``offering_amt`` and
    ``total_accepted`` (USD, float), and the booleans ``reopening`` /
    ``inflation_index_security`` / ``floating_rate``. Sorted by ``auction_date``; empty off-host.

    Cash-flow fields (qs-2ytu.29): ``int_rate`` (annual coupon, percent), the vendor anchors
    ``currently_outstanding`` (a reopened CUSIP's amount outstanding before the reopening) and
    ``est_pub_held_mat_by_type_amt`` (publicly held amount maturing on the issue date), both
    USD, and ``first_int_payment_date`` (UTC midnight). They are optional in the file: a column
    the archive lacks comes back all-missing rather than failing the read.

    The archive is a single API page; a file holding the full page cap was truncated by the
    vendor and is refused rather than read as complete.
    """
    path = carry_raw_dir("fiscaldata", root) / _AUCTIONS_FILE
    if not path.is_file():
        return pd.DataFrame()
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    if len(raw) >= _AUCTIONS_PAGE_CAP:
        raise ValueError(f"{path} holds {len(raw)} rows = the API page cap: truncated archive")
    out = pd.DataFrame({"cusip": raw["cusip"], "security_type": raw["security_type"]})
    out["security_term"] = raw["security_term"]
    orig = raw["original_security_term"].where(
        ~raw["original_security_term"].isin(["", "null"]), raw["security_term"]
    )
    out["original_security_term"] = orig
    for col in _AUCTION_DATES:
        out[col] = pd.to_datetime(raw[col].replace({"null": None, "": None}), utc=True)
    for col in _AUCTION_OPTIONAL_DATES:
        vals = raw[col] if col in raw else pd.Series("", index=raw.index)
        out[col] = pd.to_datetime(vals.replace({"null": None, "": None}), utc=True)
    for col in ("offering_amt", "total_accepted", *_AUCTION_OPTIONAL_NUMS):
        vals = raw[col] if col in raw else pd.Series("", index=raw.index)
        out[col] = pd.to_numeric(vals.replace({"null": None, "": None}), errors="coerce").astype(
            float
        )
    for col in _AUCTION_FLAGS:
        out[col] = raw[col].str.strip().str.lower().eq("yes")
    return out.sort_values("auction_date", kind="stable").reset_index(drop=True)


def par_bond_price(
    yield_dec: pd.Series | np.ndarray,
    coupon_dec: pd.Series | np.ndarray,
    maturity_years: float,
    freq: int = 2,
) -> np.ndarray:
    """Clean price (per 1 face) of a ``maturity_years`` bullet bond paying ``coupon_dec`` at ``freq``
    a year, priced at ``yield_dec`` (both annual decimals, same compounding)."""
    y = np.asarray(yield_dec, dtype=float) / freq
    c = np.asarray(coupon_dec, dtype=float) / freq
    n = maturity_years * freq
    disc = (1.0 + y) ** (-n)
    small = np.abs(y) < 1e-9
    annuity = np.where(small, n, (1.0 - disc) / np.where(small, 1.0, y))
    return np.asarray(c * annuity + disc, dtype=float)


def cmt_total_return(
    yield_pct: pd.Series, *, maturity_years: float = 10.0, freq: int = 2
) -> pd.Series:
    """Daily total return of a constant-maturity par bond rebuilt from its yield (qs-2ytu.5).

    The standard CMT-index construction: at each print ``t-1`` buy the par bond (coupon =
    ``y[t-1]``, maturity ``maturity_years``); at ``t`` reprice it at ``y[t]`` (same maturity — the
    one-day roll-down is ignored) and add the coupon accrued over the ACT/365.25 gap. An
    unchanged yield therefore earns exactly its carry; a yield fall earns ``≈ duration x Δy``.
    ``yield_pct`` is in percent (FRED units), indexed by its own print dates; the first print
    returns ``NaN``.
    """
    y = yield_pct.dropna().astype(float).sort_index() / 100.0
    if len(y) < 2:
        return pd.Series(np.nan, index=y.index, dtype=float)
    prev = y.shift(1)
    price = par_bond_price(y.to_numpy(), prev.to_numpy(), maturity_years, freq)
    dt = year_fractions(pd.DatetimeIndex(y.index)).to_numpy()
    ret = price - 1.0 + prev.to_numpy() * dt
    out = pd.Series(ret, index=y.index, dtype=float)
    out.iloc[0] = np.nan
    return out


# --- Kenneth French international country portfolios ----------------------------------------


def parse_french_country_market(text: str) -> pd.Series:
    """The local-currency value-weighted ``Mkt`` monthly return (decimal) from one ``.Dat`` file.

    French's country files stack several blocks (dollar / local x all-firms / all-4-items-required
    x monthly / annual); this reads the first ``Value-Weight Local Returns ... Not Reqd`` block —
    the monthly one — up to its first non-``YYYYMM`` row. ``-99.99`` is French's missing marker.
    """
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if all(tok in ln for tok in _FRENCH_BLOCK)), None)
    if start is None:
        return pd.Series(dtype=float)
    out: dict[pd.Period, float] = {}
    for ln in lines[start + 1 :]:
        parts = ln.split()
        if not parts:
            if out:
                break
            continue
        if not (len(parts[0]) == 6 and parts[0].isdigit()):
            if out:
                break
            continue  # the two column-header lines under the block title
        try:
            val = float(parts[1])
        except (IndexError, ValueError):
            continue
        if val in _FRENCH_MISSING:
            continue
        out[pd.Period(f"{parts[0][:4]}-{parts[0][4:]}", freq="M")] = val / 100.0
    s = pd.Series(out, dtype=float)
    return s.sort_index() if len(s) else s


def _read_dat(zip_path: Path, country: str) -> str | None:
    if not zip_path.is_file():
        return None
    with zipfile.ZipFile(zip_path) as zf:
        name = next((n for n in zf.namelist() if Path(n).stem.lower() == country.lower()), None)
        if name is None:
            return None
        return zf.read(name).decode("latin-1")


def french_country_dividend_return(country: str, *, root: Path | str | None = None) -> pd.Series:
    """Monthly dividend return (decimal, ``Period[M]`` index) = with-div minus without-div ``Mkt``.

    ``country`` is French's file stem (``Japan``, ``HongKong``, ``Austrlia``, ``Nethrlnd``, ...).
    Empty when the archive or the country is absent. A gap outside ``[0, 5%]`` in one month is a
    file error and is dropped, not credited.
    """
    base = carry_raw_dir("french", root)
    with_txt = _read_dat(base / _FRENCH_WITH, country)
    wout_txt = _read_dat(base / _FRENCH_WITHOUT, country)
    if with_txt is None or wout_txt is None:
        return pd.Series(dtype=float)
    w, x = parse_french_country_market(with_txt), parse_french_country_market(wout_txt)
    gap = (w - x).dropna()
    # both legs are printed to 0.01%, so a no-dividend month can read -0.01%: that is rounding,
    # clip it to zero; anything clearly negative or huge is a mismatch between the two files
    gap = gap.where((gap >= -0.0002) & (gap <= _MAX_MONTHLY_DIVIDEND)).dropna().clip(lower=0.0)
    return gap.astype(float)


def french_country_dividend_credit(
    country: str, index: pd.DatetimeIndex, *, root: Path | str | None = None
) -> pd.Series:
    """Annual credit on ``index``: month ``m``'s dividend return over month ``m``'s length.

    Charged back at ``credit·Δt`` (ACT/365.25) across month ``m``'s bars it returns that month's
    dividend return, up to the bar that straddles the month boundary.
    """
    monthly = french_country_dividend_return(country, root=root)
    if monthly.empty:
        return _nan(index)
    month_years = pd.Series(
        [p.days_in_month / _DAYS_PER_YEAR for p in monthly.index], index=monthly.index
    )
    return _monthly_to_bars(monthly / month_years, index)


# --- Shiller --------------------------------------------------------------------------------


def parse_shiller_data(frame: pd.DataFrame) -> pd.DataFrame:
    """Shiller's ``Data`` sheet (read with ``header=None``) -> ``Period[M]``-indexed ``P``, ``D``.

    The sheet's header row is the one whose first cell is ``Date``; dates are ``YYYY.MM`` floats
    in which October prints as ``YYYY.1`` — so the month is ``round((x - year) * 100)``.
    """
    first = frame.iloc[:, 0]
    hdr = next((i for i, v in first.items() if str(v).strip() == "Date"), None)
    if hdr is None:
        return pd.DataFrame(columns=["P", "D"], dtype=float)
    body = frame.loc[hdr + 1 :, [0, 1, 2]].copy()
    body.columns = ["date", "P", "D"]
    body = body.apply(pd.to_numeric, errors="coerce").dropna(subset=["date"])
    year = np.floor(body["date"].to_numpy(dtype=float)).astype(int)
    month = np.rint((body["date"].to_numpy(dtype=float) - year) * 100).astype(int)
    ok = (month >= 1) & (month <= 12)
    idx = pd.PeriodIndex(
        [pd.Period(year=y, month=m, freq="M") for y, m in zip(year[ok], month[ok], strict=True)]
    )
    out = pd.DataFrame(
        {"P": body["P"].to_numpy(dtype=float)[ok], "D": body["D"].to_numpy(dtype=float)[ok]},
        index=idx,
    )
    return out[~out.index.duplicated(keep="last")].sort_index()


def shiller_dividend_yield(index: pd.DatetimeIndex, *, root: Path | str | None = None) -> pd.Series:
    """S&P Composite ``D / P`` (annual decimal) on ``index`` by calendar month; ``NaN`` off-host."""
    path = carry_raw_dir("shiller", root) / "ie_data.xls"
    if not path.is_file() or len(index) == 0:
        return _nan(index)
    try:
        sheet = pd.read_excel(io.BytesIO(path.read_bytes()), sheet_name="Data", header=None)
    except Exception:  # no xlrd on this host, or an unreadable file: unmeasured, not imputed
        return _nan(index)
    data = parse_shiller_data(sheet)
    dy = (data["D"] / data["P"]).where((data["P"] > 0) & (data["D"] >= 0)).dropna()
    return _monthly_to_bars(dy.astype(float), index)
