"""ccxt crypto universe — liquidity-ranked top-N spot pairs + a cross-sectional Panel.

The crypto analog of :mod:`quant.data.universe` (S&P 500). Two pieces:

``crypto_top_n`` mirrors freqtrade's ``VolumePairList`` over the native ccxt path: take the
currently-listed ``active`` + ``spot`` markets in a fixed quote currency, rank by 24h
``quoteVolume`` (the only cross-pair-comparable liquidity field, denominated in the quote), and
return the top N as ``crypto.spot.<BASE>/<QUOTE>`` Symbol strings that ``load_bars``/``ingest``
consume directly. Stablecoins, wrapped/staked tokens and leveraged tokens are dropped (a fixed
denylist of bases + a leveraged-suffix regex) so the universe is real tradable spot, not
quote-equivalents or geared products.

``crypto_panel`` loads each symbol's close via ``load_bars`` (lake-only by default via the
registry — the fornax CC lake; raises off-host; CCXT only via an explicit ``--exchange``;
cache-first) into a ``quant.data.panel.Panel`` so ``quant.alpha.cross_section`` factors run on
crypto unchanged. Note ``crypto_top_n`` above still uses ccxt directly: it ranks by live 24h
``quoteVolume`` (universe discovery), which the lake has no equivalent for — that's a
ticker/volume call, not the bar-data plane.

SURVIVORSHIP CAVEAT: ``load_markets``/``fetch_tickers`` return only *currently* listed markets,
so ``crypto_top_n`` is a today-snapshot — biased if you reconstruct a *past* top-N from it. ccxt
cannot give historical delisted membership; for honest crypto cross-section persist a PIT
membership file by snapshotting the top-N forward each rebalance, exactly as ``SP500Universe``
does. ``crypto_panel``'s ``members`` is therefore an all-True frame (the symbols you passed),
*not* a point-in-time mask — do not backfill a past universe from current tickers.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.ingest import load_bars
from quant.data.panel import Panel
from quant.data.storage.base import BarStore

# Stablecoins (quote-equivalents — ranking them by /USDT volume is meaningless) + wrapped/staked
# derivatives (price-track an underlying we'd rather hold directly). Leveraged tokens (BTC3L,
# ETHUP, ...) are caught by the suffix regex below since their bases can't be enumerated.
_STABLECOINS = frozenset(
    {
        "USDT",
        "USDC",
        "DAI",
        "TUSD",
        "FDUSD",
        "USDD",
        "BUSD",
        "UST",
        "USTC",
        "PYUSD",
        "USDE",
        "USDP",
        "GUSD",
        "SUSD",
        "LUSD",
        "FRAX",
        "USDS",
        "EURT",
        "EURS",
        "USDJ",
        "USDK",
    }
)
_WRAPPED_STAKED = frozenset(
    {
        "WBTC",
        "WETH",
        "WBETH",
        "STETH",
        "WSTETH",
        "CBETH",
        "RETH",
        "SFRXETH",
        "FRXETH",
        "BETH",
        "WBNB",
        "WMATIC",
        "WAVAX",
        "WSOL",
        "WTRX",
        "ANKRETH",
        "OSETH",
        "METH",
    }
)
DEFAULT_DENYLIST: frozenset[str] = _STABLECOINS | _WRAPPED_STAKED

# Leveraged / geared token bases: BTC3L / ETH5S (numeric Long/Short) and the named
# BULL/BEAR/UP/DOWN/HALF/HEDGE products (Binance/FTX/KuCoin/Gate conventions). Matched on the
# base, mirroring freqtrade's leveraged pair_blacklist regex.
_LEVERAGED = re.compile(r"([0-9][LS]|BULL|BEAR|UP|DOWN|HALF|HEDGE)$")


def _is_leveraged(base: str) -> bool:
    return bool(_LEVERAGED.search(base))


def crypto_top_n(
    n: int = 30,
    *,
    quote: str = "USDT",
    exchange: str = "okx",
    exclude: frozenset[str] = DEFAULT_DENYLIST,
    client: Any = None,
) -> list[str]:
    """Top ``n`` spot pairs in ``quote`` by 24h ``quoteVolume``, as Symbol strings.

    Native ccxt path: ``load_markets()`` for the candidate filter (``active`` + ``spot`` +
    matching quote, base not denylisted / not a leveraged token), then a single batched
    ``fetch_tickers()`` for the ``quoteVolume`` ranking. Pairs whose ticker has a missing or
    zero ``quoteVolume`` are skipped (no 0-sentinel that would rank dead markets). Returns up to
    ``n`` ``crypto.spot.<BASE>/<QUOTE>`` strings, highest volume first.

    ``client`` is a ccxt-like object (must expose ``load_markets`` / ``fetch_tickers``); when
    ``None`` a real ``ccxt.<exchange>`` client is constructed. Inject a fake in tests so no
    network is touched.
    """
    if client is None:
        import ccxt

        klass = getattr(ccxt, exchange, None)
        if klass is None:
            raise ValueError(f"Unknown ccxt exchange: {exchange}")
        client = klass({"enableRateLimit": True})

    markets: dict[str, dict[str, Any]] = client.load_markets()
    tickers: dict[str, dict[str, Any]] = client.fetch_tickers()
    suffix = "/" + quote

    rows: list[tuple[str, float]] = []
    for sym, m in markets.items():
        if not (m.get("active") and m.get("spot")):
            continue
        if not sym.endswith(suffix):
            continue
        base = m.get("base")
        if base is None or base in exclude or _is_leveraged(base):
            continue
        qv = (tickers.get(sym) or {}).get("quoteVolume")
        if not qv:  # None or 0 → skip, never rank a dead/unknown-volume market
            continue
        rows.append((f"crypto.spot.{base}/{quote}", float(qv)))

    rows.sort(key=lambda r: r[1], reverse=True)
    return [code for code, _ in rows[:n]]


def crypto_panel(
    symbols: list[str],
    start: datetime,
    end: datetime,
    *,
    store: BarStore | None = None,
    source: DataSource | None = None,
) -> Panel:
    """Cross-sectional close ``Panel`` for ``symbols`` over [start, end] (cache-first ``load_bars``).

    Loads each ``crypto.spot.<BASE>/<QUOTE>`` symbol's close via :func:`load_bars` (CCXTSource by
    default), aligns them on the union of timestamps, and returns a
    :class:`~quant.data.panel.Panel` so ``quant.alpha.cross_section`` factors run unchanged.

    ``members`` is an **all-True** frame on the same grid — these are the symbols you asked for,
    not a point-in-time index mask (crypto has no committed PIT membership; see the module
    docstring's survivorship caveat). Symbols with no available bars are dropped from the panel.
    """
    series: dict[str, pd.Series] = {}
    for s in symbols:
        sym = Symbol.parse(s)
        df = load_bars(sym, start, end, store=store, source=source)
        if df.empty:
            continue
        series[s] = df.set_index("ts")["close"]

    if not series:
        empty = pd.DataFrame()
        return Panel(close=empty, members=empty)

    close = pd.concat(series, axis=1).sort_index()
    # Preserve the caller's requested order (concat-of-dict ordering is not guaranteed stable).
    close = close.reindex(columns=[s for s in symbols if s in series])
    members = pd.DataFrame(True, index=close.index, columns=close.columns)
    return Panel(close=close, members=members)
