"""fornax cross-asset panel loaders (raw->panel): wire the raw-only asset classes under
~/dataset into clean, aligned (dates x names) panels that can be fed to the pipeline.

Covers: China futures (continuous + term-structure carry + member-position rankings), China
options (ATM IV backed out via Black-Scholes), commodity spot, global equities (12 countries,
npz), FX, crypto. China A-shares / US equities already have cn_panel / quant.data.raw and are
not handled here.

**The three npz-backed universes (global equities / FX / crypto) are the vendor's
currently-listed snapshot, not a PIT list.** Delisted names are absent from ``pairs.txt``, so
survivorship bias enters any cross-sectional result. Each loader's docstring records its own
measured status (only ``stock_data/us`` has been measured); see also ``NpzMatrixSource``
(qs-5kkj / qs-e1nu.17).

Each loader returns dict[str, DataFrame] with at least close; volume/oi/carry/iv where available.
Reads ``$FORNAX_DATASET`` (default ``~/dataset``, vendor data is read-only) and never writes.
**fornax-gated**: with no data locally the loaders raise FileNotFoundError; they only run on
fornax (or a machine with ``~/dataset`` mounted). China A-shares / US equities already have
``cn_panel`` / ``quant.data.raw`` and are not handled here. To run::

    scripts/fornax 'uv run python -m quant.data.crossasset'   # six-asset self-check
"""

from __future__ import annotations

import glob
import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.cn_ashare import cn_archive_root

__all__ = [
    "CN_FUTURES_RECODES",
    "CN_FUTURES_SYNTHETIC_SUFFIXES",
    "cn_futures_continuous",
    "cn_futures_contracts",
    "cn_futures_member_positions",
    "cn_futures_panel",
    "cn_options_iv_panel",
    "commodities_panel",
    "crypto_panel",
    "fx_panel",
    "global_equity_panel",
]


def _npz_panel(path: str, pairs_file: str, ts_file: str) -> pd.DataFrame:
    """Generic npz (coins/tickers x dates, or transposed) -> (dates x names) close panel.

    Shared seam of the three npz loaders. ``names`` come straight from ``pairs_file``, i.e. the
    vendor's **currently-listed snapshot**, not a PIT list. NaN is kept rather than
    forward-filled; that is a **fill rule, not coverage**. For the warning and the
    measurements see the callers (:func:`global_equity_panel` / :func:`fx_panel` /
    :func:`crypto_panel`) and
    :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource` (qs-5kkj / qs-e1nu.17).
    """
    arr = np.load(path, allow_pickle=True)["data"]
    names = [x.strip() for x in Path(pairs_file).read_text().splitlines() if x.strip()]
    ts = np.load(ts_file, allow_pickle=True)
    dates = (
        pd.to_datetime(ts, unit="s", utc=True)
        if np.issubdtype(ts.dtype, np.number)
        else pd.to_datetime(ts, utc=True)
    )
    # Orientation-adaptive: whichever axis equals len(dates) is treated as rows
    if arr.shape[0] == len(dates):
        df = pd.DataFrame(arr, index=dates, columns=names[: arr.shape[1]])
    else:
        df = pd.DataFrame(arr.T, index=dates, columns=names[: arr.shape[0]])
    return df.sort_index().where(lambda x: x > 0)


# ---------------- China futures ----------------
def _truncate_at_discontinuity(panel: pd.DataFrame, *, max_abs_return: float = 1.0) -> pd.DataFrame:
    """Quote-regime cleanup: set history before any single-day |ret|>max_abs_return break to NaN
    (keep only the segment after the last break).

    A >100% single-day jump in a continuous contract is not a market move but a **change of
    quoting unit** (real case: FB fibreboard, 2019-12-03, 96.5 -> 1412.58, DCE changed the
    trading unit). Before and after are two different price series; a plain pct_change would
    produce an impossible return and break the data_quality gate. Principle: a "continuous"
    series with a unit break is two series, and only the segment under the current quoting
    regime is usable."""
    rets = panel.pct_change(fill_method=None)
    out = panel.copy()
    for col in panel.columns:
        bad = rets.index[rets[col].abs() > max_abs_return]
        if len(bad):
            out.loc[out.index < bad[-1], col] = float("nan")
    return out


