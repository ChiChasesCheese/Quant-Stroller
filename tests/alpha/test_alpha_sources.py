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
    (no shared write), so process-parallel is safe by construction.

    Distinct families here (``rev``/``mom``/``lv``); the same-family case — the one that hid
    the qs-u201 bug (parallel workers each reading the ledger before any sibling had
    written, under-charging the cumulative DSR gate) — has its own dedicated equivalence
    test below, ``test_run_queue_parallel_equals_serial_when_batch_shares_a_ledger_family``,
    now that ``run_experiment``'s stage split makes the two cases equally safe.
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


def test_run_queue_parallel_equals_serial_when_batch_shares_a_ledger_family(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """qs-u201 real fix, pinned at the queue seam (the guardrail this test replaces used to
    REFUSE this exact batch shape — see ``SameFamilyParallelError``'s docstring).

    Every candidate below shares the ledger family ``aq_shared``, which used to be exactly
    the under-charge shape: ``run_experiment`` charged each run its family's cumulative
    history (a running sum + a switch to the family's REALIZED Sharpe dispersion from the
    3rd sibling on), and parallel workers all read the ledger before any sibling had
    written. Now ``run_queue`` runs each candidate's OOS-return computation
    (``precompute_experiment``) in the worker pool and the ledger charge/write
    (``finish_experiment``) serially in the main process, in queue order — so ``n_jobs=4``
    must land on ledger rows IDENTICAL to ``n_jobs=1``, field for field, including
    ``n_trials_effective`` (where the cumulative charge lands) and ``dsr_prob`` (which
    depends on the family's realized Sharpe dispersion once ≥3 siblings exist).
    """
    rng = np.random.default_rng(3)
    idx = pd.date_range("2020-01-01", periods=260, freq="B", tz="UTC")
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (260, 6)), axis=0)),
        index=idx,
        columns=[f"S{i}" for i in range(6)],
    )
    batch = [
        AlphaDef(
            name=f"shared{i}",
            formula=f"(close.shift(1)/close.shift({w})-1).rank(axis=1)",
            family="shared",
        )
        for i, w in enumerate((5, 10, 20, 40))
    ]
    serial_root, par_root = tmp_path / "serial", tmp_path / "par"
    serial = run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=serial_root)
    par = run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=par_root, n_jobs=4)
    assert len(serial) == len(par) == 4

    cols = [
        "verdict",
        "sharpe",
        "n_trials",
        "n_trials_effective",
        "n_trials_effective_scope",
        "dsr_prob",
    ]

    def _by_id(root):  # type: ignore[no-untyped-def]
        led = pd.concat([pd.read_parquet(p) for p in root.glob("*.parquet")])
        return led.set_index("exp_id")[cols].sort_index()

    serial_led = _by_id(serial_root)
    par_led = _by_id(par_root)
    pd.testing.assert_frame_equal(serial_led, par_led)
    # not a degenerate all-equal-because-nothing-accumulated pin: the cumulative charge
    # really did grow across siblings (4, 8, 12, 16 — the qs-u201 bug's own shape).
    assert sorted(serial_led["n_trials_effective"].tolist()) == [4, 8, 12, 16]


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


def test_run_queue_no_longer_refuses_parallel_when_the_batch_shares_a_ledger_family(  # type: ignore[no-untyped-def]
    tmp_path,
) -> None:
    """Same-family batch + ``n_jobs>1`` used to REFUSE outright (the PR #558 stopgap,
    ``SameFamilyParallelError``). qs-u201's real fix — ``run_experiment`` split into
    ``precompute_experiment`` (parallel) + ``finish_experiment`` (serial, queue-ordered
    ledger charge) — removed the reason that guardrail existed, so this is now a plain
    "it runs, both candidates land in the ledger" smoke test. The field-by-field
    parallel-equals-serial pin lives in
    ``test_run_queue_parallel_equals_serial_when_batch_shares_a_ledger_family`` above.
    """
    close = _close()
    batch = [
        AlphaDef(name="a", formula="-(close/close.shift(20)-1).rank(axis=1)", family="shared"),
        AlphaDef(
            name="b", formula="(close.shift(1)/close.shift(60)-1).rank(axis=1)", family="shared"
        ),
    ]
    results = run_queue(batch, providers=[_OHLCVFake(close)], ledger_root=tmp_path, n_jobs=2)
    assert len(results) == 2
    assert len(list(tmp_path.glob("*.parquet"))) == 2


def test_run_queue_same_family_still_runs_serially(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """n_jobs=1 on a same-family batch always worked — pinned independently of the n_jobs>1
    path above so a future regression in either path is caught in isolation."""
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
