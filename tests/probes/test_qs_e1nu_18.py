"""Four residual EODHD credential leaks (qs-e1nu.18): exception chain / fourth module / regex quotes
/ OSError cache.

From the qs-wm55 (#637) re-review N1-N4. What #637 fixed was the **top-level message** -- in
`str(exc)`, `api_token=<key>` is already `api_token=***`, and that must not regress (this
file's positive control pins it). The remaining four are the parts of the same leak surface
that #637 did not reach.

## N1 [MED] Top level clean, plaintext still hanging on the chain

A `requests` transport failure is not one exception but **a string of them**.
`HTTPAdapter.send` does `raise ConnectionError(e, request=...)` inside `except MaxRetryError
as e:` -- without `from` -- so the urllib3 original hangs on `__context__`. And the URL
carrying `api_token=<key>` lives in **that urllib3 object**, not in the top-level args.
Rewriting `exc.args` in place only rewrites the top level, and the plaintext one hop away via
`__context__` is left untouched; while pytest / CI / a pasted traceback print **the whole
chain**.

Measured (before the fix, `EODHDEODSource` run through a transport failure): top-level
`str(exc)` hits 0 times, while the whole-chain rendering of `traceback.format_exception` hits 1
time. **This one leaks a live key** -- a transport failure happens while the key is still
valid, unlike a 401 which only happens after the key is already dead.

The comment in `provision.py` calls itself "the seam EVERY vendor must pass through", so both
the adapter and provision need an assertion.

N1 has **two halves**, and the fix has two layers. Measured (real requests+urllib3 hitting a
closed local port, adapter path, `--tb=long`): `origin/main` renders **12** times, this branch
with chain redaction added **11** times, and with the report hook added **0** times; a bare
`requests.get` (bypassing all adapters) 13 -> 0.

| carrier | count | the layer that shuts it |
|---|---|---|
| the `__context__` hop of the exception **message** | 1 of the 12 (the top-level one #637 already shut) | `redact_exception_chain` (production code) |
| the **frame arguments** pytest prints | the remaining 11 | the report redaction hook in `tests/conftest.py` |

The second half cannot be shut by redacting exception objects: EODHD authenticates via the
query string => what the request layer holds **is** plaintext, and that is not our exception
but the frame arguments (`url=` / `params=` / literal request bytes) of the urllib3/requests
stack. The only structural cure is to move the credential out of the query string (requires
vendor support for header authentication). **SecretStr cannot shut any one of them** --
`requests` must get plaintext to authenticate, so `params` is bound to be plaintext; what
SecretStr shuts is the **other** vector of `repr(settings())` / pydantic `ValidationError`
(which is exactly the scope qs-08h7 gave it).

## N2 [LOW-MED] The fourth credential-holding module was never defended

The `requests.get(params containing api_token)` at `macro/sources/eodhd_indicator_src.py:72`
has **no try**. The other three EODHD modules are all defended on the principle "the module
holding the credential is responsible for keeping it out of text"; this one was missed, and a
transport exception escapes to the caller as-is, carrying the full query string.

## N3 [LOW] The regex's value character class excludes quotes

The value segment of `_SECRET_IN_TEXT` is `[^&\\s"'<>]+` -- **quotes are in the exclusion
set**, so a quoted shape matches not a single character, and the whole line comes through
as-is. And the real pydantic repr is precisely quoted: `eodhd_api_key='s3cr3t-live'`
(measured). The JSON / dict shape uses `:` rather than `=`, and also passes through entirely.

The other half of the same item is in the tests: the docstring of
`tests/core/test_config.py::test_a_prefixed_identifier_is_covered` claims to cover the "config
repr", but what it feeds is `Settings(EODHD_API_KEY=s3cr3t-live, ...)` -- **the real repr does
not produce this shape** (the real repr is a lowercase field name + single quotes). The test
gave false confidence: the shape the docstring promised was exactly the only one that leaked.

## N4 [LOW] Record only -- rewriting `args` in place silently does nothing on an OSError

`requests.RequestException` inherits from `OSError`. When an OSError is constructed with **>=2
positional arguments** it caches the first two into `errno` / `strerror`, and `OSError.__str__`
reads **those two attributes**, not `args` -- so the idiom "change args to redact" **quietly
does nothing at all**. Measured:

    e = requests.RequestException("leak api_token=LIVEKEY", "second arg")
    e.args = ("REDACTED", "REDACTED2")
    str(e)  # '[Errno leak api_token=LIVEKEY] second arg'  <- plaintext still there

**Unreachable today**: `requests` itself always constructs with a single positional argument,
so there is no live leak path. It is recorded because the comment in `provision.py` calls that
seam one that "EVERY vendor will pass through" -- that promise covers a future vendor that
constructs its exception with two positional arguments, for which this idiom is ineffective.
This file records the mechanism on the principle "don't fabricate", and pins that the
redaction helper must also work on this shape.

## Zero network

All four construct exception objects or plain text, `requests.get` is swapped out at the
seam, and there is no real request. The key used is a fake string made up by the probe.
"""