def cn_futures_continuous(code: str, *, since: str | None = None) -> pd.Series:
    """Close of a single continuous contract (tz-aware UTC), from the contract start (or
    ``since``), including roll yield and basis/discount.

    The data layer owns raw access (``~/dataset/cn_futures/continuous/<code>.parquet``, vendor
    data is read-only); research/hedging code calls this function instead of opening vendor
    files directly (layer discipline). ``code`` = front-month continuous code, e.g.
    ``IF8888.CCFX`` (CSI 300, from 2010-04) / ``IC8888.CCFX`` (CSI 500) / ``IM8888.CCFX``
    (CSI 1000). History before a unit-change break is set to NaN (see
    :func:`_truncate_at_discontinuity`). Raises ``FileNotFoundError`` when there is no data
    locally (fornax-gated)."""
    fp = f"{cn_archive_root()}/cn_futures/continuous/{code}.parquet"
    if not os.path.exists(fp):
        raise FileNotFoundError(f"continuous futures not found (fornax-only): {fp}")
    s = pd.read_parquet(fp, columns=["date", "close"]).set_index("date")["close"]
    s = s[s > 0]
    idx = pd.to_datetime(s.index)
    s.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    s = s.sort_index()
    if since is not None:
        s = s.loc[s.index >= pd.Timestamp(since, tz="UTC")]
    cleaned = _truncate_at_discontinuity(s.to_frame(code))[code]
    return cleaned.rename(code)


#: **Non-contract** suffixes in jqdata contract codes: 8888 = front-month splice (the roll gap
#: counts as return), 9999 = index, 0000 = second front. They sit in both ``continuous/`` and
#: ``daily/`` (podT measured 190 files); per-contract reads must exclude them (podR run 1 was
#: voided because the glob swallowed IC9999).
CN_FUTURES_SYNTHETIC_SUFFIXES = ("8888", "9999", "0000")

#: Exchange re-codes of the **same underlying** (old variety -> new variety). Term structure /
#: carry must be chained along the lineage, otherwise methanol, rapeseed oil, strong wheat,
#: common wheat, early indica rice and thermal coal lose their pre-recode history (podT trap 6).
CN_FUTURES_RECODES: dict[str, str] = {
    "ME": "MA",  # ZCE methanol
    "TC": "ZC",  # ZCE thermal coal
    "WS": "WH",  # ZCE strong wheat
    "WT": "PM",  # ZCE hard wheat -> common wheat
    "ER": "RI",  # ZCE early indica rice
    "RO": "OI",  # ZCE rapeseed oil
}

_CN_FUT_CODE = re.compile(r"^([A-Za-z]+)(\d{3,4})\.([A-Z]+)$")
_CN_FUT_COLUMNS = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "money",
    "open_interest",
    "high_limit",
    "low_limit",
    "pre_close",
)


def _cn_fut_parse(code: str) -> tuple[str, str] | None:
    """``CU0805.XSGE`` -> ``("CU", "XSGE")``; vendor splice/index series -> ``None``."""
    m = _CN_FUT_CODE.match(code)
    if m is None or m.group(2) in CN_FUTURES_SYNTHETIC_SUFFIXES:
        return None
    return m.group(1).upper(), m.group(3)


