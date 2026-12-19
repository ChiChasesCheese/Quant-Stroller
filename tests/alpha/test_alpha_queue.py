"""Decoupled alpha design <-> test queue (BACKLOG: industry-standard architecture).

An alpha is a declarative artifact (:class:`AlphaDef`) that only says "I need these data
panels and here is a pure transform". The queue resolves the declared data via a provider
registry and runs the standard gate — it never knows how the alpha was authored, and the
alpha never knows how data is fetched or how it's gated. Adding a new data source (e.g.
fundamentals) is a new provider; the queue is unchanged. This test pins that contract with
NO network and NO fornax — synthetic providers prove data-agnosticism.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.providers import resolve_bundle
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import run_alpha

IDX = pd.date_range("2021-01-01", periods=400, freq="B", tz="UTC")
COLS = [f"S{i}" for i in range(8)]


def _close() -> pd.DataFrame:
    rng = np.random.default_rng(3)
    return pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (400, 8)), axis=0)), index=IDX, columns=COLS
    )


class _OHLCVFake:
    """Minimal ohlcv provider for tests (no lake/network)."""

    provides = ("ohlcv",)

    def __init__(self, close: pd.DataFrame) -> None:
        self._c = close

    def panels(self, market: str, **_: object) -> dict[str, pd.DataFrame]:
        c = self._c
        return {
            "open_": c * 0.999,
            "high": c * 1.01,
            "low": c * 0.99,
            "close": c,
            "volume": c * 0 + 1e6,
        }


class _FundamentalFake:
    """A DISTINCT data source — proves the queue is data-agnostic."""

    provides = ("fundamental",)

    def __init__(self, close: pd.DataFrame) -> None:
        rng = np.random.default_rng(9)
        self._pe = pd.DataFrame(
            rng.uniform(5, 40, close.shape), index=close.index, columns=close.columns
        )

    def panels(self, market: str, **_: object) -> dict[str, pd.DataFrame]:
        return {"pe": self._pe}


def test_content_id_is_deterministic_and_market_specific() -> None:
    a = AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", market="us.stock")
    b = AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", market="us.stock")
    c = AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", market="cn.stock")
    assert a.content_id() == b.content_id()  # deterministic
    assert a.content_id() != c.content_id()  # same formula, different market -> different id
    assert a.content_id().startswith("aq_us_")


def test_resolve_bundle_merges_declared_providers() -> None:
    close = _close()
    providers = [_OHLCVFake(close), _FundamentalFake(close)]
    bundle = resolve_bundle(("ohlcv", "fundamental"), "us.stock", providers)
    assert {"close", "open_", "high", "low", "volume", "pe"} <= set(bundle)


def test_resolve_bundle_unmet_requirement_raises() -> None:
    close = _close()
    try:
        resolve_bundle(("ohlcv", "fundamental"), "us.stock", [_OHLCVFake(close)])
    except LookupError as exc:
        assert "fundamental" in str(exc)
    else:
        raise AssertionError("expected LookupError for unmet requirement")


def test_resolve_bundle_panel_key_clash_raises() -> None:
    """Two providers emitting the same panel key must fail loud (no silent overwrite)."""
    close = _close()

    class _ClashFund:
        provides = ("fundamental",)

        def panels(self, market: str, **kwargs: object) -> dict:
            # collide with OHLCVFake's ``close``
            return {"close": close, "pe": close / 5.0}

    with pytest.raises(ValueError, match="redefines panel keys"):
        resolve_bundle(("ohlcv", "fundamental"), "us.stock", [_OHLCVFake(close), _ClashFund()])


def test_run_alpha_gates_ohlcv_and_writes_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _close()
    alpha = AlphaDef(
        name="rev20",
        formula="-(close/close.shift(20)-1).rank(axis=1)",
        market="us.stock",
        family="reversal",
        source="test",
        n_trials=10,
    )
    res = run_alpha(alpha, providers=[_OHLCVFake(close)], ledger_root=tmp_path)
    assert res is not None and res.verdict in {"PASS", "REJECT"}
    assert (tmp_path / f"{alpha.content_id()}.parquet").exists()


def test_run_alpha_is_idempotent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _close()
    alpha = AlphaDef(name="rev20", formula="-(close/close.shift(20)-1).rank(axis=1)", n_trials=10)
    first = run_alpha(alpha, providers=[_OHLCVFake(close)], ledger_root=tmp_path)
    second = run_alpha(alpha, providers=[_OHLCVFake(close)], ledger_root=tmp_path)
    assert first is not None and second is None  # already in ledger -> skipped


def test_run_alpha_is_data_agnostic_fundamental(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A fundamental alpha (value = -pe) flows through the SAME queue: it declares
    ohlcv (for the tradeable close) + fundamental (for pe), the runner injects both."""
    close = _close()
    alpha = AlphaDef(
        name="value",
        formula="(-pe).rank(axis=1)",
        market="us.stock",
        data_requirements=("ohlcv", "fundamental"),
        family="value",
        n_trials=10,
    )
    res = run_alpha(
        alpha, providers=[_OHLCVFake(close), _FundamentalFake(close)], ledger_root=tmp_path
    )
    assert res is not None and res.verdict in {"PASS", "REJECT"}