from __future__ import annotations

import contextlib
import importlib.util
import traceback
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn
from unittest.mock import patch

import pandas as pd
import pytest
import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError

from quant.core.symbols import Symbol
from quant.data.base import DataSource

#: Fake credential made up by the probe. Every assertion asks the same question: does this string
#: appear in text a person will read.
LIVE_KEY = "LIVE-KEY-6f3a9c2d"

_URL_WITH_KEY = f"https://eodhd.com/api/eod/AAPL.US?api_token={LIVE_KEY}&fmt=json&period=d"
_SYMBOL = Symbol(market="us", kind="stock", code="AAPL")
_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 5, tzinfo=UTC)


def _raise_transport_failure(*_args: Any, **_kwargs: Any) -> NoReturn:
    """Replicate the exception object that ``requests`` really constructs on a connection failure.

    After ``HTTPAdapter.send`` catches urllib3's ``MaxRetryError`` it does, **inside** the
    ``except`` block, `raise ConnectionError(e, request=...)` without ``from`` -- so the
    original lands on ``__context__`` and not ``__cause__``. The key-bearing URL is in that
    urllib3 object, which is exactly where "only rewriting top-level args" cannot reach.
    """
    try:
        raise MaxRetryError(None, _URL_WITH_KEY, reason=NewConnectionError(None, "conn refused"))  # type: ignore[arg-type]
    except MaxRetryError as inner:
        raise requests.ConnectionError(inner)  # noqa: B904 — requests itself re-raises exactly like this


def _raise_401(*_args: Any, **_kwargs: Any) -> Any:
    """A 401 response: the path #637 already fixed (used as a positive control)."""
    resp = requests.Response()
    resp.status_code = 401
    resp.url = _URL_WITH_KEY
    resp.reason = "Unauthorized"
    return resp


def _load_suite_conftest() -> ModuleType:
    """Load `tests/conftest.py` **fresh** as an ordinary module and drive its hook directly.

    Deliberately not `import tests.conftest` (following test_qs_wm55.py): that would get the same
    module object pytest has already loaded, together with its session-level globals -- and the
    assertions would then depend on execution order.
    """
    path = Path(__file__).resolve().parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("qs_e1nu_18_conftest_copy", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Report:
    """Duck-typed `pytest.TestReport`: the hook touches only the three attributes `longrepr` /
    `wasxfail` / `sections`.

    `when` is there only for `_pytest.terminal._folded_skips` -- that probe feeds the report to
    pytest's own folder, asserting pytest's requirement and not just the shape of our output.
    """

    when = "call"

    def __init__(
        self,
        longrepr: object,
        *,
        wasxfail: str | None = None,
        sections: list[tuple[str, str]] | None = None,
    ) -> None:
        self.longrepr = longrepr
        if wasxfail is not None:
            self.wasxfail = wasxfail
        self.sections = sections if sections is not None else []


def _report_through_the_hook(longrepr: object) -> _Report:
    """Feed a report to the wrapper hook of `tests/conftest.py` and get back what it looks like
    after the edit.

    The wrapper hook's protocol is "`report = yield`, then `return report`", so driving it by
    hand = `next()` to the yield, then `send()` to push the report in; the generator then wraps
    up with `StopIteration`.
    """
    return _through_the_hook(_Report(longrepr))


def _through_the_hook(report: _Report) -> _Report:
    """Same as above, but accepts an already-assembled report (with `wasxfail` / `sections`)."""
    hook = _load_suite_conftest().pytest_runtest_makereport(item=None, call=None)
    next(hook)
    with contextlib.suppress(StopIteration):
        hook.send(report)
    return report


def _rendered_chain(exc: BaseException) -> str:
    """What pytest / CI / a pasted traceback really prints: **the whole chain**.

    ``traceback.format_exception`` defaults to ``chain=True`` and follows ``__cause__`` /
    ``__context__`` all the way down -- which is why "top level clean" does not mean "no leak".
    """
    return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))


# ---------------------------------------------------------------------------
# N1 · the whole chain of a transport exception must carry no plaintext
# ---------------------------------------------------------------------------


