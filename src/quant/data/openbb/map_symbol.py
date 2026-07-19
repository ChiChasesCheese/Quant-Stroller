"""Symbol ↔ OpenBB/provider ticker mapping."""

from __future__ import annotations

from quant.core.symbols import Symbol


class SymbolMapError(ValueError):
    """Raised when a Symbol cannot be mapped for the given OpenBB provider/route."""


def to_provider_symbol(symbol: Symbol, *, provider: str) -> str:
    """Map ``us.stock.AAPL`` → provider ticker string.

    v1 covers equity-like codes on common providers. FX/crypto keep the bare
    ``code`` (caller must pass a provider that understands it). Unknown markets
    fail loud — never silently rewrite tickers.
    """
    _ = provider  # reserved for provider-specific suffixes (brk-b vs brk.b)
    if symbol.market_full in {"us.stock", "us.etf", "cn.stock"}:
        return symbol.code
    if symbol.market_full in {"fx.spot", "crypto.spot", "crypto.perp"}:
        return symbol.code
    raise SymbolMapError(
        f"no OpenBB symbol mapping for market {symbol.market_full!r} (provider={provider!r})"
    )
