"""Zoo battery ↔ run_queue(n_jobs=) — where parallel is safe, and where it is refused.

Pins: (1) ``compute_library(n_jobs>)`` feature panels bit-identical to serial — pure
computation, no ledger, so parallelism really is an execution detail there;
(2) ``zoo_alphas`` → ``run_queue`` with ``n_jobs>1`` is REFUSED (qs-u201): the zoo shares
``FactorSpec.family`` across thousands of factors, and the cumulative DSR charge is a
dependency on ledger write order that a process pool cannot reproduce.
No fornax / ta_cn — synthetic FactorSpecs only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.library import FactorSpec, compute_library
from quant.alpha.sources import zoo_alphas
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import SameFamilyParallelError, run_queue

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


def test_zoo_run_queue_refuses_parallel_because_the_zoo_shares_families(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The zoo is the WORST case for ``n_jobs>1``, not the showcase for it (qs-u201).

    ``zoo_alphas`` takes each alpha's family from its ``FactorSpec.family``, so the whole
    public zoo collapses into two ledger families (``alpha101`` / ``alpha191``) — thousands
    of factors sharing a cumulative DSR charge. Parallel workers read the ledger before
    their siblings have written, so the charge is both too low AND non-reproducible:
    measured on an 8-alpha same-family batch, serial charges ``[8,16,24,32,40,48,56,64]``
    while two identical parallel runs gave ``[8,8,8,8,16,24,24,24]`` and
    ``[8,8,8,8,16,16,24,24]`` — the same input, two different gates.

    This test previously asserted parallel == serial and was GREEN. That green was an
    artifact: it compared only ``verdict`` / ``sharpe`` / the LOCAL ``n_trials`` column, never
    ``n_trials_effective`` where the cumulative charge lands, and with only 3 alphas joblib
    batched them into a single worker call so no concurrency happened at all. It is now a
    refusal test — the honest statement of what this path can and cannot promise.
    """
    close = _close()
    specs = _fake_specs()
    batch = zoo_alphas("us.stock", specs=specs)
    assert len({a.family for a in batch}) < len(batch)  # the collision that forces the refusal

    with pytest.raises(SameFamilyParallelError, match="qs-u201"):
        run_queue(
            batch,
            providers=[_OHLCVFake(close)],
            ledger_root=tmp_path / "par",
            n_jobs=2,
            library_specs=specs,
        )

    serial_root = tmp_path / "serial"
    serial = run_queue(
        batch, providers=[_OHLCVFake(close)], ledger_root=serial_root, library_specs=specs
    )
    assert len(serial) == 3  # serial is unaffected — the zoo still runs, just on one core
    # leave no process-local registry residue for sibling tests in the same session
    from quant.alpha.library import set_library_registry

    set_library_registry(None)
