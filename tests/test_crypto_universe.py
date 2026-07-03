"""ccxt crypto universe — liquidity-ranked top-N + cross-sectional Panel.

No network: ``crypto_top_n`` takes a fake ccxt-like ``client`` (canned ``load_markets`` /
``fetch_tickers``); ``crypto_panel`` takes a stub ``DataSource`` + a tmp ``CsvBarStore``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.crypto_universe import DEFAULT_DENYLIST, crypto_panel, crypto_top_n
from quant.data.panel import Panel, UniversePanel
from quant.data.storage.csv_store import CsvBarStore


def _market(base: str, quote: str, *, active: bool = True, spot: bool = True) -> dict[str, Any]:
    return {"base": base, "quote": quote, "active": active, "spot": spot}


class _FakeClient:
    """Minimal ccxt-like double: canned ``load_markets`` / ``fetch_tickers``."""

    def __init__(self, markets: dict[str, dict[str, Any]], qvol: dict[str, float | None]) -> None:
        self._markets = markets
        self._qvol = qvol

    def load_markets(self) -> dict[str, dict[str, Any]]:
        return self._markets

    def fetch_tickers(self) -> dict[str, dict[str, Any]]:
        return {sym: {"quoteVolume": v} for sym, v in self._qvol.items()}


def _client() -> _FakeClient:
    markets = {
        "BTC/USDT": _market("BTC", "USDT"),
        "ETH/USDT": _market("ETH", "USDT"),
        "SOL/USDT": _market("SOL", "USDT"),
        "USDC/USDT": _market("USDC", "USDT"),  # stablecoin base → excluded
        "WBTC/USDT": _market("WBTC", "USDT"),  # wrapped → excluded
        "BTC3L/USDT": _market("BTC3L", "USDT"),  # leveraged token → excluded
        "ETHUP/USDT": _market("ETHUP", "USDT"),  # leveraged token → excluded
        "DOGE/BTC": _market("DOGE", "BTC"),  # wrong quote → excluded
        "XRP/USDT": _market("XRP", "USDT", active=False),  # delisted → excluded
        "PERP/USDT": _market("PERP", "USDT", spot=False),  # swap, not spot → excluded
        "LTC/USDT": _market("LTC", "USDT"),  # active spot but no quoteVolume → excluded
    }
    qvol: dict[str, float | None] = {
        "BTC/USDT": 9.0e9,
        "ETH/USDT": 4.0e9,
        "SOL/USDT": 1.0e9,
        "USDC/USDT": 8.0e9,  # huge, but a stablecoin → must not appear
        "WBTC/USDT": 5.0e8,
        "BTC3L/USDT": 7.0e8,
        "ETHUP/USDT": 7.0e8,
        "DOGE/BTC": 6.0e8,
        "XRP/USDT": 3.0e9,  # would rank high if not inactive
        "PERP/USDT": 2.0e9,
        "LTC/USDT": None,  # missing volume → skipped, not ranked as 0
    }
    return _FakeClient(markets, qvol)


def test_crypto_top_n_filters_and_ranks() -> None:
    out = crypto_top_n(client=_client())
    # Only active spot /USDT pairs, no stable/wrapped/leveraged, ranked by quoteVolume desc.
    assert out == [
        "crypto.spot.BTC/USDT",
        "crypto.spot.ETH/USDT",
        "crypto.spot.SOL/USDT",
    ]


def test_crypto_top_n_excludes_stable_wrapped_leveraged_and_missing_vol() -> None:
    out = crypto_top_n(client=_client())
    bases = {s.split("/")[0].rsplit(".", 1)[-1] for s in out}
    assert "USDC" not in bases  # stablecoin
    assert "WBTC" not in bases  # wrapped
    assert "BTC3L" not in bases and "ETHUP" not in bases  # leveraged tokens
    assert "XRP" not in bases  # inactive (delisted)
    assert "PERP" not in bases  # not spot
    assert "DOGE" not in bases  # wrong quote
    assert "LTC" not in bases  # no quoteVolume → skipped, not a 0-sentinel
    assert {"USDC", "WBTC"} <= DEFAULT_DENYLIST  # denylist actually carries these


def test_crypto_top_n_respects_n_and_quote() -> None:
    out = crypto_top_n(n=2, client=_client())
    assert out == ["crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT"]
    # A quote with no matching markets yields an empty universe (no crash).
    assert crypto_top_n(quote="EUR", client=_client()) == []


def test_crypto_top_n_returns_symbol_parseable_strings() -> None:
    for s in crypto_top_n(client=_client()):
        sym = Symbol.parse(s)
        assert sym.market_full == "crypto.spot"
        assert sym.code.endswith("/USDT")


class _StubCryptoSource(DataSource):
    """Deterministic daily bars for any crypto symbol — no network."""

    name = "stub-crypto"
    supported_markets = ("crypto.spot",)

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        idx = pd.date_range(start, end, freq="D", tz="UTC")
        price = float(abs(hash(symbol.code)) % 100 + 1)
        return pd.DataFrame(
            {
                "ts": idx,
                "open": price,
                "high": price + 1,
                "low": price - 1,
                "close": price + 0.5,
                "volume": 1000.0,
            }
        )


def test_crypto_panel_is_a_universe_panel(tmp_path) -> None:  # type: ignore[no-untyped-def]
    symbols = ["crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT", "crypto.spot.SOL/USDT"]
    p = crypto_panel(
        symbols,
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 10, tzinfo=UTC),
        store=CsvBarStore(root=tmp_path / "cache"),
        source=_StubCryptoSource(),
    )
    assert isinstance(p, Panel)
    assert isinstance(p, UniversePanel)  # cross_section factors run on it unchanged
    assert list(p.close.columns) == symbols  # requested order preserved
    assert bool(p.members.to_numpy().all())  # all-True (NOT point-in-time)
    assert p.members.shape == p.close.shape
    assert not p.close.empty


def test_crypto_panel_drops_symbols_without_bars(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class _OnlyBTC(_StubCryptoSource):
        def fetch_bars(
            self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
        ) -> pd.DataFrame:
            if symbol.code != "BTC/USDT":
                return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
            return super().fetch_bars(symbol, start, end, timeframe)

    p = crypto_panel(
        ["crypto.spot.BTC/USDT", "crypto.spot.ZZZ/USDT"],
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 5, tzinfo=UTC),
        store=CsvBarStore(root=tmp_path / "cache"),
        source=_OnlyBTC(),
    )
    assert list(p.close.columns) == ["crypto.spot.BTC/USDT"]
