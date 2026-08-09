"""Suite-wide wiring for the bars-baseline cache (quant.data.provision).

The suite is hermetic by convention — network is never hit. The one sanctioned
exception is tests marked ``baseline_data``: they exercise real end-to-end paths on
the research baseline, which lives in a gitignored local cache filled from the
remote source of truth (EODHD). With ``EODHD_API_KEY`` set (CI secret / local .env)
this hook provisions the cache ONCE per session — incremental, so an already-covered
cache fetches nothing — and the marked tests run against it. Without a usable key the
marked tests skip with the reason instead of failing on a missing local file: "usable"
covers both an absent key and one the vendor rejects (401/403 — qs-wm55), since neither
can fill the cache. Every other provisioning failure still propagates.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Generator

# Repo root — use this (or Path(__file__).resolve().parents[2] from a
# tests/<pkg>/test_*.py file) when loading research/, scripts/, config/, fixtures/.
# tests/fixtures/ stays at tests/fixtures (not per-package).
REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_ROOT = Path(__file__).resolve().parent

_provisioned = False
#: Set once the vendor has rejected the configured key: every later baseline_data test
#: skips with this reason instead of paying for the same 401 again.
_provision_skip: str | None = None

# Names seeded into the synthetic baseline fixture — a hermetic stand-in for the
# vendor cache so web/dashboard e2e tests run anywhere (no key, no network, no
# committed data). Includes AAPL because several API specs address it by symbol.
_SYNTHETIC_NAMES = (
    "AAPL",
    "MSFT",
    "SPY",
    "QQQ",
    "JPM",
    "XOM",
    "JNJ",
    "NVDA",
    "GOOGL",
    "META",
    "TLT",
    "GLD",
)


@pytest.fixture(scope="session")
def _synthetic_baseline_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the synthetic bars baseline once per session (12 names, 2018->2021H1)."""
    import numpy as np
    import pandas as pd

    from quant.core.symbols import Symbol
    from quant.data.storage.csv_store import CsvBarStore

    root = tmp_path_factory.mktemp("synthetic_baseline")
    store = CsvBarStore(root=root)
    idx = pd.date_range("2018-01-02", "2021-06-30", freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    for i, code in enumerate(_SYNTHETIC_NAMES):
        close = 100.0 * (1 + i / 10) * np.exp(np.cumsum(rng.normal(0.0003, 0.015, len(idx))))
        df = pd.DataFrame(
            {
                "ts": idx,
                "open": close * (1 + rng.normal(0, 0.002, len(idx))),
                "high": close * 1.01,
                "low": close * 0.99,
                "close": close,
                "volume": rng.integers(1e6, 5e6, len(idx)).astype(float),
            }
        )
        store.write_bars(Symbol(market="us", kind="stock", code=code), "1d", df)
    return Path(root)


@pytest.fixture
def synthetic_baseline_cache(
    _synthetic_baseline_root: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Point QUANT_DATA_CACHE at the synthetic baseline for the duration of a test."""
    from quant.config import settings

    monkeypatch.setenv("QUANT_DATA_CACHE", str(_synthetic_baseline_root))
    settings.cache_clear()
    yield _synthetic_baseline_root
    settings.cache_clear()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "nautilus: exercises the optional nautilus_trader integration "
        "(importorskip'd; deselectable with -m 'not nautilus').",
    )
    config.addinivalue_line(
        "markers",
        "baseline_data: reads the research bars baseline (the vendor-provisioned local "
        "cache — the only tests allowed to touch the network, and only to provision "
        "that cache when EODHD_API_KEY is set; skipped without the key). Keep these in "
        "tests/cli/test_cli.py: the lean CI baseline-remote job scopes collection there "
        "(no web/app extras) and fails loudly if the marker matches nothing.",
    )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, Any, Any]:
    """Second redaction layer: scrub the *rendered failure report*, not just the exception.

    ``quant.config.redact_exception_chain`` closes every credential that lives in an
    exception **message**. It cannot close the ones pytest prints from **frame arguments**,
    because those are not ours to rewrite: EODHD authenticates by query string, so the URL
    the request layer is holding contains the key in plaintext by construction, and pytest's
    long traceback style prints each frame's arguments.

    Measured against a real ``requests``+``urllib3`` connection failure (qs-e1nu.18 N1):
    the key appeared **14 times** in the rendered report — 2 in exception messages, which
    the chain redactor now removes, and 12 as frame arguments (urllib3's ``url``, requests'
    ``params``/``kwargs``, and the literal HTTP request bytes). This hook removes those 12.

    Scoped to pytest on purpose: CPython's own traceback printer renders source lines but
    *not* frame arguments, so an escaping exception in a script does not have this vector —
    pytest (and ``--showlocals``, and IDE debuggers) does.

    Only rewrites when the text actually changes, so an ordinary failure keeps its rich,
    coloured ``ExceptionChainRepr``; flattening every report to a plain string would be a
    real usability tax on a suite this size. The appended note keeps the rewrite honest: a
    test whose own subject *is* a token value should not have to guess why its diff looks
    edited.
    """
    report = yield
    longrepr = getattr(report, "longrepr", None)
    if longrepr is not None:
        from quant.config import redact_secrets

        text = str(longrepr)
        redacted = redact_secrets(text)
        if redacted != text:
            report.longrepr = (
                f"{redacted}\n\n[tests/conftest.py: credential-shaped values in this report "
                "were replaced with *** before display (qs-wm55 / qs-e1nu.18)]"
            )
    return report


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("baseline_data") is None:
        return
    from quant.config import settings

    settings.cache_clear()
    if not settings().eodhd_api_key:
        pytest.skip("baseline_data: EODHD_API_KEY not set (cache cannot be provisioned)")
    from quant.data.provision import BaselineAuthError, ensure_remote_baseline

    global _provisioned, _provision_skip
    if _provision_skip is not None:
        pytest.skip(_provision_skip)  # already established this session — don't re-ask the vendor
    if not _provisioned:
        try:
            ensure_remote_baseline()
        except BaselineAuthError as exc:
            if os.environ.get("QUANT_BASELINE_STRICT"):
                # The CI baseline job is the repo's ONLY dead-key detector (a Tuesday cron
                # canary). Skipping there would turn vendor-health monitoring green exactly
                # when it should scream, so that job opts out of the courtesy (qs-e1nu.15).
                raise
            # A key that is *present but rejected* (expired / rotated away — qs-08h7) leaves
            # the suite in exactly the situation "no key" describes: the cache cannot be
            # provisioned, so the marked tests have nothing to read. Before qs-wm55 this
            # escaped as a bare 401 and every baseline_data test reported ERROR — a red
            # suite for an expired invoice. Only auth failures convert: a corrupt payload
            # or an unreachable host still propagates, because a data problem that skips
            # itself away is worse than one that shouts.
            #
            # "rejected/unentitled": 401 and 403 are not the same diagnosis at this vendor —
            # EODHD answers 403 for a route the *plan* does not cover, with a perfectly valid
            # key (see the message in macro/sources/eodhd_indicator_src.py). Naming only
            # "rejected" would send the reader off to rotate a key that is fine.
            _provision_skip = (
                f"baseline_data: EODHD key rejected/unentitled ({exc.status}) — see qs-08h7"
            )
            pytest.skip(_provision_skip)
        _provisioned = True


@pytest.fixture(autouse=True)
def _isolated_canonical_ledger(tmp_path_factory, monkeypatch):  # type: ignore[no-untyped-def]
    """Point the canonical ledger at a throwaway dir for every test (qs-ldg / ADR-0009).

    ``family_history`` reads the canonical ledger even when a test writes to its own tmp root
    (the never-lenient rule: switching ledgers must never buy a cheaper multiple-testing
    charge). Without this fixture that rule would make the suite read the DEVELOPER'S real
    ~/.quant/ledger — tests would pass or fail depending on how much research that machine
    had done, and CI would disagree with local. Hermetic beats convenient: every test gets an
    empty canonical ledger unless it sets QUANT_LEDGER itself.
    """
    monkeypatch.setenv("QUANT_LEDGER", str(tmp_path_factory.mktemp("canonical_ledger")))


@pytest.fixture(autouse=True)
def _isolated_fill_log(tmp_path_factory, monkeypatch):  # type: ignore[no-untyped-def]
    """Point the realized-fill log at a throwaway file for every test (qs-ddil).

    Same bug class as the ledger fixture above: ``daily_flow``'s book path appends every
    ``FillTCA`` to ``research/ops/fills.jsonl``, which the cost-drift patrol re-estimates the
    committed cost tier from. A test run must not inject synthetic fills into a production
    measurement — nor read whatever the developer's last live run happened to leave there.
    """
    monkeypatch.setenv("QUANT_FILL_LOG", str(tmp_path_factory.mktemp("fill_log") / "fills.jsonl"))
