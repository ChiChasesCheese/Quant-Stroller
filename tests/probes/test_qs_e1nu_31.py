"""The macro-store root of `short_rate_series` used to be a **relative path**, so verdict numbers
followed the cwd (qs-e1nu.31).

**Fixed -- this file has gone from a claim to a regression guard** (the strict xfail has been
removed; see "The fix" at the end).

`quant.data.macro.rates.short_rate_series` used to build `MacroStore(root="market_data/macro")` --
a relative path, resolved against the **cwd**; `MacroStore.__init__` would also **mkdir** it, and
then `load_macro` would find the store empty and **fetch from the network**. Its caller is
`run_experiment` (`harness.py:640`), so **every Sharpe was decided by this cwd**.

qs-e1nu.14 (#660) measured it once against the real vendor: running from `/tmp` created
`/tmp/market_data/macro/UST3M.csv` (114KB), the mean financing rate went from **0.005739** to
**0.000555**, and every Sharpe moved with it. That 0.005739 was measured over a 2010-2019
**B-day calendar index** (2607 days, i.e. `IDX` below); GOLDEN's `financing/mean_rate_over_panel`
runs over the golden panel's **own 2516 trading days** and its value is **0.005734**. One UST3M
series, two indexes -- do not mix them up.

The sneakiest part is the third: with a network re-fetch, `short_rate_series` **still returns
`source="ust3m"`** -- the label says "which **series** answered", not "which **store** it was read
from", so a guard like `assert source == "ust3m"` passes just the same on a re-fetch, and #660
could only infer it backwards from "the number moved while the label did not".

(That the label never reaches the ledger is a separate matter: `harness.py:640` does
`_rate, _ = short_rate_series(...)` and throws it away, so `financing_source` always records
`"explicit"` -- filed as qs-e1nu.33, out of scope for this ticket.)

**The probe does not touch the network**: the vendor seam (`ingest.default_macro_source`) is
replaced by a counting stub that returns a deliberately different UST3M (flat 4.25%). A stub call
= "it would have gone to the network". There is also a socket guard (see `_no_network`) that turns
"zero network" from a promise into an observable fact. Measured in this file (unfixed state, the
version at `git show dbb3a9cb`):
    from the repo root  mean_rate=0.005739  source='ust3m'  vendor_calls=0
    from a temp cwd     mean_rate=0.042500  source='ust3m'  vendor_calls=1  and market_data/macro/
                        was created
The label is 'ust3m' on both sides, so a guard like `assert source == "ust3m"` stays green on a
re-fetch.

**The fix** (three places, all in the layer under test rather than in callers): `MacroStore`
anchors a relative root to `PROJECT_ROOT` and defers mkdir to the write path; `load_macro` /
`macro_panel` gain `offline=` (no source built, no fetch, no envelope recorded);
`short_rate_series` defaults to offline, and only with an explicit `allow_network=True` **and** the
store's fetch envelope really being extended does the label become `ust3m:network`.

Note why the second arm has to build an empty store itself: the fetch envelope recorded by the
committed store is 1970-01-01..2037-02-27, and any index a caller in the repo can build falls
inside it => `_gaps` is always empty => even with `allow_network=True` it **never really
fetches** and the label stays `ust3m`. So the `ust3m:network` path is unreachable in production;
only a store whose envelope does not cover the window (in practice, a hand-built empty store)
reaches it.
"""

from __future__ import annotations

import os
import socket
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest

import quant.data.macro.ingest as ingest
from quant.data.macro.base import MACRO_COLS
from quant.data.macro.rates import short_rate_series
from quant.data.macro.store import MacroStore

if TYPE_CHECKING:  # pragma: no cover - for typing only
    from collections.abc import Iterator

#: Verdict window: the index of the baseline golden panel itself (2010-2019 business days).
IDX = pd.date_range("2010-01-04", "2019-12-31", freq="B", tz="UTC")

#: Mean over **this B-day calendar index `IDX`** (2607 days) when delegating to the committed
#: `market_data/macro/UST3M.csv`. This is **not** the number the #660 GOLDEN pins -- that pin goes
#: over the golden panel's own index (2516 trading days), with value 0.005734
#: (`tests/integration/test_baseline_golden.py:147`, unchanged since `cdb2633a`).
#: One UST3M series, two different indexes, 5.4e-06 apart: mixing them up would make "the number
#: did not move" point at the wrong object.
COMMITTED_MEAN_RATE = 0.005739

