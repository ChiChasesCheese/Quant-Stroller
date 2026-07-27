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
import pytest

from quant.alpha.providers import FundamentalProvider, resolve_bundle
from quant.alpha.sources import fundamental_alphas, generated_alphas, scouted_alphas
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import SameFamilyParallelError, run_queue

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
    (no shared write), so process-parallel is safe by construction.

    **Scope, stated because this test's blind spot hid a real bug until qs-u201:** the
    equivalence holds only because ``rev`` / ``mom`` / ``lv`` are three DISTINCT ledger
    families. A same-family batch is NOT equivalent — each run is charged its family's
    cumulative history, which depends on ledger write order — and is now refused outright
    by ``test_run_queue_refuses_parallel_when_the_batch_shares_a_ledger_family``. Do not
    generalise this test's green into "parallel is always equivalent"; it never exercised
    the same-family path.

    It also compares the LOCAL ``n_trials`` column, not ``n_trials_effective`` — the latter
    is where the cumulative charge lands, so it would not have caught the divergence either.
    """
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


def test_run_queue_refuses_parallel_when_the_batch_shares_a_ledger_family(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Same-family batch + ``n_jobs>1`` must REFUSE, not run (qs-u201 guardrail).

    ``run_experiment`` charges every run the cumulative DSR history of its ledger family, so
    in serial the k-th sibling pays for the k-1 rows its predecessors just wrote (and from
    the 3rd on, the gate switches to the family's realized Sharpe dispersion). Parallel
    workers all read the ledger before any sibling has written, so each is charged only this
    batch's ``n_trials`` against an analytic null — a systematically LOOSER gate. Refusing
    is the only safe answer until qs-u201 splits compute from the gate/ledger write.
    """
    close = _close()
    batch = [
        AlphaDef(name="a", formula="-(close/close.shift(20)-1).rank(axis=1)", family="shared"),
        AlphaDef(
            name="b", formula="(close.shift(1)/close.shift(60)-1).rank(axis=1)", family="shared"
        ),
    ]
    with pytest.raises(SameFamilyParallelError, match="qs-u201"):
        run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path, n_jobs=2)
    # refused BEFORE any gating happened — no half-charged campaign left on disk
    assert list(tmp_path.glob("*.parquet")) == []


def test_run_queue_same_family_still_runs_serially(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The guardrail is about PARALLELISM, not about the batch shape: n_jobs=1 is fine."""
    close = _close()
    batch = [
        AlphaDef(name="a", formula="-(close/close.shift(20)-1).rank(axis=1)", family="shared"),
        AlphaDef(
            name="b", formula="(close.shift(1)/close.shift(60)-1).rank(axis=1)", family="shared"
        ),
    ]
    assert len(run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path)) == 2


def test_run_queue_parallel_still_allowed_across_distinct_families(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Distinct ledger families have no cross-talk in family_history → parallel stays open."""
    close = _close()
    batch = [
        AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)", family="rev"),
        AlphaDef(
            name="mom", formula="(close.shift(1)/close.shift(60)-1).rank(axis=1)", family="mom"
        ),
    ]
    assert len(run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path, n_jobs=2)) == 2


def test_run_queue_guardrail_sees_through_a_defaulted_family(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """``family=None`` falls back to the alpha NAME, so these two do NOT collide.

    Pins that the guardrail keys on the family string ``run_alpha`` actually writes
    (``aq_<family or name>``), not on the raw ``AlphaDef.family`` attribute — otherwise
    every unnamed-family batch would be refused for a collision that never happens.
    """
    close = _close()
    batch = [
        AlphaDef(name="rev", formula="-(close/close.shift(20)-1).rank(axis=1)"),
        AlphaDef(name="mom", formula="(close.shift(1)/close.shift(60)-1).rank(axis=1)"),
    ]
    assert len(run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path, n_jobs=2)) == 2
