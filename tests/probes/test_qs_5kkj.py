"""The npz global panel is not survivorship-free, and the adapter's docstring wrote that false
fact down as the spec (qs-5kkj).

Measured 2026-08-02 on fornax `~/dataset/stock_data/us` (51 687 tickers x 16 778 days,
1962->2026): among the 46 657 with >=250 observations, **the last-observation year takes only 6
distinct values, all >=2021** -- zero delisting records in 64 years of history. Named checks are
equally one-sided: ENRN (Enron) / LEH (Lehman) / WCOM (WorldCom) / TWTR / ATVI / SIVB / FRC are
none of them in the universe. This matrix is a "snapshot of currently listed tickers +
backfilled forward", with a severe survivorship bias.

Yet the `NpzMatrixSource` docstring wrote survivorship-free as the **spec** on four lines
(`close_panel:120,124` / `ohlcv_panels:145,148`, plus an equivalent implementation comment at
`fetch_bars:207`). The root cause was reading "NaN cells are kept, no forward fill" as "delisted
names are in the matrix" -- the former is a **fill rule**, the latter is **coverage**, two
different things. ADR-0012: documentation describes intent, probes describe fact, and
**a false attribute written into a docstring is the error least likely to be rechecked, because
the documentation tells the reader there is no need to check**.

**This file is green now** -- the claim has been fixed (those four lines were changed into an
honest survivor-biased warning) and the xfail marker was removed. It stays in the repo as a
permanent regression guard: if anyone writes this claim back into the adapter or into any
consumer copy in `_NOTES`, it goes red immediately (ADR-0012 item 3).

The guard is **two-way**: it forbids the false statement from coming back (`claim_lines`) and
requires the true one to stay (`carries_bias_warning`) -- because this defect lived for months
not because someone wrote it wrong but because nobody was told, and **a silent docstring and a
lying docstring are the same thing to the reader**.

The bias direction makes results look better, so existing REJECTs remain safe (even more dead);
what is dangerous is any positive result, and any future cross-sectional verdict built on this
panel.

**The probe pins the false spec itself, not the data.** The data lives on the borrowed server
fornax, out of CI's reach, so "go ask those 51 687 rows" is not a criterion that can stay in the
repo. The criterion that can stay is: does the adapter's source still carry this claim. The fix
= say it correctly (not just delete the words) -- so the detector **must let through** an honest
opposite statement, which is what
`test_the_detector_passes_an_honest_survivor_bias_warning_positive_control` guards.

Known blind spot (left deliberately): the detector is lexical and cannot tell "this is
survivorship-free" from "this is **not** survivorship-free". So the fixed wording consistently
says delisting coverage / survivor-biased and does not rely on a negative sentence -- a warning
that forces the reader to spot the negation to avoid misreading it should not be written that
way in the first place.

The positive controls below use **semantic labels** ("does the detector fire", "can the gate go
green", ...) and not ordinal numbers. They were ordinals originally, and inserting one in the
middle shifted them into "third -> fifth" -- an ordinal copies the fact of **position** into
prose, and any insertion or reorder silently turns it into a falsehood. That is a miniature of
the very defect this ticket fixes, so nothing of that kind is left here.
**Please do not helpfully add the ordinals back.**
"""

from __future__ import annotations

import ast
import bisect
import re
from pathlib import Path

import quant.data.sources.npz_matrix_src as npz_matrix_src