#: The flat curve (percent) the stub vendor returns. Deliberately equal neither to the real
#: series' mean nor to `DEFAULT_ANNUAL_RATE` (4%) -- otherwise "the number did not move" might
#: just mean both degraded to the fallback.
_STUB_PERCENT = 4.25

REPO_ROOT = Path(__file__).resolve().parents[2]


class _NetworkReachedError(RuntimeError):
    """Any real egress inside the probe must blow up, not just make it quietly slower."""


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make "zero network" observable: any real connect immediately raises `_NetworkReachedError`.

    The vendor stub blocks the egress points **this repo knows about**; this guard blocks all the
    others. The division of labour is deliberate -- the stub tells us "it would have fetched from
    the network", the guard ensures "it actually did not".
    """

    def _boom(*args: object, **kwargs: object) -> None:
        raise _NetworkReachedError(f"the probe tried to reach the network: {args!r}")

    monkeypatch.setattr(socket.socket, "connect", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)


class _CountingStubVendor:
    """A counting stub on the vendor seam: one call = one real fetch in the unfixed state."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        self.calls.append(tuple(series_ids))
        dates = pd.date_range(start, end, freq="D", tz="UTC")
        return pd.DataFrame({"series_id": series_ids[0], "date": dates, "value": _STUB_PERCENT})[
            MACRO_COLS
        ]


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> _CountingStubVendor:
    stub = _CountingStubVendor()
    monkeypatch.setattr(ingest, "default_macro_source", lambda: stub)
    return stub


@contextmanager
def _cwd(path: Path) -> Iterator[None]:
    prev = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


@dataclass(frozen=True)
class _Run:
    mean: float
    source: str
    vendor_calls: int
    polluted: bool


def _resolve_from(cwd: Path, vendor: _CountingStubVendor) -> _Run:
    """Resolve the short rate once from `cwd` and record four observables."""
    before = len(vendor.calls)
    with _cwd(cwd):
        rate, source = short_rate_series(IDX)
    return _Run(
        mean=float(rate.mean()),
        source=source,
        vendor_calls=len(vendor.calls) - before,
        polluted=(cwd / "market_data" / "macro").is_dir(),
    )


# --------------------------------------------------------------------------------------
# Claims
# --------------------------------------------------------------------------------------


