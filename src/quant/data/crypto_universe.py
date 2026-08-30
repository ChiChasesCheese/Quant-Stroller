"""ccxt crypto universe — liquidity-ranked top-N spot pairs.

The crypto analog of :mod:`quant.data.universe` (S&P 500) for UNIVERSE DISCOVERY.
``crypto_top_n`` mirrors freqtrade's ``VolumePairList`` over the native ccxt path: take the
currently-listed ``active`` + ``spot`` markets in a fixed quote currency, rank by 24h
``quoteVolume`` (the only cross-pair-comparable liquidity field, denominated in the quote), and
return the top N as ``crypto.spot.<BASE>/<QUOTE>`` Symbol strings that ``load_bars``/``ingest``
consume directly. Stablecoins, wrapped/staked tokens and leveraged tokens are dropped (a fixed
denylist of bases + a leveraged-suffix regex) so the universe is real tradable spot, not
quote-equivalents or geared products. It uses ccxt directly (not the bar-data plane) because it
ranks by LIVE 24h ``quoteVolume``, which the lake has no equivalent for.

Once you have a symbol list, build the aligned close panel with
``quant.data.panel.ohlcv_panels("crypto.spot", start, end, codes=crypto_top_n(...))`` — this
module used to carry its own duplicate panel builder (``crypto_panel``, qs-6yyk.22) that did the
same cache-first ``load_bars`` + align job with a bespoke ``Panel`` return type; folded away in
favor of the one shared entry point.

SURVIVORSHIP CAVEAT: ``load_markets``/``fetch_tickers`` return only *currently* listed markets,
so ``crypto_top_n`` is a today-snapshot — biased if you reconstruct a *past* top-N from it. ccxt
cannot give historical delisted membership; for honest crypto cross-section persist a PIT
membership file by snapshotting the top-N forward each rebalance, exactly as ``SP500Universe``
does.
"""

from __future__ import annotations

import re
from typing import Any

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
