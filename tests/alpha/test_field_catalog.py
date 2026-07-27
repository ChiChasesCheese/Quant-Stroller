"""field_catalog — one owner for panel field names + their LLM semantic cards (qs-06b).

``FIELD_CARDS`` used to live in ``alpha.jungle.proposer`` while the field *names* were owned
by ``alpha.providers``. Nothing tied the two together, so the prompt could describe a field no
provider emits, or (the failure mode that actually bit — ``short_int``) a provider could ship a
field the prompt has never heard of. The proposer then hands an LLM a field name with no unit,
no cadence and no sign convention, and gets back economically illiterate formulas — silently,
because a missing card falls back to the string ``"a supplied panel"``.

The load-bearing test here is :func:`test_every_provider_field_has_a_card`. It does not trust
any declaration: it **runs** every provider on hermetic injected data and takes the panel keys
they really emit, then asserts the card set matches exactly, in both directions. A new provider,
or a renamed panel key, fails this test on the commit that introduces it — which is the only
thing that makes the desync impossible rather than merely unlikely.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from quant.alpha import providers as prov

# --------------------------------------------------------------- hermetic provider fixtures

_DATES = pd.date_range("2020-01-01", periods=6, freq="B", tz="UTC")
_CODES = ["AAA", "BBB"]
_EMPTY = pd.DataFrame()


def _edgar_records() -> pd.DataFrame:
    """One filing per US concept — enough for every ``_US_MAP`` panel plus derived ``roe``."""
    return pd.DataFrame(
        [
            {
                "ticker": "AAA",
                "cik": "1",
                "concept": concept,
                "period_start": pd.NaT,
                "period_end": pd.Timestamp("2019-09-30", tz="UTC"),
                "filed_date": pd.Timestamp("2019-11-01", tz="UTC"),
                "value": 10.0,
                "form": "10-Q",
                "unit": "USD",
            }
            for concept in prov.FundamentalProvider._US_MAP.values()
        ]
    )


class _StubCnPanel:
    """Stands in for ``cn_ashare.CnPanel``: both accessors the CN branch calls."""

    def _frame(self, _field: str) -> pd.DataFrame:
        return pd.DataFrame(1.0, index=_DATES, columns=_CODES)

    valuation = _frame
    fundamental = _frame


def _lending_events() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["AAA"],
            "asof_date": [_DATES[0]],
            "borrow_fee_bps": [50.0],
            "utilization": [0.4],
        }
    )


def _providers() -> list[tuple[str, Any, str]]:
    """(label, provider, market) for every provider that emits *named* non-OHLCV panels.

    ``OHLCVProvider`` is excluded on purpose: its keys are the price vocabulary the proposer
    already documents in its base prompt (``_FIELDS``), not cross-modal extras needing a card.
    """
    return [
        (
            "fundamental.us",
            prov.FundamentalProvider(
                "us.stock", records=_edgar_records(), dates=_DATES, codes=_CODES
            ),
            "us.stock",
        ),
        ("fundamental.cn", prov.FundamentalProvider("cn.stock", panel=_StubCnPanel()), "cn.stock"),
        ("guidance", prov.GuidanceProvider("cn.stock", forecast=_EMPTY), "cn.stock"),
        ("margin", prov.MarginProvider("cn.stock", mtss=_EMPTY), "cn.stock"),
        ("billboard", prov.BillboardProvider("cn.stock", billboard=_EMPTY), "cn.stock"),
        ("short", prov.ShortInterestProvider("us.stock", events=_EMPTY, dates=_DATES), "us.stock"),
        ("lending", prov.LendingProvider(events=_lending_events(), dates=_DATES), "us.stock"),
        ("sentiment", prov.SentimentProvider("us.stock", sentiment=_EMPTY), "us.stock"),
        (
            "dividend",
            prov.DividendProvider(
                "us.stock",
                dividends=pd.DataFrame(columns=["code", "ts", "value"]),
                dates=_DATES,
                codes=_CODES,
            ),
            "us.stock",
        ),
        (
            "issuance",
            prov.IssuanceProvider("us.stock", records=_EMPTY, dates=_DATES, codes=_CODES),
            "us.stock",
        ),
        (
            "search_trend",
            prov.SearchTrendProvider("us.stock", keywords=["hbm"], dates=_DATES, codes=_CODES),
            "us.stock",
        ),
    ]


def _macro_series_ids() -> list[str]:
    """MacroProvider keys are ``macro_<series_id>`` — chosen per run, so the ids the catalog
    can speak to come from MacroProvider.CARDS itself."""
    from quant.alpha.field_catalog import macro_series_ids

    return sorted(macro_series_ids())


def _emitted_fields() -> dict[str, str]:
    """field name -> owning provider label, taken from real ``panels()`` output."""
    owner: dict[str, str] = {}
    for label, provider, market in _providers():
        for key in provider.panels(market):
            owner.setdefault(key, label)
    macro = prov.MacroProvider(
        "us.stock", series=_EMPTY, series_ids=_macro_series_ids(), dates=_DATES, codes=_CODES
    )
    for key in macro.panels("us.stock"):
        owner.setdefault(key, "macro")
    return owner


# ------------------------------------------------------------------------ the desync invariant


def test_every_provider_field_has_a_card() -> None:
    """Cards and provider panel keys are the same set — checked against real ``panels()`` output.

    Both directions matter and fail differently:
    - a provider field with no card → the LLM proposer is handed a bare name and silently
      falls back to ``"a supplied panel"`` (the ``short_int`` class of bug);
    - a card naming no provider field → the prompt documents a ghost, and burns cache prefix
      on prose about a panel nobody emits.
    """
    from quant.alpha.field_catalog import card_for, known_fields

    emitted = _emitted_fields()
    assert emitted, "fixture built no panels — the test would be vacuous"

    uncarded = sorted(f for f in emitted if not card_for(f).carded)
    assert not uncarded, (
        "provider fields with no semantic card (rename/new-provider desync): "
        f"{[(f, emitted[f]) for f in uncarded]}"
    )

    ghosts = sorted(known_fields() - set(emitted))
    assert not ghosts, f"cards naming fields no provider emits: {ghosts}"


def test_cards_are_owned_by_the_provider_that_emits_the_field() -> None:
    """Each card lives on the provider class that emits it — that is what "one owner" means.

    Without this, ``field_catalog`` degenerates back into a second, central dict that a
    provider rename can drift away from.
    """
    from quant.alpha.field_catalog import owner_of

    for field, label in _emitted_fields().items():
        cls = owner_of(field)
        assert cls is not None, f"{field} has no owning provider class"
        # macro panels are namespaced macro_<series_id>; the card key is the bare id
        key = field.removeprefix("macro_") if label == "macro" else field
        assert key in cls.CARDS, f"{field} card is not on {cls.__name__}"
        assert label.split(".")[0].replace("_", "") in cls.__name__.lower(), (
            f"{field} is emitted by {label} but its card sits on {cls.__name__}"
        )


def test_macro_namespace_is_stripped_before_lookup() -> None:
    from quant.alpha.field_catalog import card_for

    assert card_for("macro_fed_funds").text == prov.MacroProvider.CARDS["fed_funds"]
    assert card_for("macro_fed_funds").carded
    # the BARE series id is not a panel key — only the namespaced form is carded
    assert not card_for("fed_funds").carded
    # an unknown macro series still gets the shape/PIT caveat, but is honestly not "carded"
    unknown = card_for("macro_not_a_series")
    assert not unknown.carded
    assert "macro regime" in unknown.text
    assert not card_for("totally_unknown").carded


# --------------------------------------------------------------------- proposer reads the owner


def test_render_system_reads_cards_from_the_catalog() -> None:
    """The prompt must carry catalog prose — no second copy inside proposer."""
    from quant.alpha.field_catalog import card_for
    from quant.alpha.jungle.proposer import _FIELDS, _SYSTEM, _render_system

    prompt = _render_system((*_FIELDS, "short_interest", "macro_fed_funds", "div_ttm"))
    assert prompt.startswith(_SYSTEM)
    assert "EXTRA FIELDS" in prompt
    for field in ("short_interest", "macro_fed_funds", "div_ttm"):
        assert card_for(field).text in prompt


def test_ohlcv_only_vocabulary_keeps_the_base_prompt_byte_identical() -> None:
    """Cache-prefix contract (unchanged by the move): no extras -> no EXTRA FIELDS section."""
    from quant.alpha.jungle.proposer import _FIELDS, _SYSTEM, _render_system

    assert _render_system(_FIELDS) == _SYSTEM


def test_proposer_does_not_keep_its_own_field_cards_dict() -> None:
    """A module-level ``FIELD_CARDS`` in proposer is exactly the duplicate this ticket removes."""
    from quant.alpha.jungle import proposer

    assert not hasattr(proposer, "FIELD_CARDS")


@pytest.mark.parametrize("field", ["net_income", "short_interest", "div_ttm", "issuance_z"])
def test_cards_state_unit_and_cadence(field: str) -> None:
    """A card exists to tell the model unit / cadence / sign — not just to exist."""
    from quant.alpha.field_catalog import card_for

    text = card_for(field).text
    assert len(text) > 40, f"{field} card is too thin to be economically useful: {text!r}"
    assert "PIT" in text or "daily" in text or "quarterly" in text


# ------------------------------------------------- static guard: EVERY return path, not just
# the one a fixture happens to exercise


def _literal_panel_keys() -> dict[str, set[str]]:
    """Provider class name -> the string panel keys its ``panels()`` returns, read from source.

    The runtime test above can only see the code path its fixture drives; several providers
    have a degenerate early return (``{"x": pd.DataFrame()}``) that a fixture with no data
    stops at, so a rename on the *populated* return would slip past it — which is exactly how
    ``short_int`` survived. This reads the AST instead: every ``return {...}`` literal key and
    every ``out["..."] = ...`` assignment into a returned dict, on every branch.

    Names built dynamically (``FundamentalProvider``'s ``_US_MAP``/``_CN_MAP`` loops,
    ``MacroProvider``'s f-string namespace) are invisible here by construction and are covered
    by :func:`test_every_provider_field_has_a_card` and :func:`test_fundamental_maps_are_carded`.
    """
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(prov))
    found: dict[str, set[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or not node.name.endswith("Provider"):
            continue
        keys: set[str] = set()
        for fn in node.body:
            if not (isinstance(fn, ast.FunctionDef) and fn.name.endswith("panels")):
                continue
            returned_names: set[str] = set()
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Dict):
                    keys |= {
                        k.value
                        for k in sub.value.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)
                    }
                elif isinstance(sub, ast.Return) and isinstance(sub.value, ast.Name):
                    returned_names.add(sub.value.id)
            for sub in ast.walk(fn):
                if not isinstance(sub, ast.Assign):
                    continue
                for target in sub.targets:
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.value, ast.Name)
                        and target.value.id in returned_names
                        and isinstance(target.slice, ast.Constant)
                        and isinstance(target.slice.value, str)
                    ):
                        keys.add(target.slice.value)
        if keys:
            found[node.name] = keys
    return found


def test_every_literal_panel_key_on_every_branch_is_carded() -> None:
    from quant.alpha.field_catalog import card_for

    literal = _literal_panel_keys()
    assert "ShortInterestProvider" in literal, "AST scan found nothing — the guard is vacuous"

    orphans = {
        cls: sorted(k for k in keys if not card_for(k).carded)
        for cls, keys in literal.items()
        if cls != "OHLCVProvider"  # price vocabulary, documented in the base prompt
    }
    orphans = {cls: ks for cls, ks in orphans.items() if ks}
    assert not orphans, f"panel keys emitted but never carded: {orphans}"


def test_fundamental_maps_are_carded() -> None:
    """The two name maps FundamentalProvider loops over are panel keys too — a rename there
    is invisible to the AST scan, so pin them directly against the same CARDS dict."""
    missing = (set(prov.FundamentalProvider._US_MAP) | set(prov.FundamentalProvider._CN_MAP)) - set(
        prov.FundamentalProvider.CARDS
    )
    assert not missing, f"FundamentalProvider map names with no card: {sorted(missing)}"
