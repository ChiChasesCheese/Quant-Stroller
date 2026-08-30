"""Verdict-level golden master over the REAL vendor baseline (`.baseline_cache`), qs-e1nu.14.

``tests/integration/test_strategy_golden_e2e.py`` already pins the pipeline on a committed
3-name synthetic fixture, and ``tests/experiment/test_replay_decisions_golden.py`` already
replays every registered book off ``.baseline_cache`` — but it pins **weights**, not the
decision. Nothing pinned the thing a researcher actually reads: the verdict, the Sharpe, and
which gate objected. This file does, on 28 real large-cap US names over a fixed decade, so a
refactor that quietly moves a gate threshold, a cost, or the DSR charge fails here with a
number instead of passing everywhere and being noticed a quarter later.

**Why 28 names / 2010-2019.** Two independent reasons the numbers hold still while the cache
keeps growing: the window sits strictly INSIDE coverage at both ends (these names span
2004-01-02 -> 2026-07-27), and provisioning is append-only — ``ensure_remote_baseline`` goes
through the cache-first ``load_bars``, which fetches head/tail gaps ONLY and never rewrites a
row it already has. That second point is load-bearing and easy to miss, because ``close`` here
is the ADJUSTED total-return series: a full re-fetch WOULD move every historical bar (each new
dividend re-adjusts the past), so a golden on adjusted closes is stable because of how this
cache is filled, not because adjusted prices are inherently stable.

The 28 codes are the ones with complete, NaN-free coverage across the whole window AND declared
in ``config/baseline_universe.yaml``: ``clean_panel`` removes nothing (``n_removed == 0``,
``dropped == []``), so the cleaning layer is pinned in its identity case and any future removal
is unambiguously a behavior change.

**Why not the ``baseline_data`` marker** (the ticket originally said to use it). That marker's
hook (``tests/conftest.py::pytest_runtest_setup``) skips unconditionally when ``EODHD_API_KEY``
is absent *or rejected* — it never asks whether the cache is already hot. On any machine with a
warm 835-symbol cache and a dead key (i.e. this repo today, qs-08h7) the marker would skip this
file forever: zero protection, from a guard whose entire point is that real-data numbers stop
depending on a vendor key. It would also send the suite to the network, and the marker carries a
CI-scoping contract that pins marked tests to ``tests/cli/test_cli.py`` (``tests/README.md``).
So this file uses the repo's own in-house precedent instead —
``tests/experiment/test_replay_decisions_golden.py`` — and decides readiness LOCALLY: the cache
either has the 28 symbols or it does not, and if it does not we skip naming exactly what is
missing. Zero network either way.

**Running it.** ``resolve_baseline_root()`` reads ``QUANT_DATA_CACHE`` (default
``PROJECT_ROOT/.baseline_cache``), so from a git worktree — whose own ``.baseline_cache`` is
empty — point it at the primary checkout's cache::

    QUANT_DATA_CACHE=/path/to/quant/.baseline_cache uv run pytest tests/integration/test_baseline_golden.py

The CWD does not have to be the repo root; ``_financing_store_is_the_committed_series`` pins it
there for the duration of this module, and the reason is the one network hole this file could
otherwise open — see that fixture.

Regolding ritual (same as ``test_strategy_golden_e2e.py``): a red golden after a deliberate
change is a feature, not flake — regenerate with ``uv run python
tests/integration/test_baseline_golden.py``, update GOLDEN in the SAME PR, and write the reason
inline next to the value that moved. Never loosen a digest or a tolerance to make CI green:
every regold is a claim that the new numbers are MORE right, and it should read like one.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest

from quant.alpha.cross_section import (
    high_52w_score,
    low_vol_long,
    momentum_score,
    monthly_long,
    monthly_long_short,
)
from quant.core.symbols import Symbol
from quant.data.artifacts import clean_panel
from quant.data.macro.rates import short_rate_series
from quant.data.provision import resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The committed financing series ``short_rate_series`` must read. Still RELATIVE, but it is now
#: a statement about *this module's* CWD pin, not about the store's addressing: since qs-e1nu.31
#: ``MacroStore`` resolves relative roots against ``PROJECT_ROOT``, so the lookup itself no longer
#: has a CWD in it.
FINANCING_SERIES_CSV = Path("market_data") / "macro" / "UST3M.csv"

#: 28 US large caps with complete, NaN-free coverage over the whole golden window — and, just
#: as importantly, every one of them declared in ``config/baseline_universe.yaml``. That file is
#: THE basket ``ensure_remote_baseline()`` fills, so a name outside it is a name no correctly
#: provisioned machine will ever hold: a golden built on one can only ever run on the laptop
#: whose cache happened to accumulate it. (``GE`` and ``MMM`` were dropped for exactly that
#: reason — both sit in this repo's ad-hoc 835-symbol local cache, neither is in the universe.)
CODES = (
    "AAPL",
    "ABT",
    "BA",
    "CAT",
    "CSCO",
    "CVX",
    "DIS",
    "HD",
    "HON",
    "IBM",
    "INTC",
    "JNJ",
    "JPM",
    "KO",
    "LMT",
    "MCD",
    "MRK",
    "MSFT",
    "NKE",
    "ORCL",
    "PEP",
    "PFE",
    "PG",
    "T",
    "UNH",
    "VZ",
    "WMT",
    "XOM",
)
START, END = "2010-01-01", "2019-12-31"

#: ``(signal_fn, lookback, holding)`` per pinned case. Chosen to span the outcome space rather
#: than to look good: one PASS and two REJECTs, a long-only book and a dollar-neutral L/S,
#: gate severities covering ok / warn / fail. ``high_52w_long`` is the most valuable pin of the
#: three — a perfectly healthy 0.93 Sharpe that ``deflated_sharpe`` still rejects. Any change
#: that relaxes the multiple-testing charge flips it to PASS and this golden screams.
CASES: dict[str, tuple[object, int, int]] = {
    "low_vol_long": (lambda b: low_vol_long(b["close"]), 60, 21),
    "momentum_12_1_ls": (lambda b: monthly_long_short(momentum_score(b["close"])), 252, 21),
    "high_52w_long": (lambda b: monthly_long(high_52w_score(b["close"])), 252, 21),
}

REGOLD = (
    "\nIntentional change? Regenerate with `uv run python "
    "tests/integration/test_baseline_golden.py`, update GOLDEN in this same PR, and say WHY "
    "inline next to the value that moved. Never loosen a golden just to pass CI."
)

GOLDEN = {
    # --- financing input: the committed UST3M series, read over the panel's own index. Pinned
    # because the per-case rates below are means over the (later, shorter) OOS window, so this
    # is the one number that says "the whole decade resolved off the committed CSV". A network
    # refetch or an edited CSV moves it; see the fixture for why neither can happen silently.
    "financing/source": "ust3m",
    "financing/mean_rate_over_panel": 0.005734,
    # --- input layer: the slice of the real vendor cache these verdicts are computed on.
    # A move here means the CACHE moved (revision, re-adjustment, a changed store read
    # contract), which invalidates every number below; a move below with this green means the
    # LOGIC moved. Keeping the two signals apart is the whole point of the split.
    "panel/close": "c9d05bc9bd647fc2",
    "panel/shape": (2516, 28),
    "panel/first_ts": "2010-01-04",
    "panel/last_ts": "2019-12-31",
    "panel/nan_cells": 0,
    # the identity case of the cleaning layer: these 28 names need no repair over this window
    "panel/n_removed": 0,
    "panel/dropped": [],
    # --- decision layer: verdict / Sharpe / financing / ordered gate severities per case.
    #
    # low_vol_long: the one PASS. Long-only (net ~+1.0), so it pays financing, and its
    # report_beta_dominated is WARN — a low-vol long book IS substantially market beta, and the
    # advisory says so without blocking.
    "low_vol_long/verdict": "PASS",
    "low_vol_long/sharpe": 1.044967,
    "low_vol_long/financing_rate": 0.010748,
    "low_vol_long/financing_source": "explicit",
    "low_vol_long/severities": [
        ("data_quality", "ok"),
        ("truncation_invariance", "ok"),
        ("deflated_sharpe", "ok"),
        ("crowding", "ok"),
        ("scoring_coverage", "ok"),
        ("realized_beta", "ok"),
        ("report_beta_dominated", "warn"),
        ("financing_disclosure", "ok"),
    ],
    # momentum_12_1_ls: dollar-neutral long/short, so |net exposure| <= NET_EXPOSURE_TOL and the
    # charge is skipped by CONSTRUCTION ("self-financing", rate 0.0) rather than by exemption —
    # the one case here that proves the financing seam distinguishes the two. Negative Sharpe:
    # 12-1 momentum on 28 US large caps over 2010-2019 genuinely did not work, and an honest
    # REJECT is as much a golden as a PASS.
    "momentum_12_1_ls/verdict": "REJECT",
    "momentum_12_1_ls/sharpe": -0.525339,
    "momentum_12_1_ls/financing_rate": 0.0,
    "momentum_12_1_ls/financing_source": "self-financing",
    "momentum_12_1_ls/severities": [
        ("data_quality", "ok"),
        ("truncation_invariance", "ok"),
        ("deflated_sharpe", "fail"),
        ("crowding", "ok"),
        ("scoring_coverage", "ok"),
        ("realized_beta", "ok"),
        # "ok", not "warn": a dollar-neutral book is not beta-dominated, so the same advisory
        # that warns on the two long books stays quiet here.
        ("report_beta_dominated", "ok"),
        ("financing_disclosure", "ok"),
    ],
    # high_52w_long: THE near-threshold pin. 0.93 Sharpe — a number most researchers would ship
    # — and deflated_sharpe rejects it anyway. This is the row that catches a loosened DSR.
    "high_52w_long/verdict": "REJECT",
    "high_52w_long/sharpe": 0.926525,
    "high_52w_long/financing_rate": 0.010748,
    "high_52w_long/financing_source": "explicit",
    "high_52w_long/severities": [
        ("data_quality", "ok"),
        ("truncation_invariance", "ok"),
        ("deflated_sharpe", "fail"),
        ("crowding", "ok"),
        ("scoring_coverage", "ok"),
        ("realized_beta", "ok"),
        ("report_beta_dominated", "warn"),
        ("financing_disclosure", "ok"),
    ],
}


def _digest(df: pd.DataFrame | pd.Series) -> str:
    """Same recipe as ``test_strategy_golden_e2e._digest`` — round to 1e-8, then hash."""
    frame = df.to_frame() if isinstance(df, pd.Series) else df
    hashed = pd.util.hash_pandas_object(frame.round(8).fillna(0.0), index=True)
    return hashlib.sha256(hashed.to_numpy().tobytes()).hexdigest()[:16]


def _missing_codes() -> list[str]:
    """Which of ``CODES`` have no bars in the local baseline cache (empty list = ready)."""
    root = resolve_baseline_root()
    return [c for c in CODES if not (root / "us" / "stock" / c / "1d" / "bars.csv").exists()]


@pytest.fixture(scope="module", autouse=True)
def _financing_store_is_the_committed_series() -> Iterator[None]:
    """Pin the CWD to the repo root. Runs FIRST. Belt-and-braces since qs-e1nu.31.

    ``run_experiment`` charges financing through ``quant.data.macro.rates.short_rate_series``,
    which used to build ``MacroStore(root="market_data/macro")`` — a RELATIVE path, resolved
    against the CWD. From the repo root that was the committed ``UST3M.csv`` (1970->2037) and a
    pure cache hit. From ANY other CWD the store was a fresh empty directory that ``MacroStore``
    happily ``mkdir``'d, and ``load_macro`` then filled it **from the network** — measured, not
    theorized: running this file from ``/tmp`` created ``/tmp/market_data/macro/UST3M.csv``
    (114KB) and every pinned Sharpe drifted, because the refetched series is not the committed
    one.

    That is fixed at the source now — ``MacroStore`` anchors relative roots at ``PROJECT_ROOT``
    and ``short_rate_series`` is cache-only unless a caller passes ``allow_network=True``
    (probe: ``tests/probes/test_qs_e1nu_31.py``). The CWD pin stays anyway: this module also
    resolves ``FINANCING_SERIES_CSV`` relative to the CWD, and a golden over real data is the
    wrong place to depend on how the caller invoked pytest.

    Note what this does NOT rely on: the ``source`` label. Before qs-e1nu.31
    ``short_rate_series`` returned ``"ust3m"`` for the refetched series too — the label said
    which SERIES answered, not which STORE did, so it could not detect this on its own. The
    value can, which is why ``financing/mean_rate_over_panel`` and the per-case
    ``financing_rate`` are pinned.
    """
    committed = REPO_ROOT / FINANCING_SERIES_CSV
    assert committed.is_file(), (
        f"committed financing series missing at {committed} — it is checked in, so its absence "
        "is a repo problem, not an environment one"
    )
    prev = Path.cwd()
    os.chdir(REPO_ROOT)
    try:
        yield
    finally:
        os.chdir(prev)


@pytest.fixture(scope="module", autouse=True)
def _require_baseline_cache() -> None:
    """Skip — with the missing names in the reason — when the cache is not provisioned here.

    Deliberately does NOT try to fill it: no key is consulted, no request is made, so this file
    is hermetic on every machine. That is the difference from the ``baseline_data`` marker (see
    the module docstring): readiness is a property of the DISK, not of a credential, and a warm
    cache with a dead key must run these assertions rather than skip them away.
    """
    missing = _missing_codes()
    if missing:
        pytest.skip(
            f"baseline golden: {len(missing)}/{len(CODES)} symbols absent from "
            f"{resolve_baseline_root()} (missing: {', '.join(missing)}) — provision the cache, "
            f"or point QUANT_DATA_CACHE at a checkout that already has it"
        )


@pytest.fixture(scope="module")
def golden_panel(_require_baseline_cache: None) -> pd.DataFrame:
    """The cleaned close panel every assertion below is computed on (read once per module)."""
    return _clean_close_panel()


def _clean_close_panel() -> pd.DataFrame:
    return clean_panel(_raw_close_panel())[0]


def _raw_close_panel() -> pd.DataFrame:
    store = CsvBarStore(root=resolve_baseline_root())
    cols = {
        c: store.read_bars(Symbol.parse(f"us.stock.{c}"), "1d").set_index("ts")["close"]
        for c in CODES
    }
    return pd.DataFrame(cols).sort_index().loc[START:END]


def test_input_panel_frozen(golden_panel: pd.DataFrame) -> None:
    """The INPUT signal: did the cache slice these verdicts are computed on move?

    Split out from the verdict tests on purpose — when both are red the input moved, when only
    the verdicts are red the logic moved while the input provably did not.
    """
    cleaned, n_removed, dropped = clean_panel(_raw_close_panel())
    got = {
        "panel/close": _digest(cleaned),
        "panel/shape": tuple(cleaned.shape),
        "panel/first_ts": str(cleaned.index.min().date()),
        "panel/last_ts": str(cleaned.index.max().date()),
        "panel/nan_cells": int(cleaned.isna().to_numpy().sum()),
        "panel/n_removed": n_removed,
        "panel/dropped": dropped,
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"baseline cache slice changed: {got}{REGOLD}"
    assert golden_panel.equals(cleaned)


def test_financing_input_frozen(golden_panel: pd.DataFrame) -> None:
    """The OTHER input: the short rate the verdicts below are charged at.

    Third failure signal, deliberately separate from the panel and the verdicts. The financing
    charge is worth ~0.2-0.4 of Sharpe on a fully-invested book (``sharpe_cost_of``), so a rate
    that moved without the panel moving explains a whole column of drifted Sharpes at a glance
    instead of looking like a gate regression. What keeps ``uv run pytest`` from a subdirectory
    from turning into a vendor request is qs-e1nu.31 (the store is repo-anchored and this read
    is cache-only); the path assertion below is kept as a second, cheaper signal.
    """
    # Kept BEFORE the call: pre-qs-e1nu.31 an assertion after the fact could only report damage
    # already done, since the vendor request happened inside the call.
    assert FINANCING_SERIES_CSV.is_file(), (
        f"{FINANCING_SERIES_CSV} does not resolve from CWD {Path.cwd()} — the committed "
        "financing series is missing or this module's CWD pin stopped working"
    )
    rate, source = short_rate_series(golden_panel.index)
    got = {
        "financing/source": source,
        "financing/mean_rate_over_panel": round(float(rate.mean()), 6),
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"financing input changed: {got}{REGOLD}"


@pytest.mark.parametrize("case", sorted(CASES))
def test_experiment_verdict_golden(case: str, golden_panel: pd.DataFrame, tmp_path: Path) -> None:
    """The decision itself: verdict, Sharpe, what financing was charged, which gates objected.

    ``n_trials=1`` + ``use_ledger_trials=False`` pin the multiple-testing charge locally (the
    autouse ledger fixture in ``tests/conftest.py`` already isolates the canonical ledger), so
    the verdict depends on the code under test and the frozen panel — not on how much research
    the machine happens to have done.
    """
    signal_fn, lookback, holding = CASES[case]
    res = run_experiment(
        signal_fn,  # type: ignore[arg-type]
        {"close": golden_panel},
        family=f"baseline_golden_{case}",
        lookback=lookback,
        holding=holding,
        n_trials=1,
        ledger_root=tmp_path,
        fee_bps=10.0,
        exp_id=f"baseline_golden_{case}",
        use_ledger_trials=False,
    )
    financing = res.detail["financing"]
    got = {
        f"{case}/verdict": res.verdict,
        f"{case}/sharpe": round(res.sharpe, 6),
        f"{case}/financing_rate": round(float(financing["rate"]), 6),
        f"{case}/financing_source": financing["source"],
        f"{case}/severities": [(g.name, g.severity.value) for g in res.gates],
    }
    want = {k: GOLDEN[k] for k in got}
    assert got == want, f"{case}: experiment decision changed: {got}{REGOLD}"


if __name__ == "__main__":  # regold: uv run python tests/integration/test_baseline_golden.py
    import tempfile

    # Same CWD pin the fixture applies. Pre-qs-e1nu.31 regolding from elsewhere would refetch
    # UST3M and bake network numbers into the file — the one way a golden is worse than none.
    os.chdir(REPO_ROOT)
    missing_now = _missing_codes()
    if missing_now:
        raise SystemExit(
            f"cannot regold: {len(missing_now)} symbols missing from {resolve_baseline_root()} "
            f"({', '.join(missing_now)}) — set QUANT_DATA_CACHE"
        )
    _raw = _raw_close_panel()
    _cleaned, _n_removed, _dropped = clean_panel(_raw)
    _rate, _src = short_rate_series(_cleaned.index)
    print("GOLDEN = {")
    print(f'    "financing/source": "{_src}",')
    print(f'    "financing/mean_rate_over_panel": {round(float(_rate.mean()), 6)},')
    print(f'    "panel/close": "{_digest(_cleaned)}",')
    print(f'    "panel/shape": {tuple(_cleaned.shape)},')
    print(f'    "panel/first_ts": "{_cleaned.index.min().date()}",')
    print(f'    "panel/last_ts": "{_cleaned.index.max().date()}",')
    print(f'    "panel/nan_cells": {int(_cleaned.isna().to_numpy().sum())},')
    print(f'    "panel/n_removed": {_n_removed},')
    print(f'    "panel/dropped": {_dropped},')
    _root = Path(tempfile.mkdtemp(prefix="regold_baseline_golden_"))
    for _case, (_fn, _lookback, _holding) in CASES.items():
        _res = run_experiment(
            _fn,  # type: ignore[arg-type]
            {"close": _cleaned},
            family=f"baseline_golden_{_case}",
            lookback=_lookback,
            holding=_holding,
            n_trials=1,
            ledger_root=_root / _case,
            fee_bps=10.0,
            exp_id=f"baseline_golden_{_case}",
            use_ledger_trials=False,
        )
        _fin = _res.detail["financing"]
        print(f'    "{_case}/verdict": "{_res.verdict}",')
        print(f'    "{_case}/sharpe": {round(_res.sharpe, 6)},')
        print(f'    "{_case}/financing_rate": {round(float(_fin["rate"]), 6)},')
        print(f'    "{_case}/financing_source": "{_fin["source"]}",')
        print(f'    "{_case}/severities": {[(g.name, g.severity.value) for g in _res.gates]},')
    print("}")
