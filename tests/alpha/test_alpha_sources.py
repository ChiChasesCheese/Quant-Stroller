"""Alpha sources + batch queue + fundamental provider — completing the decoupled design.

Every authoring source emits ``AlphaDef``s into ONE queue: the combinatorial generator,
the web-scouted candidates, and a fundamental-factor library. ``run_queue`` runs a batch
through the data-agnostic runner charging DSR for the WHOLE batch (honest multiple
testing). ``FundamentalProvider`` supplies named fundamental panels (pe/roe/...) so a
value/quality alpha reads them by name — proving fundamentals are a first-class citizen,
not a special case. No network/fornax: fundamental data is injected via a fake panel.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.providers import FundamentalProvider, resolve_bundle
from quant.alpha.sources import fundamental_alphas, generated_alphas, scouted_alphas
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import run_queue

IDX = pd.date_range("2021-01-01", periods=300, freq="B", tz="UTC")
COLS = [f"S{i}" for i in range(8)]


def _close() -> pd.DataFrame:
    rng = np.random.default_rng(1)
    return pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (300, 8)), axis=0)), index=IDX, columns=COLS
    )


class _OHLCVFake:
    provides = ("ohlcv",)

    def __init__(self, c: pd.DataFrame) -> None:
        self._c = c

    def panels(self, market: str, **_: object) -> dict[str, pd.DataFrame]:
        c = self._c
        return {"open_": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": c * 0 + 1e6}


class _FakeCnPanel:
    """Stands in for cn_ashare.CnPanel: .valuation(field) / .fundamental(field)."""

    def __init__(self, grid: pd.DataFrame) -> None:
        self._g = grid

    def valuation(self, field: str) -> pd.DataFrame:
        return self._g * (1.0 + hash(field) % 5)

    def fundamental(self, field: str, statement: str = "indicator") -> pd.DataFrame:
        return self._g * (1.0 + hash(field) % 3)


def test_generated_alphas_are_valid_alphadefs() -> None:
    alphas = generated_alphas("us.stock")
    assert len(alphas) >= 100
    assert all(isinstance(a, AlphaDef) for a in alphas)
    assert all(a.data_requirements == ("ohlcv",) for a in alphas)
    assert len({a.content_id() for a in alphas}) == len(alphas)  # unique ids


def test_scouted_alphas_declare_ohlcv_and_carry_source() -> None:
    alphas = scouted_alphas("us.stock")
    assert len(alphas) >= 20
    assert all(a.source for a in alphas)  # scouted carry a source citation


def test_fundamental_alphas_declare_fundamental_requirement() -> None:
    alphas = fundamental_alphas("cn.stock")
    assert len(alphas) >= 5
    assert all("fundamental" in a.data_requirements for a in alphas)
    assert all("ohlcv" in a.data_requirements for a in alphas)  # book trades on price
    assert all(a.long_short is False for a in alphas)  # cn.stock: no single-stock short


def test_fundamental_provider_supplies_named_panels() -> None:
    grid = _close()
    prov = FundamentalProvider("cn.stock", panel=_FakeCnPanel(grid))
    panels = prov.panels("cn.stock")
    assert {"pe", "pb", "roe", "npgrowth", "mcap", "turnover"} <= set(panels)
    bundle = resolve_bundle(("ohlcv", "fundamental"), "cn.stock", [_OHLCVFake(grid), prov])
    assert "pe" in bundle and "close" in bundle


def test_run_queue_charges_batch_size_as_n_trials(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _close()
    batch = [
        AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", family="reversal"),
        AlphaDef(
            name="mom", formula="(close.shift(1)/close.shift(60)-1).rank(axis=1)", family="momentum"
        ),
    ]
    results = run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path)
    assert len(results) == 2
    led = pd.concat([pd.read_parquet(p) for p in tmp_path.glob("*.parquet")])
    assert (led["n_trials"] == 2).all()  # DSR charged for the whole batch, not 1 each


def test_run_queue_idempotent_second_pass_skips(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _close()
    batch = [AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", family="rev")]
    run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path)
    again = run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path)
    assert again == []  # all already ledgered


def test_run_queue_parallel_equals_serial(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """n_jobs>1 must produce the SAME verdicts/Sharpes as serial — parallelism is an
    execution detail, never a result change. Each factor writes its own exp_id.parquet
    (no shared write), so process-parallel is safe by construction."""
    close = _close()
    batch = [
        AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", family="rev"),
        AlphaDef(
            name="mom", formula="(close.shift(1)/close.shift(60)-1).rank(axis=1)", family="mom"
        ),
        AlphaDef(
            name="lv", formula="(-close.pct_change().rolling(20).std()).rank(axis=1)", family="lv"
        ),
    ]
    serial_root, par_root = tmp_path / "serial", tmp_path / "par"
    serial = run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=serial_root)
    par = run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=par_root, n_jobs=2)

    def _by_id(root):  # type: ignore[no-untyped-def]
        led = pd.concat([pd.read_parquet(p) for p in root.glob("*.parquet")])
        return led.set_index("exp_id")[["verdict", "sharpe", "n_trials"]].sort_index()

    pd.testing.assert_frame_equal(_by_id(serial_root), _by_id(par_root))
    assert len(serial) == len(par) == 3


def test_run_queue_parallel_writes_all_ledger_files(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _close()
    batch = [
        AlphaDef(
            name=f"a{i}",
            formula=f"(close.shift({w})/close.shift({w}+40)-1).rank(axis=1)",
            family=f"f{i}",
        )
        for i, w in enumerate((1, 5, 10, 20))
    ]
    run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path, n_jobs=2)
    for a in batch:
        assert (tmp_path / f"{a.content_id()}.parquet").exists()