def cn_futures_contracts(
    varieties: Iterable[str] | None = None,
    *,
    include_financial: bool = False,
) -> pd.DataFrame:
    """**Per-contract** daily bars (``cn_futures/daily/<CODE>.parquet``), from 2005-01-04, long
    format.

    The single entry point for term-structure / carry / roll research; do not derive curves from
    the ``8888`` front-month splice or hand-rolled globs any more. Returned columns: ``date``
    (UTC), ``code``, ``variety``, ``lineage`` (re-codes chained, see
    :data:`CN_FUTURES_RECODES`), ``exch``, ``expiry`` (last trading day from meta, NaT if
    missing), OHLCV + ``money`` / ``open_interest`` / ``high_limit`` / ``low_limit`` /
    ``pre_close``, and ``settle``. The archive semantics (podT, measured in qs-2ytu.6) are all
    handled here once:

    * **NaN padding**: every file is padded to the full calendar from 2005-01-04 to the freeze
      date; only rows with non-null ``close`` are kept.
    * **No settle column**: jqdata futures ``pre_close`` is the **previous settlement price**,
      so ``settle(t) = pre_close(t+1)`` (the next trading row of the same contract); NaN on the
      contract's last day.
    * **Zero-volume rows are not prices**: on ``volume == 0`` rows OHLC is a placeholder
      (``open=high=low=previous settle``). This function **keeps** them (open interest /
      settlement are still meaningful); callers building curves must mask
      ``volume > 0 & open_interest > 0`` themselves.
    * **Price-limit fields are dirty before 2016** (ZCE placeholder 1.07e9, SHFE band not
      centred on pre_close): returned as-is; callers judging limit-locks should rebuild the band
      from ``pre_close``.
    * 8888/9999/0000 series are always dropped; CFFEX (CCFX) is dropped when
      ``include_financial=False``.

    ``varieties``: read only these variety codes (either the **original** code or the lineage,
    e.g. ``{"MA"}`` also pulls in ``ME``). fornax-gated: raises ``FileNotFoundError`` when the
    archive is missing locally.
    """
    root = cn_archive_root() / "cn_futures"
    daily = root / "daily"
    if not daily.exists():
        raise FileNotFoundError(f"per-contract futures not found (fornax-only): {daily}")
    wanted = None if varieties is None else {str(v).upper() for v in varieties}
    expiry = pd.Series(dtype="datetime64[ns]")
    meta_fp = root / "meta" / "securities.parquet"
    if meta_fp.exists():
        meta = pd.read_parquet(meta_fp)
        if {"code", "end_date"}.issubset(meta.columns):
            expiry = pd.Series(
                pd.to_datetime(meta["end_date"], errors="coerce").to_numpy(),
                index=meta["code"].astype(str).to_numpy(),
            )
            expiry = expiry[~expiry.index.duplicated(keep="last")]
    frames: list[pd.DataFrame] = []
    for fp in sorted(daily.glob("*.parquet")):
        code = fp.name.removesuffix(".parquet")
        parsed = _cn_fut_parse(code)
        if parsed is None:
            continue
        var, exch = parsed
        if exch == "CCFX" and not include_financial:
            continue
        lineage = CN_FUTURES_RECODES.get(var, var)
        if wanted is not None and var not in wanted and lineage not in wanted:
            continue
        d = pd.read_parquet(fp)
        if d.empty or "close" not in d.columns or "date" not in d.columns:
            continue
        d = d.loc[d["close"].notna()]
        if d.empty:
            continue
        out = pd.DataFrame({"date": pd.to_datetime(d["date"], utc=True)})
        for col in _CN_FUT_COLUMNS:
            out[col] = (
                pd.to_numeric(d[col], errors="coerce").to_numpy() if col in d.columns else np.nan
            )
        out = out.sort_values("date").drop_duplicates("date", keep="last")
        out["settle"] = out["pre_close"].shift(-1)
        out.insert(1, "code", code)
        out.insert(2, "variety", var)
        out.insert(3, "lineage", lineage)
        out.insert(4, "exch", exch)
        exp = expiry.get(code, pd.NaT)
        out.insert(5, "expiry", pd.Timestamp(exp) if pd.notna(exp) else pd.NaT)
        frames.append(out)
    if not frames:
        return pd.DataFrame(
            columns=[
                "date",
                "code",
                "variety",
                "lineage",
                "exch",
                "expiry",
                *_CN_FUT_COLUMNS,
                "settle",
            ]
        )
    return pd.concat(frames, ignore_index=True)


def cn_futures_panel(*, min_hist: int = 500, since: str | None = None) -> dict[str, pd.DataFrame]:
    """Continuous contracts: front (8888) close/volume/oi + term carry ((index 9999 - front)/front).

    ``since=None`` (default) = full archive, from 2005-01-04. The old default ``"2016-01-01"``
    made readers mistake the archive for "2016->2026, 10.5y" (qs-2ytu.2 was wrongly judged once
    because of it); pass it explicitly to reproduce the old window. 8888 is a **spliced**
    series whose roll gaps flow into returns; use :func:`cn_futures_contracts` for term-structure
    / carry research.
    """
    root = f"{cn_archive_root()}/cn_futures/continuous"
    fronts, vols, ois, idxs = {}, {}, {}, {}
    for f in sorted(glob.glob(f"{root}/*8888*.parquet")):
        prod = os.path.basename(f).split("8888")[0]
        d = pd.read_parquet(f, columns=["date", "close", "volume", "open_interest"])
        d["date"] = pd.to_datetime(d["date"], utc=True)
        d = d.set_index("date")
        if d["close"].notna().sum() > min_hist and d["volume"].tail(250).mean() > 1000:
            fronts[prod], vols[prod], ois[prod] = d["close"], d["volume"], d["open_interest"]
    for f in sorted(glob.glob(f"{root}/*9999*.parquet")):
        prod = os.path.basename(f).split("9999")[0]
        if prod in fronts:
            d = pd.read_parquet(f, columns=["date", "close"])
            d["date"] = pd.to_datetime(d["date"], utc=True)
            idxs[prod] = d.set_index("date")["close"]
    close = pd.DataFrame(fronts).sort_index()
    n_full = len(close)  # coverage floor is measured on the full archive, window or not
    if since is not None:
        close = close.loc[close.index >= pd.Timestamp(since, tz="UTC")]
    close = close.dropna(thresh=int(0.3 * n_full), axis=1)
    close = _truncate_at_discontinuity(close)

    def g(src: dict[str, pd.Series]) -> pd.DataFrame:
        return pd.DataFrame(src).reindex(index=close.index, columns=close.columns)

    idxp = g(idxs)
    valid = close.notna()
    return {
        "close": close,
        "volume": g(vols).where(valid),
        "open_interest": g(ois).where(valid),
        # contango>0 (index/far-month average above front); the classic carry premium = long
        # the negative side (backwardation)
        "carry": ((idxp - close) / close).where(valid),
    }