def test_the_adapter_does_not_leak_the_key_through_the_exception_chain() -> None:
    """qs-e1nu.18 (N1): on a transport failure of `EODHDEODSource`, the key must not appear in the
    whole-chain rendering.

    Red when the ticket was filed: top level 0 times, whole chain 1 time -- the plaintext hangs
    in the urllib3 original on ``__context__``.
    """
    from quant.data.sources.eodhd_eod_src import EODHDEODSource

    src = EODHDEODSource(api_key=LIVE_KEY)
    with (
        patch("requests.get", _raise_transport_failure),
        pytest.raises(requests.RequestException) as caught,
    ):
        src.fetch_bars(_SYMBOL, _START, _END)

    rendered = _rendered_chain(caught.value)
    assert LIVE_KEY not in rendered, (
        f"the live key appears {rendered.count(LIVE_KEY)} times in the whole-chain rendering"
    )


def test_the_provision_seam_does_not_leak_the_key_through_the_exception_chain(
    tmp_path: Any,
) -> None:
    """qs-e1nu.18 (N1): the provision "EVERY vendor" seam must also redact the **whole chain**.

    A hand-made source is deliberately used here instead of `EODHDEODSource` -- the adapter
    redacts itself too, and letting it take part would hide whether provision's guard works.
    What the comment promises is "including vendors added later", so provision as a layer has
    to hold independently.
    """
    from quant.data.provision import ensure_remote_baseline

    class _TransportFailingSource(DataSource):
        name = "probe_transport_failure"
        supported_markets = ("us.stock",)

        def fetch_bars(
            self,
            symbol: Symbol,
            start: datetime,
            end: datetime,
            timeframe: str = "1d",
        ) -> pd.DataFrame:
            _raise_transport_failure()

    with pytest.raises(requests.RequestException) as caught:
        ensure_remote_baseline(
            root=tmp_path,
            universe=[{"code": "AAPL", "start": "2024-01-01"}],
            end=_END,
            source=_TransportFailingSource(),
        )

    rendered = _rendered_chain(caught.value)
    assert LIVE_KEY not in rendered, (
        f"the live key appears {rendered.count(LIVE_KEY)} times in the whole-chain rendering"
    )


def test_pytest_does_not_render_the_key_out_of_a_frame_argument() -> None:
    """qs-e1nu.18 (N1, the other half): what redacting the exception **message** cannot shut -- the
    **frame arguments** pytest prints.

    This is the "urllib3 frame arguments" the ticket mentions: the key is in the URL because
    EODHD authenticates via the query string, so what the request layer holds is plaintext, and
    however thorough `redact_exception_chain` is it cannot reach it -- that is not an exception
    object but **the arguments of someone else's stack frame**. Measured (real requests+urllib3,
    connecting to a closed local port): in the whole pytest long rendering the key appears **12
    times**; chain redaction shuts 1 of them (the message of the `__context__` hop; the
    top-level one #637 already shut), and the remaining 11 are urllib3's `url=` / requests'
    `params=`/`kwargs=` / and the literal HTTP request bytes.

    This test reproduces the same carrier with zero network: build a stack frame whose
    signature has the same shape as `requests.sessions.Session.request` (`url` a string
    argument + `params` a dict argument), let pytest's **own** renderer render it, then ask
    whether report-layer redaction can shut it. The assertion carries its own positive control
    -- first pin that "without redaction it really is printed", otherwise this test would never
    have the ability to answer wrong.

    The `params` argument is the key: it renders as `{'api_token': '...'}` -- the **mapping +
    quotes** shape, precisely the blind spot of the N3 regex. The two fixes merge here: without
    N3's quote/colon support, report-layer redaction can only wipe the URL half and the dict
    half is printed regardless.
    """
    from quant.config import redact_secrets

    def _frame_shaped_like_requests(url: str, params: dict[str, str]) -> None:
        raise RuntimeError("transport failed")

    try:
        _frame_shaped_like_requests(_URL_WITH_KEY, {"api_token": LIVE_KEY, "fmt": "json"})
    except RuntimeError:
        excinfo = pytest.ExceptionInfo.from_current()

    rendered = str(excinfo.getrepr(style="long", funcargs=True, chain=True))
    assert rendered.count(LIVE_KEY) >= 2, (
        "premise invalid: pytest no longer prints frame arguments, this test can be deleted"
    )

    assert LIVE_KEY not in redact_secrets(rendered)


def test_the_suite_report_hook_actually_scrubs_a_leaking_report() -> None:
    """qs-e1nu.18 (N1, wiring of the other half): the capability above must be **installed**, not
    merely exist.

    Drive the wrapper hook of `tests/conftest.py` directly -- the capability is in
    `redact_secrets`, the wiring is in conftest, and the two are asserted separately; missing
    either lets the report keep printing plaintext.
    """
    report = _report_through_the_hook(f"url = '/api/eod/AAPL.US?api_token={LIVE_KEY}&fmt=json'")

    assert LIVE_KEY not in str(report.longrepr)


