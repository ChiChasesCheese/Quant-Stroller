"""ccxt-based crypto data source (150+ exchanges, unified API).

**qs-3jxz bar-timestamp verdict.** ccxt has no universal candle-timestamp convention across the
150+ exchanges it wraps (confirmed by ccxt's own issue tracker, e.g. GH #2206/#3034 -- some
exchanges stamp candle START, others END). Verifying all of them is not viable, so this module
verifies only the exchange actually used by default (``crypto.perp``'s ``config/markets/
crypto_perp.yaml`` sets ``data.source: ccxt`` / ``exchange: okx`` -- ccxt/okx is the ONLY data
plane for that market, not an opt-in convenience):

* **okx: OPEN-stamped, confirmed empirically** (``research/probes/qs-3jxz_okx_ts_probe.py`` /
  ``.json`` / ``.txt`` -- polled OKX's live ``fetch_ohlcv`` three times 20s apart; the LAST
  returned 1m and 1d candle's ``ts`` was the STILL-FORMING current bucket's start, e.g. a poll at
  08:29:56 UTC returned a 1m candle timestamped 08:29:00 that was still 4s from closing, and a
  1d candle timestamped 00:00:00 UTC the same still-in-progress day -- unambiguous proof of
  open-time stamping, not a documentation-only inference). Because okx is a real registry
  default (not cheap to exclude the way an opt-in adapter is), this module SHIFTS okx timestamps
  by one bar width to land on close, matching CONTEXT.md's convention.
* **every other exchange: unverified, left as vendor-native passthrough.** No shift is applied
  and none should be inferred from okx's result -- ccxt's own issue tracker is explicit that
  exchanges disagree. qs-ip49 wired the ``audit_bars``-level reject this module's docstring used
  to flag as a follow-up: pass ``audit_bars(df, source="ccxt", exchange=self.exchange, ...)`` and
  a non-whitelisted exchange WARNs on the exploration path / FAILs on the weight-bearing path
  (``weight_bearing=True``) -- see ``quant.data.quality._check_ccxt_exchange_verified``.

``_OPEN_STAMPED_VERIFIED_EXCHANGES`` below is that whitelist -- the SAME constant both the
timestamp-shift above and ``audit_bars``'s gate read, not two copies that could drift apart."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

#: Exchanges whose candle-open convention has been empirically verified (see module docstring)
#: and are therefore shifted to close-time here. Extend only after the same live-probe method
#: confirms a new exchange -- do NOT add an exchange on the assumption "it's probably like okx".
_OPEN_STAMPED_VERIFIED_EXCHANGES = frozenset({"okx"})


class CCXTSource(DataSource):
    name = "ccxt"
    supported_markets = ("crypto.spot", "crypto.perp")

    def __init__(self, exchange: str = "binance", sandbox: bool = False) -> None:
        import ccxt

        klass = getattr(ccxt, exchange, None)
        if klass is None:
            raise ValueError(f"Unknown ccxt exchange: {exchange}")
        # qs-08h7 follow-up. ccxt's Exchange sets `trust_env = False` (base/exchange.py:183) and
        # seeds `session.trust_env` from `requests_trust_env` (:476), so its requests Session
        # IGNORES HTTPS_PROXY/NO_PROXY. Behind an egress proxy every call dies as a NetworkError
        # that reads like the exchange being down -- and ccxt is `crypto.perp`'s ONLY data plane
        # (config/markets/crypto_perp.yaml), so the whole market goes dark for the wrong reason.
        # It must be `requests_trust_env`, not `trust_env`: :413-414 derive the former BEFORE the
        # config dict is applied, so passing `trust_env` alone leaves `session.trust_env` False
        # (measured: config trust_env=True -> session.trust_env False -> NetworkError; config
        # requests_trust_env=True -> session.trust_env True -> 3 bars).
        self._ex = klass({"enableRateLimit": True, "requests_trust_env": True})
        if sandbox and hasattr(self._ex, "set_sandbox_mode"):
            self._ex.set_sandbox_mode(True)
        self.exchange = exchange

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        pair = symbol.code  # e.g. 'BTC/USDT'
        since = int(start.replace(tzinfo=UTC).timestamp() * 1000)
        end_ms = int(end.replace(tzinfo=UTC).timestamp() * 1000)

        rows: list[list[float]] = []
        cursor = since
        limit = 1000
        while cursor < end_ms:
            batch = self._ex.fetch_ohlcv(pair, timeframe=timeframe, since=cursor, limit=limit)
            if not batch:
                break
            rows.extend(batch)
            last_ts = batch[-1][0]
            if last_ts <= cursor:
                break
            cursor = last_ts + 1

        if not rows:
            return empty_bars()

        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
        # An int-volume exchange would otherwise leave this int64, which cannot hold NaN — see
        # the volume paragraph in quant.data.base.DataSource.
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").astype("float64")
        if self.exchange in _OPEN_STAMPED_VERIFIED_EXCHANGES:
            # qs-3jxz: okx's candle ts is the bar's OPEN (empirically confirmed, see module
            # docstring) -- shift to CLOSE (open + one bar width) to match CONTEXT.md's
            # convention. Applied AFTER pagination (which must stay in vendor-native ms, since
            # `since`/`cursor` above talk to `fetch_ohlcv` in the vendor's own terms) and BEFORE
            # the `end` trim below, so a bar whose close now falls past the requested window is
            # correctly excluded rather than kept on its stale open-time stamp.
            df["ts"] = df["ts"] + pd.Timedelta(seconds=self._ex.parse_timeframe(timeframe))
        end_ts = pd.Timestamp(end).tz_convert("UTC") if end.tzinfo else pd.Timestamp(end, tz="UTC")
        df = df[df["ts"] <= end_ts]
        return df.drop_duplicates(subset=["ts"]).sort_values("ts").reset_index(drop=True)
