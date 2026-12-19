"""Small research packages moved out of src (qs-6yyk.13, shrink epic qs-6yyk).

Narrowed scope (new user criterion, 2026-08-18): statically "zero importers" does not mean
"unused" -- agents often use tools ad hoc to fetch results, import without leaving a record; the
shrink may only delete RETIRED / OUTDATED / DUPLICATE, and toolbox modules are not moved out of
the ``quant.*`` namespace. So this ticket ended up doing only two groups of moves:

* ``quant.sit`` (876 LOC, 7 files): the only consumer is ``research/sit_reproduction/reproduce.py``;
  ledger family ``sit`` has 3 REJECT (a REJECT reproduction package, not a toolbox). ``rg -l
  "import torch" src/quant`` hits only sit/*. Moved to ``research/sit_reproduction/sit/`` (still
  a package, for relative imports from ``reproduce.py``).
* ``quant.sentiment`` (126 LOC): 0 src consumers, itself does ``from quant.macro.indicators
  import rolling_z`` -- its 4 pure functions are the same family as their target module
  (dedup, not "unused"), merged into ``quant.macro.indicators``, package deleted.

The four Grinold modules ``quant.alpha.{decay,orthogonalize,breadth,forecast}`` (287 LOC) were
**rolled back**: the initial audit judged 0 src consumers (counting ``orthogonalize`` in, then
found that ``gram_schmidt_orthogonalize`` is a toolbox function (qs-6yyk criterion correction);
the consumer epa_v2 already moved to research/pods/podF2 with qs-6yyk.12, not moved); but
decay/breadth/forecast belong to the research toolbox (signal decay / breadth law / Grinold
refinement rules), and under the new criterion they are not moved out for statically zero
importers -- left in ``quant.alpha`` unchanged, no modifications at all.

This is a wrap-up probe, not a bug probe: red then green within the same PR, no xfail -- a
permanent regression guard (if anyone adds sit/sentiment back into src, or wrongly moves the
four Grinold modules out of src, it goes red immediately).

The positive control pins "the probe measures these modules, not spelling":
``quant.macro.overlay`` (the VRP regime gate, the only PASS row), ``quant.model.ensemble`` (5
src consumers), and ``quant.data.sentiment`` (a different package with the same name prefix,
data layer, outside this ticket's scope) must all remain importable; the 4 merged sentiment
function names must now appear in ``quant.macro.indicators``; the four Grinold modules
(including ``orthogonalize``) must still be in ``quant.alpha`` with ``__all__`` unchanged.
"""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


# --- quant.sit retired from src -------------------------------------------------------


def test_quant_sit_is_gone_from_src() -> None:
    assert find_spec("quant.sit") is None, (
        "quant.sit should have moved out of src (research code, 0 src consumers)"
    )


def test_sit_reproduction_research_home_exists() -> None:
    assert (REPO / "research" / "sit_reproduction" / "reproduce.py").exists()
    assert (REPO / "research" / "sit_reproduction" / "sit" / "__init__.py").exists()


def test_pyproject_has_no_quant_sit_mypy_override() -> None:
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert "quant.sit.model" not in text
    assert "quant.sit.train" not in text


# --- quant.sentiment merged into quant.macro.indicators --------------------------------


def test_quant_sentiment_package_is_gone() -> None:
    assert find_spec("quant.sentiment") is None, (
        "quant.sentiment (factorisation layer, 4 pure functions) should have been merged into quant.macro.indicators"
    )


@pytest.mark.parametrize(
    "name",
    ["rolling_percentile", "composite_index", "fear_greed_from_macro", "contrarian_signal"],
)
def test_sentiment_functions_now_live_in_macro_indicators(name: str) -> None:
    import quant.macro.indicators as indicators

    assert hasattr(indicators, name), f"{name} should have been merged into quant.macro.indicators"
    assert callable(getattr(indicators, name))


def test_macro_indicators_rolling_z_still_importable_positive_control() -> None:
    """rolling_z is a native function of macro.indicators (sentiment used to re-export it from
    here); it must stay as-is.
    """
    from quant.macro.indicators import rolling_z

    assert callable(rolling_z)


# --- Grinold four: reverted to src, positive controls only -----------------------------


@pytest.mark.parametrize(
    "module",
    [
        "quant.alpha.decay",
        "quant.alpha.breadth",
        "quant.alpha.forecast",
        "quant.alpha.orthogonalize",
    ],
)
def test_grinold_modules_stay_in_src_positive_control(module: str) -> None:
    """Toolbox modules are not moved out of the quant.* namespace for statically zero importers
    (user criterion, 2026-08-18).
    """
    assert find_spec(module) is not None, (
        f"{module} should still be in src (toolbox, not RETIRED/OUTDATED)"
    )


def test_grinold_alpha_dunder_all_is_unchanged() -> None:
    import quant.alpha as alpha

    for name in (
        "half_life",
        "ic_decay_profile",
        "mean_reversion_speed",
        "information_coefficient",
        "fundamental_law",
        "transfer_coefficient",
        "grinold_forecast",
        "gram_schmidt_orthogonalize",
        "symmetric_orthogonalize",
    ):
        assert name in alpha.__all__, (
            f"the re-export of {name} should still be in quant.alpha.__all__"
        )
        assert callable(getattr(alpha, name))


def test_no_grinold_research_home_leftover() -> None:
    """The research/ copies of the four Grinold modules (products of the earlier move) must be
    cleaned up, leaving no orphan files.
    """
    for stem in ("grinold_decay", "grinold_breadth", "grinold_forecast"):
        assert not (REPO / "research" / f"{stem}.py").exists()


def test_earnings_preannouncement_v2_still_imports_orthogonalize_from_src() -> None:
    """The real consumer (the reason orthogonalize was not moved) must still go through
    quant.alpha.orthogonalize.
    """
    text = (
        REPO / "research" / "pods" / "podF2_preannounce_neutral" / "earnings_preannouncement_v2.py"
    ).read_text(encoding="utf-8")
    assert "from quant.alpha.orthogonalize import gram_schmidt_orthogonalize" in text


# --- Positive controls: untouched neighbours ------------------------------------------


def test_macro_overlay_still_importable_positive_control() -> None:
    assert find_spec("quant.macro.overlay") is not None


def test_model_ensemble_still_importable_positive_control() -> None:
    assert find_spec("quant.model.ensemble") is not None


def test_data_sentiment_package_still_importable_positive_control() -> None:
    """quant.data.sentiment is the data collection layer (a different package with the same name
    prefix), outside this ticket's scope, and must stay as-is.
    """
    assert find_spec("quant.data.sentiment") is not None

    from quant.data.sentiment.sources.alt_me_fng_src import SENTIMENT_COLS

    assert SENTIMENT_COLS