def test_a_foreign_cwd_does_not_reach_for_a_vendor(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """(a) Zero network: the short rate on the verdict path must not go ask the vendor just
    because the cwd changed."""
    assert _resolve_from(tmp_path, vendor).vendor_calls == 0


def test_a_foreign_cwd_is_not_polluted(vendor: _CountingStubVendor, tmp_path: Path) -> None:
    """(b) No litter: running a batch from someone else's directory must not grow a
    market_data/ in that directory."""
    run = _resolve_from(tmp_path, vendor)
    assert not (tmp_path / "market_data").exists(), (
        f"{tmp_path}/market_data was created (store dir={run.polluted})"
    )


def test_the_resolved_rate_is_cwd_independent(vendor: _CountingStubVendor, tmp_path: Path) -> None:
    """(c) The number does not move: for the same index, wherever it runs from, the committed
    series' rate must be resolved."""
    foreign = _resolve_from(tmp_path, vendor)
    assert round(foreign.mean, 6) == COMMITTED_MEAN_RATE


def test_the_label_cannot_stay_silent_while_the_number_moves(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """Guard honesty: the number moving while the label does not is the property that makes
    `assert source == "ust3m"` mute.

    This one is weaker than the previous and also more change-tolerant: any fix must leave a
    trace of a "re-fetch" in **the label or the number**.
    """
    repo = _resolve_from(REPO_ROOT, vendor)
    foreign = _resolve_from(tmp_path, vendor)
    assert foreign.mean == repo.mean or foreign.source != repo.source, (
        f"the number drifted from {repo.mean} to {foreign.mean}, "
        f"while the label is {repo.source!r} on both sides"
    )


def test_the_source_label_distinguishes_cache_from_network(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """Second acceptance criterion: `source` must be able to tell a "cache hit" from a "network
    fetch".

    Two-arm comparison -- the committed store (necessarily a cache hit) against an empty store +
    explicit permission to use the network (necessarily answered by the vendor).
    """
    cached_rate, cached_source = short_rate_series(IDX)
    fetched_rate, fetched_source = short_rate_series(
        IDX, store=MacroStore(root=tmp_path / "scratch"), allow_network=True
    )

    assert len(vendor.calls) == 1, "only the second arm should ask the vendor"
    assert cached_source != fetched_source
    assert cached_source == "ust3m"
    assert round(float(cached_rate.mean()), 6) == COMMITTED_MEAN_RATE
    assert round(float(fetched_rate.mean()), 6) == round(_STUB_PERCENT / 100.0, 6)


def test_run_experiment_is_cwd_invariant_and_offline(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """First acceptance criterion, end to end: running `run_experiment` from any cwd leaves the
    number unchanged and touches no network.

    Synthetic panel (no dependence on the baseline cache, so this never degrades to a skip). The
    same thing on real data is pinned by the verdict pin in
    `tests/integration/test_baseline_golden.py`.
    """
    from quant.experiment.harness import run_experiment

    rng = np.random.default_rng(0)
    idx = pd.date_range("2015-01-01", periods=760, freq="B", tz="UTC")
    codes = [f"S{i}" for i in range(6)]
    close = pd.DataFrame(
        100.0 * (1.0 + rng.normal(0.0004, 0.011, size=(len(idx), len(codes)))).cumprod(axis=0),
        index=idx,
        columns=codes,
    )

    def _signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return bundle["close"].pct_change(20)

    def _run(cwd: Path, ledger_root: Path) -> tuple[object, ...]:
        with _cwd(cwd):
            res = run_experiment(
                _signal,
                {"close": close},
                family="qs_e1nu_31_cwd_invariance",
                lookback=20,
                holding=5,
                n_trials=1,
                ledger_root=ledger_root,
                fee_bps=10.0,
                exp_id="qs_e1nu_31_cwd_invariance",
                use_ledger_trials=False,
            )
        return (
            res.verdict,
            round(res.sharpe, 10),
            round(float(res.detail["financing"]["rate"]), 10),
        )

    from_repo = _run(REPO_ROOT, tmp_path / "ledger_a")
    from_foreign = _run(tmp_path, tmp_path / "ledger_b")

    assert from_repo == from_foreign
    assert vendor.calls == []
    assert not (tmp_path / "market_data").exists()


# --------------------------------------------------------------------------------------
# Positive controls -- every "did not happen" assertion above must first prove it **can** see
# "it happened"
# --------------------------------------------------------------------------------------


def test_the_vendor_counter_counts_a_real_fetch_positive_control(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """Control (a): the counter is not dead -- a normal `load_macro` on an empty store really
    increments it."""
    store = MacroStore(root=tmp_path / "empty_store")
    df = ingest.load_macro(["UST3M"], datetime(2015, 1, 1), datetime(2015, 6, 30), store=store)

    assert len(vendor.calls) == 1
    assert not df.empty


def test_the_pollution_detector_sees_a_real_store_positive_control(tmp_path: Path) -> None:
    """Control (b): the detector watches the right path -- really build a store there and it
    must see it."""
    assert not (tmp_path / "market_data").exists()

    MacroStore(root=tmp_path / "market_data" / "macro").write(
        pd.DataFrame(
            {
                "series_id": ["UST3M"],
                "date": [pd.Timestamp("2015-01-02", tz="UTC")],
                "value": [0.02],
            }
        )[MACRO_COLS]
    )

    assert (tmp_path / "market_data" / "macro").is_dir()


def test_the_committed_store_answers_offline_positive_control(
    vendor: _CountingStubVendor,
) -> None:
    """Control (c): running from the repo root is **already** a zero-network cache hit, and gives
    0.005739 on `IDX`.

    Without this one, "the two arms' numbers are equal" could also be because both arms degraded
    to the 4% fallback -- and then the probe would be measuring something else (the lesson of
    qs-ge8a).
    """
    run = _resolve_from(REPO_ROOT, vendor)

    assert run.vendor_calls == 0
    assert run.source == "ust3m"
    assert round(run.mean, 6) == COMMITTED_MEAN_RATE
    assert round(run.mean, 6) != round(_STUB_PERCENT / 100.0, 6)


def test_the_network_guard_actually_fires_positive_control() -> None:
    """Control: `_no_network` is not decoration -- a real connect must blow up.

    Without this one, "zero network" is only a promise: a guard that never fires looks exactly
    like no guard at all.
    """
    with pytest.raises(_NetworkReachedError):
        socket.create_connection(("example.invalid", 80))

    with pytest.raises(_NetworkReachedError):
        socket.socket().connect(("example.invalid", 80))
