"""Three npz contracts declare `pit: true`, while their universe is a "currently-listed snapshot +
backfilled forward" (qs-e1nu.17).

`config/data_contracts/_TEMPLATE.yaml:28` defines `pit` as "point-in-time correct (no
lookahead)". `global_equity.yaml` / `crypto_prices.yaml` / `fx_rates.yaml` all three declare
`pit: true`, while their `notes` say not a word about where the universe comes from. These
three read the same batch of fornax npz matrices (`pairs.txt` + `timestamps.npy` + (names x
dates) matrices), which is the very batch qs-5kkj measured: on 2026-08-02, in
`~/dataset/stock_data/us` (51 687 tickers x 16 778 days, 1962->2026), among the 46 657 with
>=250 observations the last-observation year takes only 6 values, all >=2021 -- 64 years with
zero delistings. The name list itself is a backfilled snapshot of today's listings, **which is
look-ahead along the universe-construction dimension**, so `pit: true` is false by the
template's own definition.

And the `global_equity_panel` / `fx_panel` / `crypto_panel` of `quant.data.crossasset` bypass
`NpzMatrixSource` and read the same npz batch, with a docstring that carries zero warning (the
latter two have no docstring at all). A person can walk this whole road -- read the contract
(`pit: true`), call the loader (no warning) -- and from start to end be told nothing.
"What the reader sees at that point" is the exposed spot with the highest remaining value in
this defect.

**Scope discipline, the most important rule of this probe.** Only `stock_data/us` was
measured. `fx_data` is a currency-pair universe and `crypto_data` a trading-pair universe;
both are **not** equity delisting universes, and nobody has measured them. The honest
statement about them is "same currently-listed-snapshot construction, **not measured**";
copying the us-only evidence of ENRN / 51 687 into their notes would use one fix to
manufacture **a new false fact**, and the harder kind to spot -- it looks as if it had just
been verified. `test_the_unmeasured_dirs_do_not_borrow_the_us_measurement` guards exactly this
side. Flipping to `pit: false` records **"there is no evidence for the PIT claim"**, not "the
bias has been quantified".

**Why no new schema field** (the third question of this ticket's AC; ruling: not added).
`Contract` is a fixed field list, and `from_dict` **filters** unknown keys by a hard-coded
`known` set -- writing `survivorship_free:` only in the YAML without also changing
`contract.py` / `_TEMPLATE.yaml` / `to_dict` / `warehouse_report` reads back as nothing,
**while looking present in the YAML** (worse than not writing it). In addition `pit` has only
two consumers in the whole repo (`cli.py:1471` prints yes/no, `warehouse_report.py:269` copies
it into the report) and **no gate depends on it** -- a new field with zero gate consumers is
not worth those four edits. So go light: flip the false boolean and write the true fact into
`notes`. `test_an_unknown_contract_field_is_silently_dropped_schema_ruling` pins the fact of
"silent dropping" in the repo, so the next person need not rediscover it.

**The probe pins the spec text, not the data.** The data lives on the borrowed server fornax,
out of CI's reach (the same constraint as qs-5kkj) -- "go ask those 51 687 rows" is not a
criterion that can stay in the repo; "is the repo's spec still saying that sentence without
evidence" is. The guard is **two-way**: it requires the true warning to be there
(`warns_about_the_universe`) and forbids the over-reaching claim from coming back
(`borrows_us_evidence`) -- because a silent docstring and a lying docstring are the same thing
to the reader.

**This file is green now** -- the three contracts flipped to `pit: false` and carry the true
fact, the three `crossasset` loaders (as well as the common seam `_npz_panel` and the module
docstring) carry the warning, and the `xfail(strict=True)` of the four claims was removed. It
stays in the repo as a permanent regression guard: whoever changes `pit` back to `true`,
deletes the warning from a notes / docstring back to silence, or claims the us measurement for
fx/crypto sees it go red immediately.

The positive controls use **semantic labels** ("does the detector fire", "can the gate go
green", "does it fire indiscriminately") and not ordinals: an ordinal copies the fact of
**position** into prose, and any insertion or reorder silently turns it into a falsehood.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from quant.data import crossasset
from quant.data.contract import load_catalog

_CROSSASSET = Path(crossasset.__file__)

#: The three contracts that read the same batch of fornax npz matrices.
_NPZ_CONTRACTS = ("crypto.prices", "fx.rates", "global.equity")
#: The second reader that bypasses `NpzMatrixSource` and reads the same npz batch.
_NPZ_LOADERS = ("crypto_panel", "fx_panel", "global_equity_panel")
#: The only directory that was measured is `stock_data/us`, and it appears only under
#: global.equity / global_equity_panel. The other four texts may only say "same construction,
#: not measured".
_MEASURED = frozenset({"global.equity", "global_equity_panel"})
#: Control group of real PIT: PIT index constituents (including delisted names), EDGAR
#: archived by filing date, ALFRED vintages. They must **keep** `pit: true` -- without this,
#: "the three npz ones are False" could merely be because the probe fires indiscriminately on
#: all contracts, in which case what was fixed is not honesty but the `pit` field being
#: scrapped as a whole.
_GENUINELY_PIT = ("cn.index_components", "us.edgar_fundamentals", "macro.vintage")

#: The statement that "the name list is a backfilled snapshot of today's listings". **Bilingual**
#: -- the contract `notes` are in English, while the `crossasset` docstrings are in Chinese; a
#: detector that only recognises English would demand rewriting the Chinese module into
#: English, which is the probe dictating what language the prose is in, not measuring what the
#: reader was told.
_SNAPSHOT = re.compile(r"currently[\s-]*listed[\s-]*snapshot|在市快照", re.IGNORECASE)
#: Survivorship bias. Deliberately does **not** require a negative sentence -- a warning that forces
#: the reader to spot the negation to avoid misreading it should not be written that way.
_BIAS = re.compile(r"survivor(?:ship)?[\s-]*bias|幸存者偏差", re.IGNORECASE)
#: Where to go: the reader must be able to find that measurement, otherwise it is just an adjective
#: that cannot be verified.
_POINTER = re.compile(r"NpzMatrixSource|qs-5kkj", re.IGNORECASE)
#: us-only evidence -- what qs-5kkj measured on 2026-08-02 only on `stock_data/us`.
_US_EVIDENCE = re.compile(
    r"\bENRN\b|\bLEH\b|\bWCOM\b|\bSIVB\b|51[\s,_]?687|16[\s,_]?778|46[\s,_]?657"
)
#: An admission that "this one was not measured".
_UNMEASURED = re.compile(r"not\s+(?:yet\s+)?(?:been\s+)?measured|unmeasured|未实测", re.IGNORECASE)


def warns_about_the_universe(text: str) -> bool:
    """Does this text tell the reader: the name list is a backfilled snapshot of today's listings,
    and gives a place where the measurement can be found.

    All three are required. Saying only `survivorship bias` without the construction leaves the
    reader not knowing what to doubt; saying the construction without a place to go leaves the
    reader unable to find the qs-5kkj measurement and only able to choose to believe -- and
    what this ticket fixes is exactly "the reader is asked to believe".
    """
    return bool(_SNAPSHOT.search(text) and _BIAS.search(text) and _POINTER.search(text))


def borrows_us_evidence(text: str) -> bool:
    """Moves the measured evidence of `stock_data/us` into the description of a dataset that was not
    measured.
    """
    return bool(_US_EVIDENCE.search(text))


def admits_it_is_unmeasured(text: str) -> bool:
    """Does it admit "this one was not measured" -- unmeasured and measured-clean are two completely
    different things to the reader.
    """
    return bool(_UNMEASURED.search(text))


def docstrings_of(source: str, names: tuple[str, ...]) -> dict[str, str]:
    """The docstrings of these functions in `source` (no docstring -> empty string).

    Reads the **repo's source** with the AST, not `fn.__doc__`: the latter is None under
    `python -OO`, and a gate that turns green because of an interpreter flag is not a gate. It
    recognises docstrings only and not `#` comments -- a docstring is the **spec** (the reader
    can see it in `help()`), a comment is only an aside.
    """
    out = dict.fromkeys(names, "")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name in out:
            out[node.name] = ast.get_docstring(node) or ""
    return out


def loader_docstrings() -> dict[str, str]:
    return docstrings_of(_CROSSASSET.read_text(encoding="utf-8"), _NPZ_LOADERS)


def spec_texts() -> dict[str, str]:
    """The six spec texts a reader may read: the `notes` of three contracts + the docstrings of
    three loaders.
    """
    catalog = load_catalog()
    return {cid: catalog[cid].notes for cid in _NPZ_CONTRACTS} | loader_docstrings()


def test_the_npz_contracts_do_not_declare_themselves_point_in_time() -> None:
    """Core contract: `pit` by the definition of `_TEMPLATE.yaml:28` = no look-ahead, while a
    backfilled list of today's listings has look-ahead.

    Compare the dicts item by item rather than `all(...)`: the failure message must say directly
    **which ones** still declare true.
    """
    catalog = load_catalog()

    assert {cid: catalog[cid].pit for cid in _NPZ_CONTRACTS} == dict.fromkeys(_NPZ_CONTRACTS, False)


def test_the_npz_contracts_notes_tell_the_reader_how_the_universe_was_built() -> None:
    """The reverse half: flipping the boolean only stops the lying; `notes` is where the reader
    learns what to doubt.

    `_TEMPLATE.yaml:35` requires notes to write "the typical way to MISUSE this dataset" -- for
    these three, the typical misuse is running a cross-section on it and **believing a positive
    result**. If only `pit` is changed to false while notes stay silent, the reader sees a
    boolean with no explanation, and the next person may well helpfully change it back.
    """
    notes = {cid: warns_about_the_universe(text) for cid, text in spec_texts().items()}

    assert {k: v for k, v in notes.items() if k in _NPZ_CONTRACTS} == dict.fromkeys(
        _NPZ_CONTRACTS, True
    )


def test_the_crossasset_loaders_warn_their_own_readers() -> None:
    """The second reader: the three `crossasset` loaders bypass `NpzMatrixSource` and read the same
    npz batch.

    qs-5kkj fixed the adapter road; someone who takes this road still reads zero warning --
    `fx_panel` / `crypto_panel` have no docstring at all. This is exactly what qs-5kkj's own
    `_NOTES` allowlist comment demands: "every new consumer of the npz panel must be added".
    """
    docs = {name: warns_about_the_universe(text) for name, text in loader_docstrings().items()}

    assert docs == dict.fromkeys(_NPZ_LOADERS, True)


def test_the_unmeasured_dirs_do_not_borrow_the_us_measurement() -> None:
    """Scope discipline: only `stock_data/us` was measured; elsewhere one may only say "same
    construction, not measured".

    Both sides are verified. **No over-claiming**: copying ENRN / 51 687 into the fx/crypto
    notes would use one fix to manufacture a new false fact. **Must self-admit**: all six texts
    must say which part of themselves was not measured -- the 11 non-US directories of
    `global.equity` were equally not measured, and holding the us measurement is not holding
    its own.
    """
    texts = spec_texts()

    borrowed = {k: borrows_us_evidence(v) for k, v in texts.items() if k not in _MEASURED}
    silent = {k: not admits_it_is_unmeasured(v) for k, v in texts.items()}

    assert borrowed == dict.fromkeys(borrowed, False)
    assert silent == dict.fromkeys(silent, False)


def test_the_probe_does_not_fire_on_genuinely_pit_datasets_positive_control() -> None:
    """Positive control (**does it fire indiscriminately**): the truly-PIT contracts must keep `pit:
    true`.

    PIT index constituents (including delisted names), EDGAR archived by filing date, ALFRED
    vintages -- the `pit` of these three is **right**. Without this control, "the three npz
    ones became False" could also be because someone scrapped the `pit` field as a whole, and
    that is not honesty, it is taking the instrument apart.
    """
    catalog = load_catalog()

    assert {cid: catalog[cid].pit for cid in _GENUINELY_PIT} == dict.fromkeys(_GENUINELY_PIT, True)


def test_the_warning_check_answers_both_directions_positive_control() -> None:
    """Positive control (**does the detector fire / can the gate go green**).

    Verify only the "fires" side and an always-false detector looks identical to a real gate;
    verify only the "green" side and the only way to satisfy it may be to delete the words
    clean -- and that destroys the entire value of this fix.
    """
    honest = (
        "The ticker list is the vendor's currently-listed snapshot back-filled through history, so "
        "this universe is survivor-biased; see NpzMatrixSource for the measurement (qs-5kkj)."
    )

    # The Chinese side must be verified too: the contract notes are in English and the
    # crossasset docstrings in Chinese; if only half of the bilingual branch were verified, the
    # other half would be dead code nobody measured -- and it guards exactly the three
    # docstrings this ticket changes.
    honest_zh = (
        "宇宙是当前在市快照 + 向前回填,退市的名字不在矩阵里(幸存者偏差),"
        "完整实测见 NpzMatrixSource。"
    )

    assert warns_about_the_universe(honest)
    assert warns_about_the_universe(honest_zh)
    assert not warns_about_the_universe("")  # no docstring at all
    assert not warns_about_the_universe("price panel complete; carry is NOT here.")  # silent
    assert not warns_about_the_universe(
        "stock_data/<country> npz -> (date x ticker) close。"
    )  # silent
    assert not warns_about_the_universe(
        "survivorship bias applies."
    )  # has the words, but no construction and no place to go
    # States the construction and the bias, but the reader has no way to verify -- an adjective that
    # demands to be believed
    assert not warns_about_the_universe("a currently-listed snapshot; survivorship bias is severe.")
    assert not warns_about_the_universe("当前在市快照,幸存者偏差严重。")


def test_the_scope_guard_separates_measured_from_assumed_positive_control() -> None:
    """Positive control (**can the scope-discipline gate really fire**).

    The over-claiming version carries us-only evidence and does not admit "not measured"; the
    honest version points to the us measurement **as corroboration of the construction** while
    saying outright that this one was not measured. The detector must tell the two apart --
    otherwise "no over-claiming" is only because it never fires.
    """
    borrowed = (
        "currently-listed snapshot, survivor-biased — measured 2026-08-02: 51 687 pairs, ENRN "
        "absent (NpzMatrixSource)."
    )
    honest = (
        "same currently-listed-snapshot construction as stock_data/us (survivor-biased there, "
        "NpzMatrixSource / qs-5kkj); this dir has not been measured."
    )

    assert borrows_us_evidence(borrowed)
    assert not admits_it_is_unmeasured(borrowed)
    assert not borrows_us_evidence(honest)
    assert admits_it_is_unmeasured(honest)
    assert warns_about_the_universe(
        honest
    )  # the honest version still passes the "is the real warning there" gate


def test_the_docstring_reader_ignores_comments_positive_control() -> None:
    """Positive control (**what is measured is the docstring, not the comment**).

    A warning written after `#` does not appear in `help()` and the reader still cannot see it
    -- the two differ in severity, and measuring them separately shows which one to fix.
    """
    comment_only = (
        "def fx_panel():\n"
        "    # currently-listed snapshot, survivor-biased — see NpzMatrixSource\n"
        "    pass\n"
    )
    real = (
        "def fx_panel():\n"
        '    """currently-listed snapshot, survivor-biased — see NpzMatrixSource."""\n'
    )

    assert docstrings_of(comment_only, ("fx_panel",)) == {"fx_panel": ""}
    assert warns_about_the_universe(docstrings_of(real, ("fx_panel",))["fx_panel"])


def test_an_unknown_contract_field_is_silently_dropped_schema_ruling(tmp_path: Path) -> None:
    """Ruling record (this ticket's AC third question): **do not** add a `survivorship_free` field,
    because a half-way addition fails silently.

    `Contract.from_dict` filters unknown keys by a hard-coded `known` set. Adding a field only in
    the YAML without also changing `contract.py` / `_TEMPLATE.yaml` / `to_dict` /
    `warehouse_report` reads back as nothing, **while looking present in the YAML** -- an
    outcome worse than not writing it. This pins that behaviour as an executable fact.

    It also verifies that the `pit` field **really is read in**: otherwise "all three are False"
    above could merely be because `from_dict` is not parsing it at all.
    """
    (tmp_path / "fake.yaml").write_text(
        "id: fake.npz\nsource: crossasset\nstage: raw\npath: x/{c}.npz\ngrain: n x date\n"
        "schema:\n  date: datetime\n  close: float\npit: true\nsurvivorship_free: false\n",
        encoding="utf-8",
    )

    c = load_catalog(tmp_path)["fake.npz"]

    assert c.pit is True  # the field really is parsed
    assert not hasattr(c, "survivorship_free")  # the unknown key is silently dropped
    assert "survivorship_free" not in c.to_dict()