def cn_futures_member_positions(*, since: str | None = None) -> pd.DataFrame:
    """Exchange-published daily **member position rankings**, aggregated into a (date x variety)
    net-position ratio.

    Per variety per day: ``(listed members' long positions - listed members' short positions) /
    listed members' total positions``, roughly in [-1, 1]. Only the two **directional** ranking
    tables are used (long-open-interest / short-open-interest); the volume ranking carries no
    direction and including it would dilute the net into noise.

    This layer had no loader before, so research scripts had to glob ``~/dataset`` directly,
    which is exactly what ``tests/data/test_layer_discipline`` forbids. It is added here instead
    of whitelisting scripts because ``member_rank`` is a **real data layer** (21.5 years, 2M rows
    a year), not one experiment's private way of reading.
    """
    frames: list[pd.DataFrame] = []
    for f in sorted(glob.glob(f"{cn_archive_root()}/cn_futures/member_rank/*.parquet")):
        d = pd.read_parquet(f, columns=["day", "underlying_code", "rank_type", "indicator"])
        d = d[d["rank_type"].isin(("持买单量排名", "持卖单量排名"))]
        if d.empty:
            continue
        d["signed"] = np.where(d["rank_type"] == "持买单量排名", d["indicator"], -d["indicator"])
        frames.append(
            d.groupby(["day", "underlying_code"])
            .agg(net=("signed", "sum"), gross=("indicator", "sum"))
            .reset_index()
        )
    if not frames:
        return pd.DataFrame()
    rows = pd.concat(frames, ignore_index=True)
    rows["ratio"] = rows["net"] / rows["gross"].replace(0.0, np.nan)
    wide = rows.pivot_table(index="day", columns="underlying_code", values="ratio")
    wide.index = pd.to_datetime(wide.index, utc=True)
    wide = wide.sort_index()
    if since is not None:
        wide = wide.loc[wide.index >= pd.Timestamp(since, tz="UTC")]
    return wide


