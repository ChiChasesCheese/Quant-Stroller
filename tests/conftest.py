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

import dataclasses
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


#: Appended to any piece of a report this hook rewrites. A test whose own subject *is* a
#: token value should not have to guess why its diff looks edited.
_REDACTION_NOTE = "[tests/conftest.py: credential-shaped values redacted (qs-wm55 / qs-e1nu.18)]"

#: Stand-in for a report whose own ``__str__`` raises. Same wording pytest uses for the
#: same situation, because it is the same situation — we just reach it one step earlier.
_UNREADABLE = "<unprintable longrepr>"


class _RedactedLongRepr:
    """A flattened, redacted stand-in for pytest's rich ``longrepr``.

    Why not simply a ``str``: ``_pytest.terminal._get_line_with_reprcrash_message``
    special-cases ``isinstance(rep.longrepr, str)`` and uses the *whole flattened
    traceback* as the ``-ra`` one-line summary, trimmed to the terminal width. The summary
    for a redacted failure therefore degraded from ``- BaselineAuthError: …`` to the first
    few characters of the traceback (``- root = P…``) — worst on exactly the failure this
    hook fires on in CI, the dead-key baseline canary (qs-e1nu.15). Carrying a redacted
    ``reprcrash`` restores that line.

    Deliberately *without* ``reprtraceback``: ``_pytest.reports._report_to_json`` serialises
    a longrepr structurally only when **both** attributes are present and falls back to
    ``str(longrepr)`` otherwise — which is what we want, since the structured entries are
    precisely what has just been flattened.
    """

    def __init__(self, text: str, reprcrash: Any) -> None:
        self._text = text
        self.reprcrash = reprcrash

    def __str__(self) -> str:
        return self._text

    def toterminal(self, out: Any) -> None:
        out.line(self._text)