#: Various ways of writing "this data has no survivorship bias". Deliberately does **not**
#: match the honest opposite statements (`survivor-biased` / `survivorship bias is severe`) --
#: a detector that forbids even the words "survivorship bias" can only be satisfied by deleting
#: words, and deleting words destroys exactly the warning this fix is meant to leave behind.
_CLAIM = re.compile(
    r"""
      \bsurvivor(?:ship)?[\s_-]*(?:bias[\s_-]*)?free\b   # survivorship-free / survivorship bias free
    | \b(?:no|zero|free\s+of|without)\s+survivorship\s+bias\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

_ADAPTER = Path(npz_matrix_src.__file__)
_REPO = _ADAPTER.parents[4]  # src/quant/data/sources/<file> -> repo root
#: Four other copies of the same claim -- all describing **this batch of npz matrices**: the
#: cache description, the script that generates the cache, a cross-sectional experiment that eats
#: these matrices directly, and the qlib mining recipe (via stage_close_panel ->
#: research/data_cache/us_close.parquet it consumes exactly the 3000-name panel written by
#: fornax_data_prep).
#:
#: **This list is an allowlist, not "scan the whole repo" -- please do not helpfully change it
#: to the latter.** Measured (2026-08-08, running this probe's detector over
#: .py/.md/.yaml/.tsv/.json, excluding .git/.venv/node_modules/research/logs): the whole repo
#: has **74 files, 127 lines** of hits, and the vast majority are **legitimate** claims -- the
#: EODHD SP500 PIT panel and the CN PIT constituent universe **do** contain delisted names, so
#: calling them survivorship-free is right. Turning the gate into a repo-wide scan would be
#: lit up permanently, and a permanently lit gate is no gate (the tuition of qs-pfpf). What
#: should be extended is this list itself: **every new consumer of the npz panel must be added**.
#:
#: `quant/data/crossasset.py` was added following this rule (qs-e1nu.17): its
#: `global_equity_panel` / `fx_panel` / `crypto_panel` bypass `NpzMatrixSource` and read the
#: **same** npz files, and at the time the docstring had zero warning -- silence, so the
#: "false claim" side of this allowlist was always green for it while readers still knew
#: nothing. Only after the warning was added did it qualify to join: from then on this gate
#: works on both sides for it.
_NOTES = (
    _REPO / "research" / "fornax_data_cache.md",
    _REPO / "research" / "fornax_data_prep.py",
    _REPO / "research" / "intl_cross_section_e2e.py",
    _REPO / "qlib_lab" / "configs" / "us_dev25_demo.yaml",
    _REPO / "src" / "quant" / "data" / "crossasset.py",
)


def claim_lines(text: str) -> list[str]:
    """Every line that asserts "no survivorship bias" (returned verbatim, so a failure reads
    directly).

    The match runs over the **whole text** and not line by line -- `intl_cross_section_e2e.py:7`
    happens to break ``survivorship-\\nfree`` at the end of a line, and a line-by-line detector
    would miss it **and look perfectly normal**. This is not hypothetical: the first version of
    this probe was line-by-line, and it reported that file as "clean".
    """
    text = text.replace("\r\n", "\n")
    lines = text.splitlines()
    starts: list[int] = []
    pos = 0
    for line in lines:  # full-text offset of each line start -- maps a cross-line match back to the line it starts on
        starts.append(pos)
        pos += len(line) + 1
    out: list[str] = []
    for m in _CLAIM.finditer(text):
        line = lines[bisect.bisect_right(starts, m.start()) - 1].strip()
        if line not in out:
            out.append(line)
    return out


def carries_bias_warning(source: str) -> bool:
    """Whether the adapter's class docstring **explicitly** tells the reader this universe is
    survivor-biased.

    The opposite half of :func:`claim_lines`: that one asks "is the false statement gone", this
    one asks "is the true statement there".

    Case-insensitive -- a compliant warning may well begin with ``Survivor-biased`` (sentence
    start), and a gate that reports "warning gone" just because of the capital letter produces a
    false red. This pitfall was caught by the probe's own positive control.
    """
    doc = ""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef) and node.name == "NpzMatrixSource":
            doc = (ast.get_docstring(node) or "").lower()
    return "survivor-biased" in doc and "qs-5kkj" in doc


def docstring_claims(source: str) -> list[str]:
    """`"<object name>: <line>"` -- looks only at **docstrings**, not comments.

    Uses the AST instead of treating the whole file as plain text: a docstring is the **spec**
    (it tells the caller what this data is), an implementation comment is only an aside. The two
    differ in severity, and reporting them separately shows which one to fix.
    """
    out: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        doc = ast.get_docstring(node)
        if doc is None:
            continue
        name = "<module>" if isinstance(node, ast.Module) else node.name
        out += [f"{name}: {line}" for line in claim_lines(doc)]
    return out


def test_the_adapter_does_not_promise_a_survivorship_free_panel() -> None:
    """Core contract: the adapter's docstring may only describe what it **really** provides.

    The comment in `fetch_bars` is pinned along with it -- it takes NaN padding as evidence of
    survivorship-free, which is the implementation-level copy of the same reasoning error;
    leave it and the next reader will copy it again.
    """
    source = _ADAPTER.read_text(encoding="utf-8")

    assert docstring_claims(source) == []
    assert claim_lines(source) == []


def test_the_adapter_still_carries_an_explicit_survivor_bias_warning() -> None:
    """The reverse half: "the false statement is gone" is not enough, **the true one must be
    there**.

    This defect lived for months not because someone wrote it wrong but because nobody was told
    -- to the reader, **a silent docstring and a lying docstring are the same thing**. And the
    two tests above only require the claim to disappear: delete the whole warning and they stay
    green. This one closes that road, and is the only assertion in this probe that says "must
    exist" rather than "must not exist".
    """
    assert carries_bias_warning(_ADAPTER.read_text(encoding="utf-8"))


def test_the_research_notes_do_not_repeat_the_claim() -> None:
    """Every consumer description in `_NOTES` describes the same batch of matrices; none may
    say that false sentence again.

    Fixing only the adapter would leave a set of false evidence that still looks credible -- and
    someone who reads the cache description, runs mining from the qlib recipe, or calls the
    three `crossasset` loaders directly will not necessarily read the adapter.

    **Deliberately no total count of copies here.** The list grows with new consumers
    (qs-e1nu.17 added one), and a count copied into prose silently becomes false at the next
    growth -- exactly the kind of defect this ticket fixes. For the number, look at `_NOTES`
    itself.
    """
    repeated = {p.name: claim_lines(p.read_text(encoding="utf-8")) for p in _NOTES}

    assert repeated == {p.name: [] for p in _NOTES}


def test_the_detector_reports_a_fake_survivorship_free_docstring_positive_control() -> None:
    """Positive control (**does the detector fire**): give it a docstring that **is known** to carry
    the claim; it must fire.

    Without this, the two reds above can only say "the text read did not match", and that may be
    because the regex could never match anything -- in which case the probe keeps measuring
    something else (the lesson of qs-ge8a).
    """
    fake = '''
def close_panel() -> None:
    """Cleaned, survivorship-free (dates x tickers) adjusted-close panel.

    NaN cells before listing / after delisting are preserved, not filled — survivorship-free
    by construction.
    """
'''

    found = docstring_claims(fake)

    assert len(found) == 2
    assert all(f.startswith("close_panel: ") for f in found)


def test_the_detector_passes_an_honest_survivor_bias_warning_positive_control() -> None:
    """Positive control (**can the gate go green**): the detector is not "reject on seeing
    survivor".

    The fix has to write in a longer warning, which necessarily contains the phrase "survivorship
    bias". If the detector flagged that too, the only way to turn the probe green would be to
    delete the words clean -- and that destroys the entire value of this fix.
    """
    honest = '''
def close_panel() -> None:
    """Current-listings snapshot, heavily survivor-biased.

    The ticker list is today's live universe back-filled through history: survivorship bias is
    severe (delisted names such as ENRN / LEH / WCOM are simply absent). Usable for hedge legs
    and mechanism prototypes; not for cross-sectional stock-selection verdicts.
    """
'''

    assert docstring_claims(honest) == []
    assert claim_lines(honest) == []


def test_the_detector_catches_a_claim_wrapped_across_a_line_break_positive_control() -> None:
    """Positive control (**cross-line miss**): guards against a pit this probe itself stepped in.

    `intl_cross_section_e2e.py:7` breaks the claim into two lines, ``survivorship-`` / ``free:``.
    A line-by-line detector reported it "clean" -- a miss that looks exactly like a genuine
    pass. This pins that shape down.
    """
    wrapped = "on the fornax global .npz matrices (survivorship-\nfree: delisted names are kept)."

    assert claim_lines(wrapped) == ["on the fornax global .npz matrices (survivorship-"]


def test_the_silence_check_fires_on_a_stripped_docstring_positive_control() -> None:
    """Positive control (**documentation silence**): pairs with
    `..._still_carries_an_explicit_survivor_bias_warning`, verifying both sides.

    Warning present -> True; replaced by a harmless introduction -> False; the whole docstring
    gone -> False. Verify only the True side and an always-true check looks identical to a real
    gate.
    """
    loud = 'class NpzMatrixSource:\n    """Survivor-biased snapshot universe; see qs-5kkj."""\n'
    bland = 'class NpzMatrixSource:\n    """One fornax .npz market dir behind the bars."""\n'
    half = 'class NpzMatrixSource:\n    """Survivor-biased, but no ticket reference."""\n'

    assert carries_bias_warning(loud)
    assert not carries_bias_warning(bland)
    assert not carries_bias_warning(half)
    assert not carries_bias_warning("class NpzMatrixSource:\n    pass\n")


def test_the_detector_separates_a_docstring_from_a_comment_positive_control() -> None:
    """Positive control (**the two assertions do not measure the same thing**): the AST layer
    recognises only docstrings, not comments.
    """
    comment_only = "def f() -> None:\n    # a survivorship-free matrix pads with NaN\n    pass\n"

    assert docstring_claims(comment_only) == []
    assert claim_lines(comment_only) == ["# a survivorship-free matrix pads with NaN"]
