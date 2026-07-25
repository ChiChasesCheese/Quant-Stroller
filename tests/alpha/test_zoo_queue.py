"""Zoo battery ↔ run_queue(n_jobs=) — hermetic parallel ≡ serial (qs-1xb).

Pins: (1) ``compute_library(n_jobs>)`` feature panels bit-identical to serial;
(2) ``zoo_alphas`` → ``run_queue`` verdict/Sharpe bit-identical under ``n_jobs>1``
(reuses the ledger-frame equivalence pattern from ``test_alpha_sources``).
No fornax / ta_cn — synthetic FactorSpecs only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.library import FactorSpec, compute_library
from quant.alpha.sources import zoo_alphas
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import run_queue

IDX = pd.date_range("2021-01-01", periods=300, freq="B", tz="UTC")
COLS = [f"S{i}" for i in range(6)]


def _close() -> pd.DataFrame:
    rng = np.random.default_rng(11)
    return pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (300, 6)), axis=0)), index=IDX, columns=COLS
    )


def _bundle() -> dict[str, pd.DataFrame]:
    c = _close()
    return {
        "open": c * 0.999,
        "high": c * 1.01,
        "low": c * 0.99,
        "close": c,
        "volume": c * 0 + 1e6,
    }


# Module-level callables so joblib loky can pickle them (lambdas cannot).
def _mom5(close: pd.Series) -> pd.Series:
    return close / close.shift(5) - 1.0


def _rev20(close: pd.Series) -> pd.Series:
    return -(close / close.shift(20) - 1.0)


def _vol10(close: pd.Series) -> pd.Series:
    return -close.pct_change().rolling(10).std()


def _fake_specs() -> dict[str, FactorSpec]:
    return {
        "zoo_mom5": FactorSpec(
            name="zoo_mom5",
            fn=_mom5,
            inputs=("close",),
            family="alpha101",
            source="test",
            license="MIT",
            formula="close/close.shift(5)-1",
        ),
        "zoo_rev20": FactorSpec(
            name="zoo_rev20",
            fn=_rev20,
            inputs=("close",),
            family="alpha101",
            source="test",
            license="MIT",
            formula="-(close/close.shift(20)-1)",
        ),
        "zoo_lv10": FactorSpec(
            name="zoo_lv10",
            fn=_vol10,
            inputs=("close",),
            family="alpha191",
            source="test",
            license="MIT",
            formula="-close.pct_change().rolling(10).std()",
        ),
    }


class _OHLCVFake:
    provides = ("ohlcv",)

    def __init__(self, c: pd.DataFrame) -> None:
        self._c = c

    def panels(self, market: str, **_: object) -> dict[str, pd.DataFrame]:
        c = self._c
        return {"open_": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": c * 0 + 1e6}


def test_compute_library_parallel_equals_serial() -> None:
    """n_jobs>1 must not change feature panels — parallelism is an execution detail."""
    b = _bundle()
    specs = _fake_specs()
    serial, skip_s = compute_library(specs, b, n_jobs=1)
    par, skip_p = compute_library(specs, b, n_jobs=2)
    assert skip_s == skip_p
    assert set(serial) == set(par) == set(specs)
    for name in specs:
        pd.testing.assert_frame_equal(serial[name], par[name], check_freq=False)


def test_zoo_alphas_emit_library_extra() -> None:
    alphas = zoo_alphas("cn.stock", specs=_fake_specs())
    assert len(alphas) == 3
    assert all(isinstance(a, AlphaDef) for a in alphas)
    assert all(a.extra.get("library") for a in alphas)
    assert all(a.long_short is False for a in alphas)  # cn.stock
    assert all(a.data_requirements == ("ohlcv",) for a in alphas)
    assert len({a.content_id() for a in alphas}) == 3


def test_zoo_run_queue_parallel_equals_serial(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Reuse ledger-frame equivalence: parallel verdict/Sharpe == serial bit-identical."""
    close = _close()
    specs = _fake_specs()
    batch = zoo_alphas("us.stock", specs=specs)
    serial_root, par_root = tmp_path / "serial", tmp_path / "par"
    serial = run_queue(
        batch, providers=[_OHLCVFake(close)], ledger_root=serial_root, library_specs=specs
    )
    par = run_queue(
        batch,
        providers=[_OHLCVFake(close)],
        ledger_root=par_root,
        n_jobs=2,
        library_specs=specs,
    )

    def _by_id(root):  # type: ignore[no-untyped-def]
        led = pd.concat([pd.read_parquet(p) for p in root.glob("*.parquet")])
        return led.set_index("exp_id")[["verdict", "sharpe", "n_trials"]].sort_index()

    pd.testing.assert_frame_equal(_by_id(serial_root), _by_id(par_root))
    assert len(serial) == len(par) == 3
    # leave no process-local registry residue for sibling tests in the same session
    from quant.experiment.alpha_queue import set_library_registry

    set_library_registry(None)