def _scrub_report(report: Any) -> None:
    """Redact every piece of ``report`` a human will read, in place.

    Shared by the run hook and the *collection* hook below — a module that raises while being
    imported never produces a ``TestReport`` at all, so scoping this to ``pytest_runtest_*``
    left a whole report class unscrubbed. Measured with an import-time
    ``RuntimeError(f"... {url_with_key}")`` whose key comes from the environment (so no source
    *literal* inflates the count, which is how a real key arrives): the collection-error
    section printed it **once** on ``origin/main`` and **zero** times once this is wired; the
    warnings summary printed it once either way and stays out of reach (qs-e1nu.18, found
    while re-checking the fix round).

    Covers the three places a report carries text — ``longrepr``, ``wasxfail`` (the
    xfail/xpass reason, which is *not* reachable from ``longrepr``) and ``sections``
    (captured stdout/stderr/log). The last one is not theoretical:
    ``urllib3.connectionpool`` logs the request line, query string and all, so a failing
    test with debug logging on republishes the key under "Captured log call".

    Only rewrites the pieces that actually change, so an ordinary failure keeps its rich,
    coloured ``ExceptionChainRepr`` — flattening every report to a string would be a real
    usability tax on a suite this size.
    """
    from quant.config import redact_terminal_text

    def scrubbed(text: str, joiner: str = "\n\n") -> str | None:
        """Redacted text plus the provenance note — or ``None`` if nothing matched."""
        redacted = redact_terminal_text(text)
        return None if redacted == text else f"{redacted}{joiner}{_REDACTION_NOTE}"

    def as_text(obj: Any) -> str | None:
        """``str(obj)``, or ``None`` when the object refuses to render.

        pytest guards its own ``str(longrepr)`` for exactly this reason
        (``TestReport.toterminal`` falls back to ``<unprintable longrepr>``). Letting the
        exception out of *here* would take the whole run down from inside the reporting
        path — the F3 failure mode again, one class wider. Callers below fail **closed**:
        text we cannot read is text we cannot redact, so it does not get rendered.
        """
        try:
            return str(obj)
        except Exception:  # any repr failure, not just pytest's UnicodeEncodeError
            return None

    def redacted_crash(longrepr: Any) -> Any:
        """A copy of pytest's ``reprcrash`` with a redacted message, or ``None``.

        ``None`` on anything unfamiliar — a plugin's own repr type, a missing message —
        rather than passing the original through: losing the one-line summary is a
        cosmetic regression, publishing an unredacted crash message is the bug.
        """
        crash = getattr(longrepr, "reprcrash", None)
        message = getattr(crash, "message", None)
        if not dataclasses.is_dataclass(crash) or not isinstance(message, str):
            return None
        return dataclasses.replace(crash, message=redact_terminal_text(message))

    longrepr = getattr(report, "longrepr", None)
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        # A skip location triple, NOT a traceback. ``_pytest.terminal._folded_skips`` and
        # junitxml both ``assert isinstance(longrepr, tuple)``, so flattening it to a string
        # made a credential-shaped skip reason kill the whole run with an AssertionError out
        # of ``console_main`` — and this repo's addopts carry ``-ra``, so that folding path
        # always runs. Rebuild the triple instead (qs-e1nu.18 F3).
        path, lineno, reason = longrepr
        text = as_text(reason)
        redacted_reason = _UNREADABLE if text is None else scrubbed(text, joiner=" ")
        if redacted_reason is not None:
            report.longrepr = (path, lineno, redacted_reason)
    elif longrepr is not None:
        text = as_text(longrepr)
        if text is None:
            report.longrepr = f"{_UNREADABLE} {_REDACTION_NOTE}"
        else:
            body = scrubbed(text)
            if body is not None:
                crash = redacted_crash(longrepr)
                report.longrepr = body if crash is None else _RedactedLongRepr(body, crash)

    wasxfail = getattr(report, "wasxfail", None)
    if isinstance(wasxfail, str):
        redacted_reason = scrubbed(wasxfail, joiner=" ")
        if redacted_reason is not None:
            report.wasxfail = redacted_reason

    sections = getattr(report, "sections", None)
    if sections:
        rewritten = [
            (name, scrubbed(content, joiner="\n") or content)
            if isinstance(content, str)
            else (name, content)
            for name, content in sections
        ]
        if rewritten != sections:
            report.sections = rewritten


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector: pytest.Collector) -> Generator[None, Any, Any]:
    """Same scrub, for the reports ``pytest_runtest_makereport`` never sees.

    An exception raised while a test module is being *imported* becomes a ``CollectReport``,
    built by this hook — a different report class down a different code path, and the run
    hook below is simply never called for it. Nothing in this repo hits the network at import
    time today, so this is a mine rather than a live fault; it is wired anyway because the
    hook's promise is "report-level coverage" and an import-time
    ``requests.get`` in a future adapter test would land exactly here.

    **Still out of reach:** the warnings summary. A ``UserWarning`` whose message carries the
    URL is rendered by ``pytest_terminal_summary`` from recorded ``warning_message`` objects,
    not from any report — measured leaking once, and closing it would mean rewriting warning
    objects rather than reports. Documented rather than half-fixed.
    """
    report = yield
    _scrub_report(report)
    return report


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
    the key appeared **12 times** in the rendered report. The chain redactor removes one of
    them (the ``__context__`` link's message; #637 had already closed the top-level one);
    the other 11 are frame arguments — urllib3's ``url``, requests' ``params``/``kwargs``,
    and the literal HTTP request bytes. This hook removes those.

    Scoped to pytest on purpose: CPython's own traceback printer renders source lines but
    *not* frame arguments, so an escaping exception in a script does not have this vector —
    pytest (and ``--showlocals``, and IDE debuggers) does.

    Matching goes through ``redact_terminal_text``, not ``redact_secrets``: pytest's
    assertion-comparison diff arrives **already syntax-highlighted**, and a colour escape
    between ``api_token`` and its value defeats the pattern outright (qs-e1nu.18 F1).

    What gets scrubbed, and every failure mode of scrubbing it, lives in ``_scrub_report``
    above — shared with ``pytest_make_collect_report`` so an import-time failure is covered
    by the same rules.

    **Residual:** live logging (``--log-cli-level``) writes through a logging handler
    straight to the terminal and never becomes report text, so it is out of this hook's
    reach; so is anything a test prints with capture disabled (``-s``), and so is the
    warnings summary (rendered from ``warning_message`` objects, not from reports).
    """
    report = yield
    _scrub_report(report)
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
