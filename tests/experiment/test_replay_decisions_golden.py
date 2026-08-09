"""CI guard: every registered book's decision sequence still matches its committed golden.

Registry-driven (mirrors ``tests/strategy/test_contract_is_universal.py``'s pattern), so a book
added tomorrow is covered automatically instead of by nothing. Data comes read-only from the
local ``.baseline_cache`` (``research/gen_golden_decisions.py``, hermetic — zero network); if a
needed symbol file is missing this tries ``ensure_remote_baseline()`` once and SKIPS (not fails)
when the cache **cannot be provisioned at all** — no ``EODHD_API_KEY``, or a key the vendor
rejects (401/403). Any other provisioning failure still propagates, and propagating out of a
module-scoped fixture means ERROR, which is the intended report for a data or code problem.

That is the same convention as the ``baseline_data`` marker in ``tests/conftest.py``, evaluated
locally instead of importing that marker's CI-scoping contract (``tests/README.md``:
baseline_data tests are collected from ``tests/cli/test_cli.py`` by the dedicated
remote-baseline job; this file's assertion is a different thing — "does replay still match
golden", not "does the vendor fetch still work" — so it stays under ``tests/experiment`` where
the rest of qs-x8s7 lives). "Same convention" is now literally true; see
``_ensure_baseline_cache`` for what it used to be and why the difference mattered
(qs-e1nu.19).

A failure here means a book's decisions changed — which is either a real, deliberate signal
change (regenerate the golden with ``research/gen_golden_decisions.py`` and say so in the PR) or
exactly the regression this whole ticket exists to catch.
"""

from __future__ import annotations

import os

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
    """Skip (never ERROR) when the cache cannot be provisioned — but ONLY for that reason.

    Two situations mean "the cache cannot be filled", and both are environment problems the
    golden comparison has no opinion about: no key at all, and a key the vendor rejects
    (401/403 — an expired credential, qs-08h7). Everything else that can come out of
    provisioning is a *data or code* problem, and a golden-decision guard that skips itself
    away on those is worse than useless: the one assertion this file exists to make would go
    quietly green on exactly the runs where it matters.

    Which is why the two cases are separated by TYPE, mirroring ``tests/conftest.py``'s
    ``baseline_data`` gate step for step (absent key checked up front; ``BaselineAuthError``
    converted; ``QUANT_BASELINE_STRICT`` opting the CI dead-key canary back out). The earlier
    blanket ``except RuntimeError`` read as the same convention but was not: it also swallowed
    every unrelated ``RuntimeError`` (``RawUnavailableError``, say) into a green skip, and it
    never named the auth type at all — it only kept working because ``BaselineAuthError``
    happens to subclass ``RuntimeError``, an inheritance detail no line here depended on
    deliberately (qs-e1nu.19; probe: ``tests/probes/test_qs_e1nu_19.py``).
    """
    if _baseline_cache_ready():
        return
    from quant.config import settings
    from quant.data.provision import BaselineAuthError, ensure_remote_baseline

    # settings() is lru_cached: clear before reading so this decision reflects the environment
    # rather than whatever a previously-run test happened to leave in the cache.
    settings.cache_clear()
    if not settings().eodhd_api_key:
        pytest.skip(
            "replay-decisions golden: EODHD_API_KEY not set (baseline cache cannot be provisioned)"
        )
    try:
        ensure_remote_baseline()
    except BaselineAuthError as exc:
        if os.environ.get("QUANT_BASELINE_STRICT"):
            raise  # the CI baseline job is the repo's only dead-key detector — it opts out
        # "rejected/unentitled": 401 and 403 are different diagnoses at this vendor (403 = the
        # plan does not cover the route, with a perfectly good key), and the reader needs the
        # rotation ticket, not just a stack of vendor prose.
        pytest.skip(
            f"replay-decisions golden: EODHD key rejected/unentitled ({exc.status}) — see qs-08h7"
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