def test_the_report_hook_leaves_an_innocent_report_untouched() -> None:
    """Positive control: a failure report without a credential must be **left untouched** --
    including keeping pytest's rich objects.

    Flattening every failure report into a string would degrade the whole set of failure
    diagnostics a notch; this pins that the rewrite is **conditional**.
    """
    original = object()

    report = _report_through_the_hook(original)

    assert report.longrepr is original


def test_the_401_path_stays_clean() -> None:
    """Positive control: the 401 top-level path #637 fixed must stay at 0 times -- this ticket must
    not change it back.
    """
    from quant.data.sources.eodhd_eod_src import EODHDEODSource

    src = EODHDEODSource(api_key=LIVE_KEY)
    with patch("requests.get", _raise_401), pytest.raises(requests.RequestException) as caught:
        src.fetch_bars(_SYMBOL, _START, _END)

    assert LIVE_KEY not in str(caught.value)
    assert LIVE_KEY not in _rendered_chain(caught.value)


# ---------------------------------------------------------------------------
# N2 · the fourth credential-holding module
# ---------------------------------------------------------------------------


def test_the_indicator_source_redacts_a_transport_failure() -> None:
    """qs-e1nu.18 (N2): a transport exception of `EODHDIndicatorSource` must not escape carrying the
    query string as-is.

    Red when the ticket was filed: the `requests.get` in `_get` has no try at all, and the
    exception goes straight through to the caller.
    """
    from quant.data.macro.sources.eodhd_indicator_src import EODHDIndicatorSource

    src = EODHDIndicatorSource(api_key=LIVE_KEY)
    with patch("requests.get", _raise_transport_failure), pytest.raises(Exception) as caught:
        src.gdp()

    rendered = _rendered_chain(caught.value)
    assert LIVE_KEY not in rendered, (
        f"the live key appears {rendered.count(LIVE_KEY)} times in the whole-chain rendering"
    )


def test_the_indicator_source_still_names_the_endpoint_on_403() -> None:
    """Positive control (N2): the defence must not swallow this module's self-explanatory "plan not
    enabled" semantics.
    """
    from quant.data.macro.base import MacroAccessError
    from quant.data.macro.sources.eodhd_indicator_src import EODHDIndicatorSource

    def _resp_403(*_a: Any, **_k: Any) -> Any:
        resp = requests.Response()
        resp.status_code = 403
        resp.url = _URL_WITH_KEY
        return resp

    src = EODHDIndicatorSource(api_key=LIVE_KEY)
    with patch("requests.get", _resp_403), pytest.raises(MacroAccessError) as caught:
        src.gdp()

    assert "macro-indicator" in str(caught.value)


# ---------------------------------------------------------------------------
# N3 · the regex's quote blind spot
# ---------------------------------------------------------------------------


def test_the_real_settings_repr_is_redacted() -> None:
    """qs-e1nu.18 (N3): use the **real** `repr(Settings(...))`, not a hand-typed approximate shape.

    Red when the ticket was filed. The hand-typed shape is the cause of this defect:
    `test_a_prefixed_identifier_is_covered` feeds `EODHD_API_KEY=...` (no quotes), whereas what
    pydantic really produces is `eodhd_api_key='...'` (lowercase + single quotes), and it is
    precisely the quotes that the value character class excludes -- so the claim "config repr is
    covered" was never verified. This assertion draws from the real repr, so it can no longer
    drift from pydantic's actual output.
    """
    from quant.config import Settings, redact_secrets

    rendered = repr(Settings(eodhd_api_key=LIVE_KEY))
    assert LIVE_KEY in rendered, (
        "premise invalid: the real repr no longer contains this field, this assertion must be rewritten"
    )

    assert LIVE_KEY not in redact_secrets(rendered)


@pytest.mark.parametrize(
    "text",
    [
        f"eodhd_api_key='{LIVE_KEY}'",  # pydantic repr
        f'{{"eodhd_api_key": "{LIVE_KEY}"}}',  # JSON
        f"{{'api_token': '{LIVE_KEY}'}}",  # dict repr
        f'api_token="{LIVE_KEY}"',  # double-quoted query shape
    ],
)
def test_the_quoted_and_mapping_shapes_are_redacted(text: str) -> None:
    """qs-e1nu.18 (N3): quoted shapes, as well as mapping shapes separated by `:`, must both be
    redacted.
    """
    from quant.config import redact_secrets

    assert LIVE_KEY not in redact_secrets(text)


