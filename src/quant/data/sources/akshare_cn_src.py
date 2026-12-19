"""AksharedCNSource — free East-money A-share increment to thaw the frozen jqdata skeleton.

The fornax jqdata parquet is a licensed but *frozen* archive (last bar 2026-06-26); the CN
paper-track's out-of-sample clock cannot tick past it. This adapter pulls the fresh tail from
AkShare's free East-money endpoints and normalizes it to the *jqdata schema* so the splice layer
(:mod:`quant.data.cn_splice`) can chain them into one continuous series:

* **daily bars** — ``ak.stock_zh_a_hist(..., adjust="hfq")`` (back-adjusted) → the canonical
  ``[ts, open, high, low, close, volume]`` bars contract. hfq is a self-consistent back-adjusted
  series (dividends/splits folded into a factor), so ``close.pct_change()`` is already the true
  total return — the same quantity jqdata reconstructs from ``pre_close``. Different adjustment
  *bases* (the two series need not share a level) is exactly why the splice rebases; see cn_splice.
* **guidance** — ``ak.stock_yjyg_em(date=...)`` (earnings guidance) → the ``fin_forecast`` schema
  (``code / pub_date / end_date / type / profit_min|max / profit_ratio_min|max / profit_last``).
  ``pub_date`` (announcement date) is the point-in-time anchor: a guidance surprise is visible only from
  the announcement date, never from the fiscal ``end_date`` (that would be lookahead).

Code mapping is the jqdata↔akshare seam: jqdata carries an exchange suffix (``000001.XSHE`` /
``600000.XSHG``); akshare speaks the bare 6-digit code and infers the exchange from the prefix.

akshare is an optional dependency imported lazily (and only when no ``hist_fn`` / ``yjyg_fn`` is
injected), so the unit tests drive the whole normalization contract network-free.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import datetime

import pandas as pd

from quant.core.clock import to_utc
from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]

# The two hfq daily feeds carry different column names for the same fields:
#   East-money (ak.stock_zh_a_hist) — Chinese columns
#   Sina (ak.stock_zh_a_daily)      — English columns, date-indexed
# Both normalize to the canonical bars schema; the source auto-detects which it got.
_HIST_RENAME = {
    "日期": "ts",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
    "date": "ts",  # Sina schema (open/high/low/close/volume already English)
}

HistFn = Callable[..., pd.DataFrame]
YjygFn = Callable[[str], pd.DataFrame]


def _sina_symbol(bare: str) -> str:
    """Bare 6-digit code -> Sina symbol (``sh600000`` / ``sz000001``)."""
    return ("sh" if ak_to_jq_code(bare).endswith("XSHG") else "sz") + bare


def jq_to_ak_code(code: str) -> str:
    """jqdata code (``000001.XSHE`` / ``600000.XSHG`` / bare) → akshare bare 6-digit code."""
    return code.split(".")[0]


def ak_to_jq_code(code: str) -> str:
    """akshare bare 6-digit code → jqdata code, inferring the exchange from the prefix.

    Shanghai (``.XSHG``): 60x / 68x (STAR) / 9xx (B-share). Shenzhen (``.XSHE``): 00x / 30x
    (ChiNext) / 2xx (B-share). Anything else is left bare (caller passes an already-suffixed code).
    """
    bare = code.split(".")[0]
    if bare[:2] in {"60", "68"} or bare[:1] == "9":
        return f"{bare}.XSHG"
    if bare[:2] in {"00", "30"} or bare[:1] == "2":
        return f"{bare}.XSHE"
    return code


def _retry(
    fn: Callable[[], pd.DataFrame], *, attempts: int = 5, sleep: float = 3.0
) -> pd.DataFrame:
    """East-money throttles bursts with RemoteDisconnected; back off and retry."""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:
            last = exc
            if i < attempts - 1:
                time.sleep(sleep)
    raise RuntimeError(f"akshare call failed after {attempts} attempts: {last!r}")


def _default_hist_fn() -> HistFn:
    import akshare as ak

    def fn(symbol: str, period: str, start_date: str, end_date: str, adjust: str) -> pd.DataFrame:
        # East-money first (push2his); on failure fall back to Sina (a different host) — the two
        # endpoints are throttled independently, so one is usually reachable when the other blocks.
        try:
            return _retry(
                lambda: ak.stock_zh_a_hist(
                    symbol=symbol,
                    period=period,
                    start_date=start_date,
                    end_date=end_date,
                    adjust=adjust,
                ),
                attempts=1,  # fail fast to the Sina host if push2his is throttling this session
            )
        except RuntimeError:
            return _retry(
                lambda: ak.stock_zh_a_daily(
                    symbol=_sina_symbol(symbol),
                    adjust=adjust,
                    start_date=start_date,
                    end_date=end_date,
                ),
                attempts=4,
            )

    return fn


def _default_yjyg_fn() -> YjygFn:
    import akshare as ak

    def fn(date: str) -> pd.DataFrame:
        return _retry(lambda: ak.stock_yjyg_em(date=date))

    return fn


# --- guidance text parsing ----------------------------------------------------------------

_PROFIT_RE = re.compile(r"(盈利|亏损)[:：]\s*([\d,\.]+)\s*万元(?:至\s*([\d,\.]+)\s*万元)?")  # noqa: RUF001 — East-money uses a fullwidth colon
_RATIO_RE = re.compile(r"(增长|上升|下降|减少)[:：]\s*([\d,\.]+)\s*%(?:\s*至\s*([\d,\.]+)\s*%)?")  # noqa: RUF001 — East-money uses a fullwidth colon


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _parse_range(
    text: str, regex: re.Pattern[str], neg_words: tuple[str, ...]
) -> tuple[float, float] | None:
    """Parse a signed ``low 至 high`` (low "to" high) range from a guidance sentence, or ``None`` if absent."""
    m = regex.search(text or "")
    if not m:
        return None
    sign = -1.0 if m.group(1) in neg_words else 1.0
    a = sign * _num(m.group(2))
    b = sign * _num(m.group(3)) if m.group(3) else a
    return (min(a, b), max(a, b))


class AksharedCNSource(DataSource):
    """A-share daily hfq bars + earnings guidance from AkShare, in the jqdata schema."""

    name = "akshare_cn"
    supported_markets = ("cn.stock",)

    def __init__(self, *, hist_fn: HistFn | None = None, yjyg_fn: YjygFn | None = None) -> None:
        self._hist_fn = hist_fn
        self._yjyg_fn = yjyg_fn

    def _hist(self) -> HistFn:
        if self._hist_fn is None:
            self._hist_fn = _default_hist_fn()
        return self._hist_fn

    def _yjyg(self) -> YjygFn:
        if self._yjyg_fn is None:
            self._yjyg_fn = _default_yjyg_fn()
        return self._yjyg_fn

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"AksharedCNSource is daily-only; got timeframe={timeframe!r}")
        # Refuse a foreign market rather than let the vendor answer "nothing" for it: East-money
        # returns an empty frame for a US ticker, which is indistinguishable from a delisted
        # A-share code and turns a mis-routed symbol into a silent hole (qs-e1nu.21).
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full} ({symbol})")
        lo, hi = to_utc(start), to_utc(end)
        raw = self._hist()(
            symbol=jq_to_ak_code(symbol.code),
            period="daily",
            start_date=lo.strftime("%Y%m%d"),
            end_date=hi.strftime("%Y%m%d"),
            adjust="hfq",
        )
        if raw is None or raw.empty:
            return empty_bars()
        out = raw.rename(columns=_HIST_RENAME)
        out["ts"] = pd.to_datetime(out["ts"], utc=True)
        for c in ("open", "high", "low", "close", "volume"):
            out[c] = pd.to_numeric(out[c], errors="coerce")
        # the volume column arrives as an integer share count; float64 so "no volume figure" stays
        # expressible as NaN rather than colliding with a genuine 0.0 (base.py).
        out["volume"] = out["volume"].astype("float64")
        # East-money re-reports a date when a request is retried across a session boundary;
        # keep="last" on a stable sort keeps the freshest copy (base.py).
        out = (
            out[_COLUMNS]
            .sort_values("ts", kind="stable")
            .drop_duplicates("ts", keep="last")
            .reset_index(drop=True)
        )
        mask = (out["ts"] >= lo) & (out["ts"] <= hi)
        return out.loc[mask].reset_index(drop=True)

    def fetch_guidance(self, periods: list[str]) -> pd.DataFrame:
        """Earnings-guidance events for report periods (``YYYYMMDD`` end-dates), fin_forecast schema.

        Keeps only the headline *net-profit-attributable* guidance rows (the PEAD surprise
        carrier); ``end_date`` is the queried fiscal period, ``pub_date`` the announcement date.
        """
        frames: list[pd.DataFrame] = []
        for period in periods:
            g = self._yjyg()(period)
            if g is None or g.empty:
                continue
            frames.append(self._normalize_guidance(g, period))
        if not frames:
            return pd.DataFrame(
                columns=[
                    "code",
                    "name",
                    "end_date",
                    "pub_date",
                    "type",
                    "profit_min",
                    "profit_max",
                    "profit_last",
                    "profit_ratio_min",
                    "profit_ratio_max",
                ]
            )
        return pd.concat(frames, ignore_index=True)

    @staticmethod
    def _normalize_guidance(g: pd.DataFrame, period: str) -> pd.DataFrame:
        ind = g["预测指标"].astype(str)
        keep = g[ind.str.contains("净利润") & ind.str.contains("归属")].copy()
        end_date = pd.Timestamp(datetime.strptime(period, "%Y%m%d"))
        rows: list[dict[str, object]] = []
        for _, r in keep.iterrows():
            text = str(r.get("业绩变动", ""))
            profit = _parse_range(text, _PROFIT_RE, ("亏损",))
            if profit is not None:
                profit = (profit[0] * 1e4, profit[1] * 1e4)  # 10k CNY -> CNY
            ratio = _parse_range(text, _RATIO_RE, ("下降", "减少"))
            if ratio is None:  # fall back to the numeric midpoint column
                mid = pd.to_numeric(r.get("业绩变动幅度"), errors="coerce")
                ratio = (float(mid), float(mid)) if pd.notna(mid) else (float("nan"), float("nan"))
            mid_profit = pd.to_numeric(r.get("预测数值"), errors="coerce")
            rows.append(
                {
                    "code": ak_to_jq_code(str(r["股票代码"])),
                    "name": r.get("股票简称"),
                    "end_date": end_date,
                    "pub_date": pd.to_datetime(r["公告日期"]),
                    "type": r.get("预告类型"),
                    "profit_min": profit[0] if profit else mid_profit,
                    "profit_max": profit[1] if profit else mid_profit,
                    "profit_last": pd.to_numeric(r.get("上年同期值"), errors="coerce"),
                    "profit_ratio_min": ratio[0],
                    "profit_ratio_max": ratio[1],
                }
            )
        return pd.DataFrame(rows)
