"""Zoo battery ↔ run_queue(n_jobs=) — the worst case for the qs-u201 same-family charge.

Pins: (1) ``compute_library(n_jobs>)`` feature panels bit-identical to serial — pure
computation, no ledger, so parallelism really is an execution detail there;
(2) ``zoo_alphas`` → ``run_queue`` with ``n_jobs>1`` matches serial EXACTLY, field for
field, even though the zoo shares ``FactorSpec.family`` across thousands of factors (qs-u201
real fix: ``run_experiment``'s split makes the cumulative-DSR ledger charge a serial,
queue-ordered operation regardless of how many workers computed the OOS returns, or in what
order they finished). No fornax / ta_cn — synthetic FactorSpecs only.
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


def _mom_window(close: pd.Series, *, window: int) -> pd.Series:
    """Parametrized by ``window`` via ``functools.partial`` (still module-level + picklable)
    so ``_fake_specs_same_family`` can mint several DISTINCT (and distinctly-performing)
    factors without hand-writing one function per window."""
    return close / close.shift(window) - 1.0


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


def _fake_specs_same_family(n: int = 8) -> dict[str, FactorSpec]:
    """``n`` factors, ALL family ``alpha101`` — the zoo's actual shape (thousands of factors
    collapsed into two families), scaled down to something a unit test can run in-process."""
    import functools

    windows = [5 + 5 * i for i in range(n)]
    return {
        f"zoo_mom{w}": FactorSpec(
            name=f"zoo_mom{w}",
            fn=functools.partial(_mom_window, window=w),
            inputs=("close",),
            family="alpha101",
            source="test",
            license="MIT",
            formula=f"close/close.shift({w})-1",
        )
        for w in windows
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


def test_zoo_run_queue_parallel_equals_serial_even_though_the_zoo_shares_families(  # type: ignore[no-untyped-def]
    tmp_path,
) -> None:
    """The zoo is the WORST case for ``n_jobs>1`` — not because it is unsafe anymore, but
    because it is the shape most likely to expose a regression (qs-u201 real fix).

    ``zoo_alphas`` takes each alpha's family from its ``FactorSpec.family``, so the whole
    public zoo collapses into two ledger families (``alpha101`` / ``alpha191``) — thousands
    of factors sharing a cumulative DSR charge. Before the fix, parallel workers each read
    the ledger before any sibling had written, so the charge was both too low AND
    non-reproducible: measured on an 8-alpha same-family batch, serial charged
    ``[8,16,24,32,40,48,56,64]`` while two identical parallel runs gave
    ``[8,8,8,8,16,24,24,24]`` and ``[8,8,8,8,16,16,24,24]`` — the same input, two different
    gates. That is exactly the scale reproduced here: 8 factors, ONE family, ``n_jobs=4``
    (so joblib really does split the batch across multiple worker calls, unlike the old
    3-alpha version of this test which accidentally ran in a single worker call and proved
    nothing about concurrency). ``run_experiment``'s stage split
    (``precompute_experiment``/``finish_experiment``) makes the ledger charge/write serial
    and queue-ordered regardless of ``n_jobs``, so this must now be a plain equivalence test.
    """
    close = _close()
    specs = _fake_specs_same_family(n=8)
    batch = zoo_alphas("us.stock", specs=specs)
    assert len(batch) == 8
    assert len({a.family for a in batch}) == 1  # the exact shape the old guardrail refused

    par_root = tmp_path / "par"
    par = run_queue(
        batch, providers=[_OHLCVFake(close)], ledger_root=par_root, n_jobs=4, library_specs=specs
    )
    serial_root = tmp_path / "serial"
    serial = run_queue(
        batch, providers=[_OHLCVFake(close)], ledger_root=serial_root, library_specs=specs
    )
    assert len(serial) == len(par) == 8

    cols = ["verdict", "sharpe", "n_trials", "n_trials_effective", "dsr_prob"]

    def _by_id(root):  # type: ignore[no-untyped-def]
        led = pd.concat([pd.read_parquet(p) for p in root.glob("*.parquet")])
        return led.set_index("exp_id")[cols].sort_index()

    serial_led = _by_id(serial_root)
    par_led = _by_id(par_root)
    pd.testing.assert_frame_equal(serial_led, par_led)
    # the cumulative charge really did accumulate across the 8 same-family siblings — the
    # exact shape the old bug under-charged.
    assert sorted(serial_led["n_trials_effective"].tolist()) == [8, 16, 24, 32, 40, 48, 56, 64]

    # leave no process-local registry residue for sibling tests in the same session
    from quant.alpha.library import set_library_registry

    set_library_registry(None)