def test_innocent_text_is_still_returned_verbatim() -> None:
    """Positive control (N3): after loosening the separator, text without a credential must still
    not change by a single character.
    """
    from quant.config import redact_secrets

    msg = "500 Server Error: for url: https://eodhd.com/api/eod/AAPL.US?fmt=json"

    assert redact_secrets(msg) == msg


# ---------------------------------------------------------------------------
# N4 · record only: errno/strerror cached by OSError
# ---------------------------------------------------------------------------


def test_rewriting_args_is_silently_a_noop_on_a_two_arg_oserror() -> None:
    """qs-e1nu.18 (N4) record only: pin the mechanism itself, without manufacturing a leak that does
    not exist today.

    `requests` always constructs with a single positional argument today, so this has **no live
    leak path**. It is recorded because `provision.py` calls that seam one that "EVERY vendor
    will pass through" -- and that promise does not hold for a future vendor that constructs
    its exception with two positional arguments.
    """
    exc = requests.RequestException(f"unreachable: api_token={LIVE_KEY}", "second arg")

    exc.args = ("REDACTED", "REDACTED-2")

    # `OSError.__str__` reads the errno/strerror cached at construction, not args -- the plaintext
    # is still there.
    assert LIVE_KEY in str(exc), (
        "premise changed: requests/CPython no longer cache errno, this record can be deleted"
    )


def test_the_redaction_helper_also_covers_the_two_arg_oserror_shape() -> None:
    """qs-e1nu.18 (N4): the redaction helper must also work on the shape above (rebuild the message,
    do not merely change args).
    """
    from quant.config import redact_exception_chain

    exc = requests.RequestException(f"unreachable: api_token={LIVE_KEY}", "second arg")

    redact_exception_chain(exc)

    assert LIVE_KEY not in str(exc)
    assert LIVE_KEY not in _rendered_chain(exc)


# ---------------------------------------------------------------------------
# Fix round (F1-F6 of the independent re-review): in the version above **both headline mechanisms
# failed in the default dev environment**
# ---------------------------------------------------------------------------
#
# F1 missed redaction: pytest does **syntax highlighting** on the assertion-comparison
#   explanation, the escape codes are burned into `ExceptionChainRepr.lines`, and
#   `str(longrepr)` carries them through as-is; the separator group cannot cross
#   `\x1b[39;49;00m` => the key is printed verbatim. The default `--color=auto` triggers it in
#   any real terminal, and `PY_COLORS=1` / `FORCE_COLOR=1` even **ignore `--color`**
#   (`_pytest._io.terminalwriter.should_do_markup` reads only env and isatty).
#   Measured (before the fix, 11 leak probes x 5 tb styles): `--color=no` 4 times, color on 5
#   times; after the fix all 0.
# F2 over-redaction: the `\s` in `['\"]?\s*[=:]\s*` can match a **newline** and accepts a bare
#   `:` => ordinary source gets rewritten. Over the src+tests of `origin/main` (170k lines) it
#   measured 113 lines (main's `=`-only regex hit only 20), including the source line of the
#   dead-key canary itself. After tightening, 65 lines; the 45 more than main are all
#   `api_key="..."`, precisely the shape N3 must cover.
# F3 the `longrepr` of a skip is a triple `(path, lineno, reason)`; flattening it to str blows
#   up pytest's own `assert isinstance(..., tuple)` -- two assertion points measured: the
#   `_folded_skips` of the `-ra` path, and the `_get_raw_skip_reason` of the `-v` path (the
#   latter is an **INTERNALERROR, the whole run dies midway**).
# F4(i) flattening to `str` degrades the `-ra` summary: `_get_line_with_reprcrash_message`
#   special-cases `str` and truncates the **whole traceback** as the summary. Keeping a
#   (redacted) `reprcrash` fixes it.
# F6 the reason of xfail/xpass goes through `rep.wasxfail`, completely bypassing `longrepr`.
# In addition (found in this round's self-review, not on the re-review list): `report.sections`
#   (captured stdout/stderr/log) was never redacted, and the log printed by
#   `urllib3.connectionpool` carries the full query string.


#: What pytest's assertion-comparison diff looks like after pygments colours it token by token
#: -- this is how it gets into `ExceptionChainRepr.lines`, and so how it comes out of
#: `str(longrepr)`.
_ANSI_MAPPING_DIFF = (
    "\x1b[0m{\x1b[33m'\x1b[39;49;00m\x1b[33mapi_token\x1b[39;49;00m"
    "\x1b[33m'\x1b[39;49;00m: \x1b[33m'\x1b[39;49;00m"
    f"\x1b[33m{LIVE_KEY}\x1b[39;49;00m\x1b[33m'\x1b[39;49;00m}}"
)
#: The same **content**, just uncoloured. The difference is only the colour, not the credential.
_PLAIN_MAPPING_DIFF = f"{{'api_token': '{LIVE_KEY}'}}"


