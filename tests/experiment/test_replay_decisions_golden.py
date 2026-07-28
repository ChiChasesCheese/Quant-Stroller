"""CI guard: every registered book's decision sequence still matches its committed golden.

Registry-driven (mirrors ``tests/strategy/test_contract_is_universal.py``'s pattern), so a book
added tomorrow is covered automatically instead of by nothing. Data comes read-only from the
local ``.baseline_cache`` (``research/gen_golden_decisions.py``, hermetic — zero network); if a
needed symbol file is missing this tries ``ensure_remote_baseline()`` once and SKIPS (not fails)
when that also can't provision (no ``EODHD_API_KEY``), same convention as the ``baseline_data``
marker in ``tests/conftest.py`` — just evaluated locally instead of importing that marker's
CI-scoping contract (``tests/README.md``: baseline_data tests are collected from
``tests/cli/test_cli.py`` by the dedicated remote-baseline job; this file's assertion is a
different thing — "does replay still match golden", not "does the vendor fetch still work" — so
it stays under ``tests/experiment`` where the rest of qs-x8s7 lives).

A failure here means a book's decisions changed — which is either a real, deliberate signal
change (regenerate the golden with ``research/gen_golden_decisions.py`` and say so in the PR) or
exactly the regression this whole ticket exists to catch.
"""

from __future__ import annotations

import pytest

from quant.experiment.replay_decisions import diff_sequences, read_jsonl
from quant.papertrack.books import BOOK_REGISTRY
from quant.papertrack.golden_decisions import golden_path, replay_for_golden


def _baseline_cache_ready() -> bool:
    """True once every registered book's universe has bars in the local cache."""
    from quant.data.provision import resolve_baseline_root

    root = resolve_baseline_root()
    for build in BOOK_REGISTRY.values():
        spec = build()
        for code in spec.universe:
            if not (
                root
                / spec.market.split(".")[0]
                / spec.market.split(".")[1]
                / code
                / "1d"
                / "bars.csv"
            ).exists():
                return False
    return True


@pytest.fixture(scope="module", autouse=True)
def _ensure_baseline_cache() -> None:
    if _baseline_cache_ready():
        return
    from quant.data.provision import ensure_remote_baseline

    try:
        ensure_remote_baseline()
    except RuntimeError as exc:
        pytest.skip(
            f"replay-decisions golden: baseline cache unavailable and unprovisionable ({exc})"
        )
    if not _baseline_cache_ready():
        pytest.skip(
            "replay-decisions golden: baseline cache still missing symbols after provisioning attempt"
        )


@pytest.mark.parametrize("book", sorted(BOOK_REGISTRY))
def test_replay_matches_committed_golden(book: str) -> None:
    path = golden_path(book)
    if not path.exists():
        pytest.fail(
            f"no golden fixture at {path} — run `uv run python research/gen_golden_decisions.py` "
            f"and commit the result before this book can be CI-guarded"
        )
    golden = read_jsonl(path)
    fresh = replay_for_golden(book)
    diff = diff_sequences(golden, fresh)  # weight_atol=0.0 default: exact match required
    assert diff.ok, f"{book}: replay diverged from golden ({diff.kind.value}) — {diff.detail}"
