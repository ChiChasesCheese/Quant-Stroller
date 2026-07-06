"""Concurrency safety for the EODHD archiver — the pieces that make parallel pulls
safe: a token-bucket rate limiter (stay under EODHD's ~1000 req/min across all
workers) and a thread-safe daily budget (never overspend the quota under contention).

Loaded via importlib because scripts/ is not an importable package.
"""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "eodhd_archive", Path(__file__).resolve().parent.parent / "scripts" / "eodhd_archive.py"
)
assert _SPEC and _SPEC.loader
archive = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(archive)


class FakeClock:
    """Deterministic monotonic clock; sleep advances it (no real waiting)."""

    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_rate_limiter_spaces_calls_to_budget() -> None:
    clk = FakeClock()
    rl = archive.RateLimiter(60, now=clk.now, sleep=clk.sleep)  # 60/min = 1/sec
    # burst the full bucket instantly (no time passes)
    for _ in range(60):
        rl.acquire()
    assert clk.t == 0.0
    # the 61st must wait ~1s for a token to refill
    rl.acquire()
    assert clk.t == pytest.approx(1.0, abs=1e-6)


def test_budget_never_overspends_under_concurrency() -> None:
    budget = archive.Budget(api_key="", cap=100)
    granted = 0
    lock = threading.Lock()

    def worker() -> None:
        nonlocal granted
        for _ in range(50):
            try:
                budget.charge(1)
            except archive.BudgetExhaustedError:
                return
            with lock:
                granted += 1

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert budget.spent <= budget.cap  # hard ceiling honored under 16-way contention
    assert granted == budget.cap == 100  # exactly cap charges succeeded, no more


def test_run_pool_stops_and_raises_on_exhaustion(tmp_path: Path) -> None:
    budget = archive.Budget(api_key="", cap=3)
    arch = archive.Archiver(tmp_path, "", budget, workers=4)
    seen: list[int] = []

    def work(i: int) -> None:
        budget.charge(1)  # only 3 charges can succeed
        seen.append(i)

    with pytest.raises(archive.BudgetExhaustedError):
        arch._run_pool(range(100), work)
    assert len(seen) <= 3  # no work ran past the budget ceiling