def test_a_syntax_highlighted_credential_defeats_the_plain_filter() -> None:
    """qs-e1nu.18 (F1) positive control: first pin the **mechanism**, otherwise the next test has no
    ability to answer wrong.

    This is not "redaction was not done" but "redaction cannot reach it": the escape codes cut
    `api_token` from its value, and the separator group cannot cross them.
    """
    from quant.config import redact_secrets

    assert LIVE_KEY in redact_secrets(_ANSI_MAPPING_DIFF)
    # The same content without colour can be shut -- so the reason for the leak really is the
    # escapes, nothing else
    assert LIVE_KEY not in redact_secrets(_PLAIN_MAPPING_DIFF)


def test_the_terminal_filter_sees_through_syntax_highlighting() -> None:
    """qs-e1nu.18 (F1): a coloured credential must be shut all the same."""
    from quant.config import redact_terminal_text

    assert LIVE_KEY not in redact_terminal_text(_ANSI_MAPPING_DIFF)


def test_coloured_text_without_a_credential_keeps_its_colour() -> None:
    """qs-e1nu.18 (F1) positive control: escape stripping happens only on text that **really carries
    a credential**.

    Otherwise "an innocent report left untouched" would become "an innocent report loses its
    colour" -- merely swapping one degradation for another.
    """
    from quant.config import redact_terminal_text

    innocent = "\x1b[31mAssertionError\x1b[0m: 1 != 2"

    assert redact_terminal_text(innocent) == innocent


def test_the_report_hook_scrubs_a_syntax_highlighted_report() -> None:
    """qs-e1nu.18 (F1) wiring: the capability is in `redact_terminal_text`, and the hook must really
    use it.
    """
    report = _report_through_the_hook(f"E   assert {_ANSI_MAPPING_DIFF} != ...")

    assert LIVE_KEY not in str(report.longrepr)


@pytest.mark.parametrize(
    "source_line",
    [
        "def helper(api_key: str | None = None, timeout: float = 20.0) -> str:",
        "    token = str(api_key).strip().lower()",
        "if not settings().eodhd_api_key:\n    raise RuntimeError(",
        "Missing token:\nSee docs for how to configure it",
        '    eodhd_api_key: str = ""',
    ],
)
def test_a_traceback_without_a_credential_is_not_rewritten(source_line: str) -> None:
    """qs-e1nu.18 (F2): a source line without a credential must be **left unchanged by a single
    character** even when it appears in a traceback.

    The third is a live in-repo path: the dead-key canary of `tests/conftest.py`
    (qs-e1nu.15). The loosened separator renders it as `...:\\n    *** RuntimeError(` --
    swallowing the first word of the next line. A redactor that tampers with the traceback it
    protects is no longer a safety facility.
    """
    from quant.config import redact_secrets

    assert redact_secrets(source_line) == source_line


def _collect_report_through_the_hook(longrepr: object) -> _Report:
    """Same as above, but through `pytest_make_collect_report` -- the **collection-phase** report
    goes through a different hook.
    """
    report = _Report(longrepr)
    hook = _load_suite_conftest().pytest_make_collect_report(collector=None)
    next(hook)
    with contextlib.suppress(StopIteration):
        hook.send(report)
    return report


def test_a_collection_time_failure_is_scrubbed_too() -> None:
    """Found in this round's self-review (not on the re-review list): when a module blows up at
    **import time**, `pytest_runtest_makereport` is never called at all.

    That kind of failure produces a `CollectReport`, built by `pytest_make_collect_report`.
    Measured (an import-time `raise RuntimeError(f"... {URL with key}")`, with the **key taken
    from an environment variable** so that source literals do not pad the count): in the
    collection-error section `origin/main` **1** time -> after wiring **0** times; the warnings
    summary is 1 time on both sides, rendered from `warning_message` by
    `pytest_terminal_summary`, passing through no report, so out of reach.

    Today no module in the repo makes a network request at import time (so this is a landmine,
    not a live fault); it is added because this hook advertises "report-level coverage", and a
    future adapter test doing `requests.get` at import time would land right here.
    """
    report = _collect_report_through_the_hook(
        f"E   RuntimeError: import-time failure for url: {_URL_WITH_KEY}"
    )

    assert LIVE_KEY not in str(report.longrepr)


