"""US derivatives/spot monthly volume ratio — CBOE + CME over SPY share volume.

**Structurally unbuildable today, and the reason is worth stating precisely.** The numerator's
CBOE leg reads the same ``totalpc.csv`` mirror that froze on 2019-10-04, while the denominator
(SPY share volume, Yahoo) runs to today; the CME leg answers HTTP 403 to this host. So the ratio
can have no observation after 2019 — and if the numerator were ever repointed at a live source
while the denominator kept its own basis, the series would resume with quietly wrong levels
rather than a gap. ``_default_cboe`` therefore goes through the same freshness gate as
:mod:`quant.data.macro.sources.cboe_volume_src` (probe:
``tests/probes/test_cboe_frozen_feed.py``)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import (
    MACRO_COLS,
    MacroSource,
    empty_series,
    require_fresh_feed,
)
from quant.data.macro.catalog import SERIES
from quant.data.macro.sources import cboe_volume_src, cme_volume_src
from quant.data.macro.structure import (
    monthly_sum,
    parse_cboe_totalpc,
    parse_cme_volume_csv,
    structure_ratio,
)

_OWNED = frozenset({"US_DERIV_SPOT_VOL_RATIO"})
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/SPY"


class USStructureRatioSource(MacroSource):
    """``US_DERIV_SPOT_VOL_RATIO`` = monthly (CBOE opt + CME ES) / SPY volume.

    Callables inject hermetic legs in tests; defaults hit public HTTP (CBOE/CME
    via sibling helpers, SPY volume via Yahoo chart).
    """

    name = "us_structure_ratio"

    def __init__(
        self,
        *,
        cboe_opt_vol: Callable[[], pd.Series] | None = None,
        cme_es_vol: Callable[[], pd.Series] | None = None,
        spy_volume: Callable[[], pd.Series] | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.timeout = timeout
        # Kept as ``None`` rather than defaulted to the bound method: the default CBOE leg needs
        # the request window (to decide truncation) while an injected test leg is zero-arg, and
        # ``is``-comparing bound methods to tell them apart does not work — attribute access
        # mints a fresh bound-method object every time.
        self._cboe = cboe_opt_vol
        self._cme = cme_es_vol or self._default_cme
        self._spy = spy_volume or self._default_spy

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        if "US_DERIV_SPOT_VOL_RATIO" not in series_ids or "US_DERIV_SPOT_VOL_RATIO" not in SERIES:
            return empty_series()
        cboe = self._cboe() if self._cboe is not None else self._default_cboe(end)
        cme = self._cme()
        spy = self._spy()
        if (cboe.empty and cme.empty) or spy.empty:
            return empty_series()
        deriv = monthly_sum(cboe.add(cme, fill_value=0.0))
        spot = monthly_sum(spy)
        ratio = structure_ratio(deriv, spot)
        lo, hi = _utc(start), _utc(end)
        ratio = ratio[(ratio.index >= lo) & (ratio.index <= hi)]
        if ratio.empty:
            return empty_series()
        return pd.DataFrame(
            {
                "series_id": "US_DERIV_SPOT_VOL_RATIO",
                "date": ratio.index,
                "value": ratio.to_numpy(),
            }
        ).reset_index(drop=True)[MACRO_COLS]

    def _default_cboe(self, requested_end: datetime) -> pd.Series:
        text = cboe_volume_src._get_text(cboe_volume_src._TOTALPC_URL, timeout=self.timeout)
        if not text:
            return pd.Series(dtype=float)
        df = parse_cboe_totalpc(text)
        if not df.empty:
            require_fresh_feed(
                source="us_structure_ratio (CBOE numerator leg, totalpc.csv)",
                last=df["date"].max(),
                requested_end=requested_end,
                max_stale_days=cboe_volume_src._MAX_STALE_DAYS,
                remedy=cboe_volume_src.CBOE_TOTALPC_REMEDY,
            )
        return df.set_index("date")["total"]

    def _default_cme(self) -> pd.Series:
        text = cme_volume_src._get_text(cme_volume_src._DEFAULT_URL, timeout=self.timeout)
        df = parse_cme_volume_csv(text, product="ES")
        if df.empty:
            return pd.Series(dtype=float)
        return df.set_index("date")["volume"]

    def _default_spy(self) -> pd.Series:
        # Deep history window — Yahoo needs epoch bounds; pull a long span once.
        params: dict[str, str | int] = {
            "period1": 0,
            "period2": int(datetime.now(tz=UTC).timestamp()),
            "interval": "1d",
        }
        try:
            resp = requests.get(
                _YAHOO, params=params, headers={"User-Agent": _UA}, timeout=self.timeout
            )
        except requests.RequestException as exc:
            logger.warning("Yahoo SPY volume unreachable: {}", exc)
            return pd.Series(dtype=float)
        if resp.status_code != 200:
            logger.warning("Yahoo SPY volume HTTP {}", resp.status_code)
            return pd.Series(dtype=float)
        result = (resp.json().get("chart") or {}).get("result") or []
        if not result:
            return pd.Series(dtype=float)
        node = result[0]
        ts = node.get("timestamp") or []
        vol = (node.get("indicators") or {}).get("quote", [{}])[0].get("volume") or []
        if not ts or not vol:
            return pd.Series(dtype=float)
        return pd.Series(
            pd.to_numeric(pd.Series(vol), errors="coerce").to_numpy(),
            index=pd.to_datetime(ts, unit="s", utc=True).normalize(),
        ).dropna()


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
