"""Cross-modal proposer plumbing + seed catalog (qs-sr5).

Two things make the miner able to search past price-volume once a bundle carries extra axes:
(1) the proposer's field vocabulary is a parameter, so a proposal like ``Rank(roe)`` both gets
*emitted* and passes the proposer's own grammar check only when ``roe`` is in scope; (2) the
system prompt gains a semantic card per extra field, so an LLM proposes economically-literate
cross-modal formulas. These tests pin both, plus that every public seed actually evaluates.
Offline, synthetic panels, zero network.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.jungle.dsl import evaluate
from quant.alpha.jungle.proposer import (
    _FIELDS,
    _SYSTEM,
    AlphaJungleError,
    _parse_check,
    _render_system,
)
from quant.alpha.jungle.seeds_crossmodal import CROSSMODAL_SEEDS


def _bundle(extra: tuple[str, ...] = (), n_days: int = 300, n_names: int = 8):
    rng = np.random.default_rng(0)
    idx = pd.date_range("2019-01-01", periods=n_days, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (n_days, n_names)), axis=0), index=idx, columns=cols
    )
    b = {
        "open": close.shift(1).bfill(),
        "high": close + 1.0,
        "low": close - 1.0,
        "close": close,
        "volume": pd.DataFrame(rng.uniform(1e6, 5e6, (n_days, n_names)), index=idx, columns=cols),
    }
    for f in extra:  # a plausible (dates x names) panel for each declared field
        b[f] = pd.DataFrame(rng.uniform(1, 100, (n_days, n_names)), index=idx, columns=cols)
    return b


# ------------------------------------------------------ system prompt / field cards
def test_ohlcv_only_prompt_is_byte_identical_to_base() -> None:
    """Back-compat + cache: an OHLCV vocabulary must reproduce the exact base prompt so the
    cached prefix and every existing proposer test are unchanged."""
    assert _render_system(_FIELDS) == _SYSTEM


def test_extra_fields_append_their_semantic_cards() -> None:
    prompt = _render_system((*_FIELDS, "roe", "net_income"))
    assert prompt.startswith(_SYSTEM)  # base preserved
    assert "EXTRA FIELDS" in prompt
    assert "\n  roe:" in prompt and "\n  net_income:" in prompt
    assert "\n  equity:" not in prompt  # only the declared extras get a card line


# ------------------------------------------------------ proposer field-vocab gate
def test_parse_check_admits_a_crossmodal_field_only_when_in_vocab() -> None:
    _parse_check("Rank(roe)", (*_FIELDS, "roe"))  # in vocab -> ok
    with pytest.raises(AlphaJungleError, match="unknown name"):
        _parse_check("Rank(roe)")  # default OHLCV vocab -> rejected


# ------------------------------------------------------ seed catalog evaluates
@pytest.mark.parametrize("name", sorted(CROSSMODAL_SEEDS))
def test_every_crossmodal_seed_evaluates_to_a_panel(name: str) -> None:
    seed = CROSSMODAL_SEEDS[name]
    b = _bundle(seed.fields)
    fac = evaluate(seed.formula, b)
    assert isinstance(fac, pd.DataFrame)
    assert fac.shape == b["close"].shape
    assert np.isfinite(fac.to_numpy()).any()  # produces real values once windows warm up


def test_seed_needs_its_declared_fields() -> None:
    """A seed's formula references exactly the fields it declares — dropping them fails loud,
    which is what keeps the ``fields`` contract honest."""
    seed = CROSSMODAL_SEEDS["earnings_yield"]
    with pytest.raises(AlphaJungleError):
        evaluate(seed.formula, _bundle())  # no net_income in the bundle


def test_parse_check_admits_dsl_base_fields_beyond_the_proposer_emission_set() -> None:
    """`amount`/`open_` are valid DSL fields (DATA_FIELDS) even though the proposer's default
    emission list omits them — an LLM emitting Ma(amount,20) must not be self-rejected."""
    _parse_check("Ma(amount, 20)")  # default fields, amount is DSL-legal -> ok
    _parse_check("close - open_")  # open_ alias -> ok
    with pytest.raises(AlphaJungleError, match="unknown name"):
        _parse_check("Rank(roe)")  # cross-modal field still gated on being declared


# ------------------------------------------------------ qs-qg3: requirements + few-shot priors
def test_seed_requirements_map_panel_fields_to_data_requirements() -> None:
    """Panel keys (net_income) are not resolve_bundle keys — seeds must expose the provider
    requirement axis (fundamental) so a caller can unlock the right bundle."""
    from quant.alpha.jungle.seeds_crossmodal import FIELD_REQUIREMENTS

    assert FIELD_REQUIREMENTS["net_income"] == "fundamental"
    assert FIELD_REQUIREMENTS["equity"] == "fundamental"
    seed = CROSSMODAL_SEEDS["earnings_yield"]
    assert "fundamental" in seed.requirements
    assert "ohlcv" in seed.requirements
    # every public seed is a price x fundamental prior today
    for s in CROSSMODAL_SEEDS.values():
        assert s.requirements == ("ohlcv", "fundamental")


def test_seed_formulas_for_panels_only_when_fields_present() -> None:
    from quant.alpha.jungle.seeds_crossmodal import seed_formulas_for_panels

    ohlcv_only = {"close", "open", "high", "low", "volume"}
    assert seed_formulas_for_panels(ohlcv_only) == []
    with_ni = ohlcv_only | {"net_income"}
    formulas = seed_formulas_for_panels(with_ni)
    assert CROSSMODAL_SEEDS["earnings_yield"].formula in formulas
    assert CROSSMODAL_SEEDS["gross_profitability"].formula not in formulas  # needs assets too