def test_an_innocent_collection_report_is_left_alone_positive_control() -> None:
    """Positive control: the collection phase must also obey "an innocent report's object is left
    untouched".
    """
    original = object()

    report = _collect_report_through_the_hook(original)

    assert report.longrepr is original


def test_showlocals_does_not_render_the_key_out_of_a_frame_local() -> None:
    """qs-e1nu.18 (the flip side of F2, found in this round's self-review): `--showlocals` is a
    **space-separated** credential shape.

    pytest prints frame locals column-aligned as ``api_token  = 'LIVE-KEY...'`` -- between the
    identifier and ``=`` is **whitespace**. If, when tightening the separator, "the quote must
    come **before** the separator" is taken as the rule (the form the re-review suggested is
    `(?:['\\"]\\s*:\\s*)|=`), this one leaks again: measured on a real `--showlocals` report,
    43 occurrences in the original, **0** left with this branch's regex, **1** left with that
    variant. Swapping that variant in and running the **full 5230**: only 1 old test turns red
    (`test_ordinary_source_code_is_not_rewritten`'s `full = {**params, "api_token": ...}`,
    which catches that variant **over**-redacting, not **missing** a redaction) -- that is, this
    **miss** was blocked by nothing in the whole repo before this assertion was added. So it
    needs an assertion of its own, rather than being held up by a regex comment.

    Carries its own positive control: first pin that "without redaction pytest really prints
    it", otherwise this would never have the ability to answer wrong.
    """
    from quant.config import redact_secrets

    def _frame_with_credential_locals() -> None:
        api_token = LIVE_KEY  # noqa: F841 — its existence is itself the object being asserted
        raise RuntimeError("transport failed")

    try:
        _frame_with_credential_locals()
    except RuntimeError:
        excinfo = pytest.ExceptionInfo.from_current()

    rendered = str(excinfo.getrepr(style="long", showlocals=True, chain=True))
    assert f"= '{LIVE_KEY}'" in rendered, (
        "premise invalid: pytest no longer prints locals as `name = 'value'`"
    )

    assert LIVE_KEY not in redact_secrets(rendered)


def test_a_skip_report_stays_a_triple_pytest_can_fold() -> None:
    """qs-e1nu.18 (F3): a skip whose reason looks like a credential must not blow up the whole run.

    The skip `longrepr` of pytest is `(path, lineno, reason)`, and both `_folded_skips` (the
    `-ra` path, on by default in this repo's addopts) and `_get_raw_skip_reason` (the `-v`
    path) `assert isinstance(..., tuple)`. Flattening to str => an uncaught `AssertionError`
    thrown from `console_main`, not graceful degradation.
    """
    from _pytest.terminal import _folded_skips

    report = _report_through_the_hook(
        (str(Path(__file__)), 42, f"vendor down, api_token={LIVE_KEY} rotated")
    )

    assert isinstance(report.longrepr, tuple) and len(report.longrepr) == 3
    assert LIVE_KEY not in report.longrepr[2]
    # pytest's own folder accepts it -- the assertion is pytest's requirement, not just the shape of
    # our output
    assert _folded_skips(Path(__file__).parent, [report])  # type: ignore[arg-type]


def test_the_skip_fold_really_rejects_a_flattened_report_positive_control() -> None:
    """qs-e1nu.18 (F3) positive control: the invariant asserted by the previous assertion really is
    hard.
    """
    from _pytest.terminal import _folded_skips

    with pytest.raises(AssertionError):
        _folded_skips(Path(__file__).parent, [_Report("flattened to a string")])  # type: ignore[arg-type]


def test_a_redacted_report_keeps_a_usable_one_line_summary() -> None:
    """qs-e1nu.18 (F4i): redaction must not take the `-ra` summary line down with it.

    `_get_line_with_reprcrash_message` special-cases `isinstance(longrepr, str)` -- it takes the
    **whole traceback** as the summary and truncates it to the terminal width, so `-
    BaselineAuthError: ...` degrades to `- def test_cre...`. And the only failure this hook
    will trigger on CI is precisely the dead-key canary that most needs that summary line.
    """

    def _frame_shaped_like_requests(url: str, params: dict[str, str]) -> None:
        raise RuntimeError("transport failed")

    try:
        _frame_shaped_like_requests(_URL_WITH_KEY, {"api_token": LIVE_KEY, "fmt": "json"})
    except RuntimeError:
        excinfo = pytest.ExceptionInfo.from_current()

    report = _report_through_the_hook(excinfo.getrepr(style="long", funcargs=True, chain=True))

    assert LIVE_KEY not in str(report.longrepr)
    assert not isinstance(report.longrepr, str), (
        "str longrepr => the summary degrades to the whole traceback"
    )
    crash = getattr(report.longrepr, "reprcrash", None)
    assert crash is not None and crash.message == "RuntimeError: transport failed"