# ---------------- China options (ATM IV backed out via Black-Scholes) ----------------
def cn_options_iv_panel(*, r: float = 0.02, recent_days: int = 750) -> dict[str, pd.DataFrame]:
    """Per-underlying ATM implied volatility (fast version): take only the last recent_days and,
    for each (date, underlying), the single most-ATM contract; back out BS IV from the close with
    a vectorised Newton iteration (4 steps), aggregated to (date x underlying). Per-contract
    brentq was too slow and is abandoned."""
    from scipy.stats import norm

    daily = pd.concat(
        [
            pd.read_parquet(f, columns=["code", "date", "close", "exchange_code"])
            for f in sorted(glob.glob(f"{cn_archive_root()}/cn_options/daily/*.parquet"))
        ],
        ignore_index=True,
    )
    greeks = pd.concat(
        [
            pd.read_parquet(f, columns=["code", "date", "delta"])
            for f in sorted(glob.glob(f"{cn_archive_root()}/cn_options/greeks/*.parquet"))
        ],
        ignore_index=True,
    )
    info = pd.read_parquet(f"{cn_archive_root()}/cn_options/contract_info.parquet")
    cols = set(info.columns)
    kcol = next((c for c in ("strike_price", "exercise_price", "strike") if c in cols), None)
    tcol = next((c for c in ("expire_date", "last_trade_date", "maturity_date") if c in cols), None)
    if not (kcol and tcol):
        return {"iv": pd.DataFrame()}
    m = daily.merge(greeks, on=["code", "date"], how="inner").merge(
        info[["code", kcol, tcol]], on="code", how="inner"
    )
    m["date"] = pd.to_datetime(m["date"], utc=True)
    m[tcol] = pd.to_datetime(m[tcol], utc=True)
    m = m[m["date"] >= m["date"].max() - pd.Timedelta(days=recent_days)]
    m["T"] = (m[tcol] - m["date"]).dt.days / 365.0
    m = m[(m["T"] > 0.02) & (m["close"] > 0) & m["delta"].notna()]
    # Per (date, underlying) take the single most-ATM contract (smallest |delta-0.5|)
    m["atm"] = (m["delta"].abs() - 0.5).abs()
    m = m.sort_values("atm").groupby(["date", "exchange_code"], as_index=False).first()
    # Vectorised Newton to back out IV (ATM approximation with S≈K)
    S = m[kcol].to_numpy(float)  # noqa: N806  Black-Scholes notation
    K = S  # noqa: N806
    T = m["T"].to_numpy(float)  # noqa: N806
    C = m["close"].to_numpy(float)  # noqa: N806
    sig = np.full(len(m), 0.3)
    for _ in range(6):
        d1 = (np.log(S / K) + (r + sig**2 / 2) * T) / (sig * np.sqrt(T))
        d2 = d1 - sig * np.sqrt(T)
        price = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
        vega = S * norm.pdf(d1) * np.sqrt(T)
        sig = np.clip(sig - (price - C) / np.where(vega > 1e-8, vega, 1e-8), 1e-3, 5.0)
    m["iv"] = sig
    iv = m.pivot_table(
        index="date", columns="exchange_code", values="iv", aggfunc="median"
    ).sort_index()
    return {"iv": iv}


# ---------------- Commodity spot ----------------
def commodities_panel() -> dict[str, pd.DataFrame]:
    """Multi-variety commodity prices (one single-valued ``value`` series per file) -> (date x
    variety) close."""
    cols = {}
    for f in sorted(glob.glob(f"{cn_archive_root()}/commodities/*.parquet")):
        name = os.path.basename(f).replace(".parquet", "")
        d = pd.read_parquet(f)
        vc = "value" if "value" in d.columns else d.columns[-1]
        idx = pd.to_datetime(d.index if d.index.name else d.iloc[:, 0], utc=True, errors="coerce")
        cols[name] = pd.Series(d[vc].to_numpy(), index=idx)
    close = pd.DataFrame(cols).sort_index()
    return {"close": close.where(close > 0)}


# ---------------- Global equities ----------------
def global_equity_panel(country: str = "us") -> dict[str, pd.DataFrame]:
    """stock_data/<country> npz -> (date x ticker) close/volume.

    **The universe is a currently-listed snapshot, not a PIT list.** ``pairs.txt`` is the
    vendor's list of today's listed tickers back-filled over history; delisted names are simply
    not in the matrix, so survivorship bias is severe. Measured on 2026-08-02 for
    ``stock_data/us`` (51,687 tickers x 16,778 days, 1962->2026): among the 46,657 with >=250
    observations, the last-observation year takes only 6 values, all >=2021 -- zero delistings in
    64 years; ENRN / LEH / WCOM / TWTR / ATVI / SIVB / FRC are all absent. The 11 non-US
    directories come from the same vendor pipeline but are **unmeasured**; not having measured
    them does not mean they are clean.

    :func:`_npz_panel` keeps NaN rather than forward-filling, which is easily misread as
    "delisted names are in there"; a **fill rule is not coverage**, and says nothing about which
    tickers made it into the snapshot. The bias direction flatters results, so standing behind a
    verdict that is **already negative** is safe (it is even deader), while a **positive**
    cross-sectional stock-selection verdict cannot be trusted; hedge legs, mechanism prototypes
    and pipeline tests are fine.

    For the full measurements and the usage boundary see
    :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource` (the other route reading the same
    npz files) and the contract ``config/data_contracts/global_equity.yaml`` (``pit: false``);
    tickets qs-5kkj / qs-e1nu.17.
    """
    base = f"{cn_archive_root()}/stock_data/{country}"
    out = {}
    for field, fn in [("close", "adjusted_close.npz"), ("volume", "volume.npz")]:
        p = f"{base}/{fn}"
        if os.path.exists(p):
            out[field] = _npz_panel(p, f"{base}/pairs.txt", f"{base}/timestamps.npy")
    return out


# ---------------- FX / crypto ----------------
def fx_panel() -> dict[str, pd.DataFrame]:
    """fx_data npz -> (date x pair) close.

    **The universe is a currently-listed snapshot, not a PIT list.** ``pairs.txt`` is the
    vendor's list of currently quoted currency pairs back-filled over history; it is the same npz
    construction (pairs.txt + timestamps.npy + matrix) in which qs-5kkj measured survivorship
    bias on ``stock_data/us``.

    But ``fx_data`` itself is **unmeasured**, and a currency-pair universe is not an equity
    delisting universe: pairs leave through regime changes / re-pegs / retirement of euro
    legacy currencies, not bankruptcy, so the **size and even the sign of the effect are
    unknown**. The contract's ``pit: false`` records "no evidence for the PIT claim", **not**
    "the bias has been quantified"; do not cite the caution here as a measurement.

    See :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource` (the other route reading the
    same npz files) and ``config/data_contracts/fx_rates.yaml``; tickets qs-5kkj / qs-e1nu.17.
    """
    b = f"{cn_archive_root()}/fx_data"
    return {"close": _npz_panel(f"{b}/close.npz", f"{b}/pairs.txt", f"{b}/timestamps.npy")}


def crypto_panel(*, top: int = 150, since: str = "2019-01-01") -> dict[str, pd.DataFrame]:
    """crypto_data npz -> (date x coin) close; take the top-N by turnover and drop data faults.

    **The universe is a currently-listed snapshot, not a PIT list.** ``pairs.txt`` is the
    vendor's list of currently traded pairs back-filled over history; it is the same npz
    construction (pairs.txt + timestamps.npy + matrix) in which qs-5kkj measured survivorship
    bias on ``stock_data/us``. ``crypto_data`` itself is **unmeasured**; the contract's
    ``pit: false`` records "no evidence for the PIT claim", not "the bias has been quantified".

    There are **two different** kinds of shrinkage here; do not mix them up: ``top`` / ``since``
    / the fault filter are cross-sectional cuts this function makes **on purpose** (reproducible,
    tunable); the snapshot universe is a cut the **upstream vendor already made**, which no
    parameter can recover. Dead coins and delisted pairs are exactly what a snapshot drops most,
    and crypto delists heavily => any **positive** cross-sectional result stays unconfirmed until
    re-run on a universe that includes delistings.

    See :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource` (the other route reading the
    same npz files) and ``config/data_contracts/crypto_prices.yaml``; tickets qs-5kkj /
    qs-e1nu.17.
    """
    b = f"{cn_archive_root()}/crypto_data"
    cl = _npz_panel(f"{b}/adjusted_close.npz", f"{b}/pairs.txt", f"{b}/timestamps.npy")
    vl = _npz_panel(f"{b}/volume.npz", f"{b}/pairs.txt", f"{b}/timestamps.npy").reindex_like(cl)
    cl = cl.loc[cl.index >= since]
    dv = (cl * vl).tail(250).mean().sort_values(ascending=False)
    keep = [c for c in dv.head(top).index if cl[c].notna().sum() > 400]
    cl = cl[keep]
    bad = (cl.pct_change(fill_method=None).abs() > 3.0).any(axis=0)  # drop data faults
    cl = cl.loc[:, ~bad]
    return {"close": cl[cl.notna().sum(axis=1) >= 30]}


LOADERS: dict[str, Callable[[], dict[str, pd.DataFrame]]] = {
    "cn_futures": cn_futures_panel,
    "cn_options_iv": cn_options_iv_panel,
    "commodity_spot": commodities_panel,
    "global_equity_us": lambda: global_equity_panel("us"),
    "fx": fx_panel,
    "crypto": crypto_panel,
}


def self_check() -> None:
    """Six-asset loader self-check (must run on fornax / a machine with ~/dataset)."""
    print("=== fornax cross-asset panel loaders self-check ===")
    for name, fn in LOADERS.items():
        try:
            d = fn()
            close = d.get("close", d.get("iv", pd.DataFrame()))
            extra = ",".join(k for k in d if k not in ("close",))
            rng = f"{close.index[0].date()}~{close.index[-1].date()}" if len(close) else "empty"
            print(
                f"  ✓ {name:12s} {close.shape[1]:4d} names x {len(close):5d} days  {rng}  fields: close,{extra}"
            )
        except Exception as e:
            print(f"  ✗ {name:12s} FAIL: {type(e).__name__}: {str(e)[:80]}")


if __name__ == "__main__":
    self_check()