def test_captured_output_is_scrubbed_too() -> None:
    """Found in this round's self-review (not on the re-review list): `report.sections` was never
    redacted.

    This is not theoretical: the log of `urllib3.connectionpool` carries the full query string,
    and any test that fails while debug logging is on prints the key again in "Captured log
    call".
    """
    report = _through_the_hook(
        _Report(
            "AssertionError: innocent",
            sections=[("Captured log call", f"GET https://eodhd.com/api?api_token={LIVE_KEY}")],
        )
    )

    assert LIVE_KEY not in str(report.sections)


def test_an_xfail_reason_is_scrubbed_too() -> None:
    """qs-e1nu.18 (F6): the reason of xfail/xpass is printed from `rep.wasxfail`, bypassing
    `longrepr`.

    Writing a key into an xfail reason is an author error, but this hook advertises
    "report-level coverage".
    """
    report = _through_the_hook(
        _Report(None, wasxfail=f"broken while api_token={LIVE_KEY} is rotated")
    )

    assert LIVE_KEY not in report.wasxfail


def test_a_report_that_refuses_to_render_does_not_kill_the_run() -> None:
    """Found in this round's self-review (not on the re-review list): F3's failure mode has a wider
    sibling.

    The hook calls `str()` on `longrepr` unconditionally, whereas pytest itself **is
    defended** -- `TestReport.toterminal` wraps `str(longrepr)` in a try and falls back to
    `<unprintable longrepr>` on failure. We touch it one step earlier, and an exception
    escaping from the report hook kills the whole run. The failure direction is chosen as
    **closed**: text that cannot be read is text that cannot be redacted, so do not render it.
    """

    class _Unprintable:
        def __str__(self) -> str:
            raise UnicodeEncodeError("utf-8", "", 0, 1, "nope")

    report = _report_through_the_hook(_Unprintable())

    assert isinstance(report.longrepr, str)
    assert "unprintable longrepr" in report.longrepr


def test_an_innocent_section_is_left_alone_positive_control() -> None:
    """Positive control: captured output without a credential must be **as-is** (not even the list
    object is swapped).
    """
    sections = [("Captured stdout call", "hello world\n")]

    report = _through_the_hook(_Report(object(), sections=sections))

    assert report.sections is sections


def test_a_note_on_the_exception_is_redacted() -> None:
    """qs-e1nu.18 (F5): PEP 678's `__notes__` are also rendered by `traceback` and must be redacted
    too.

    The pre-fix docstring claimed "every exception reachable from it", yet the traversal covered
    neither notes nor `ExceptionGroup.exceptions` -- exactly the kind of over-claim that gets
    taken at its word.
    """
    from quant.config import redact_exception_chain

    exc = ValueError("boom")
    exc.add_note(f"while fetching https://eodhd.com/api?api_token={LIVE_KEY}")

    redact_exception_chain(exc)

    assert LIVE_KEY not in _rendered_chain(exc)


def test_a_sub_exception_of_a_group_is_redacted() -> None:
    """qs-e1nu.18 (F5): the sub-exceptions of an `ExceptionGroup` are outside the
    `__cause__`/`__context__` graph.
    """
    from quant.config import redact_exception_chain

    group = ExceptionGroup(
        "batch failed", [ValueError(f"api_token={LIVE_KEY}"), KeyError("unrelated")]
    )

    redact_exception_chain(group)

    assert LIVE_KEY not in _rendered_chain(group)


def test_a_groups_own_message_cannot_be_redacted_in_place() -> None:
    """qs-e1nu.18 (F5) record only: the group's **own** message is out of reach, the same mechanism
    as N4's OSError.

    `BaseExceptionGroup` caches the message into a **read-only** attribute at construction, and
    `derive()` copies it as-is -- changing `args` is silently ineffective. There is no live leak
    path today (`requests` does not raise a group), so on the principle "don't fabricate" only
    the mechanism is recorded, and the docstring's claim is made consistent with it.
    """
    from quant.config import redact_exception_chain

    group = ExceptionGroup(f"batch api_token={LIVE_KEY}", [ValueError("sub")])

    redact_exception_chain(group)

    assert LIVE_KEY in str(group), (
        "premise changed: the group message is no longer cached, this record can be deleted and the traversal must be completed"
    )
    with pytest.raises(AttributeError):
        group.message = "REDACTED"  # type: ignore[misc]
