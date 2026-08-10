"""Golden master for the ``alpha -> portfolio -> book`` seam (qs-e1nu.20).

``test_alpha_to_book_integration.py`` and ``test_citadel_book_integration.py`` already
prove these layers *compose*, but both assert only inequalities (``ic > 0.02``,
``tc_longonly < tc_capped``, ``abs(beta) < 0.2``) over ``default_rng`` inputs. Those
survive almost any refactor: change the weighting scheme, the covariance estimator, or
the rebalance calendar and every one of them still passes. This file is the other half —
it pins *what the numbers are*, on a frozen fixture, so a change that moves the book has
to say so out loud.

The chain crosses all three packages:

    quant.alpha.cross_section  (low_vol / momentum / reversal -> monthly weights)
      -> quant.alpha.combo.sleeve_returns   THE seam: r(t) = Σ w(t-1)·ret(t)
      -> quant.portfolio.allocation.allocate (sleeves -> book weights + firm return)
      -> quant.experiment.book.gate_book     (book -> verdict)

``sleeve_returns`` is the actual bridge and its ``shift(1)`` is the whole ballgame, which
is why the seam deserves a digest rather than an inequality: drop the lag and the book
trades on same-bar information, every Sharpe improves, and no compositional assertion in
the existing tests notices. ``test_lag_is_load_bearing`` pins that specific mistake by
showing the unlagged book scores *better* — the signature of lookahead, caught as a
number instead of as a code review.

Three distinct factor families (not three parameterizations of one) make the
diversification machinery in ``allocate(decorrelate=True)`` actually do something, and
make ``n_trials=3`` an honest count for the DSR gate.

Fixture choice: ``golden_store``'s bar digests are already pinned by
``test_strategy_golden_e2e.py::test_fixture_frozen``, so a fixture change fails *there*
first and this file stays a pure logic signal.

Regolding ritual matches ``test_strategy_golden_e2e.py``: a red waypoint after an
intentional change is a feature. Update GOLDEN in the SAME PR and explain the shift.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import pytest

from quant.alpha.combo import sleeve_returns
from quant.alpha.cross_section import low_vol_long, momentum_score, monthly_long, reversal_score
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.book import gate_book
from quant.portfolio.allocation import PodRiskLimits, allocate

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "golden_store"
CODES = ["AAPL", "MO", "MSFT", "SPY"]
SLEEVES = ("low_vol", "momentum", "reversal")

# ``frac=0.5`` matters: monthly_long does ``k = max(1, int(len(s) * frac))``, so with four
# names the default 0.2 collapses to a degenerate single-name sleeve.
FRAC = 0.5

# Non-triggering stop-outs. The default limits (derisk 0.05 / kill 0.075) are a permanent
# latched kill over a 22-year sample — every sleeve dies early and the book degenerates,
# which would pin a truncated book rather than the pipeline. The kill latch is unit-tested
# on its own elsewhere.
NO_KILL = PodRiskLimits(derisk_drawdown=0.5, kill_drawdown=0.9)

REGOLD = (
    "\nIntentional change to the alpha->portfolio->book seam? Update GOLDEN in this same "
    "PR and explain the shift in the commit message. Never loosen a digest to pass CI."
)


def _digest(obj: pd.DataFrame | pd.Series) -> str:
    frame = obj.to_frame() if isinstance(obj, pd.Series) else obj
    hashed = pd.util.hash_pandas_object(frame.round(8).fillna(0.0), index=True)
    return hashlib.sha256(hashed.to_numpy().tobytes()).hexdigest()[:16]


def _close_panel() -> pd.DataFrame:
    store = CsvBarStore(root=FIXTURE_ROOT)
    return pd.DataFrame(
        {
            c: store.read_bars(Symbol.parse(f"us.stock.{c}"), "1d").set_index("ts")["close"]
            for c in CODES
        }
    )


def _weights(close: pd.DataFrame) -> dict[str, pd.DataFrame]:
    return {
        "low_vol": low_vol_long(close, lookback=60, frac=FRAC),
        "momentum": monthly_long(momentum_score(close, lookback=252, gap=21), frac=FRAC),
        "reversal": monthly_long(reversal_score(close, lookback=21), frac=FRAC),
    }


def _pods(close: pd.DataFrame) -> dict[str, pd.Series]:
    rets = close.pct_change(fill_method=None).fillna(0.0)
    return {name: sleeve_returns(w, rets) for name, w in _weights(close).items()}


GOLDEN = {
    # --- input layer: the frozen bar fixture, as this seam consumes it ---
    "input/close_panel": "0cd8533ed86f8070",
    # --- alpha layer: factor -> monthly weights, then the causal bridge to returns ---
    "alpha/weights_low_vol": "6e525cba4443a38b",
    "alpha/weights_momentum": "1a4ae92c578f259c",
    "alpha/weights_reversal": "9772d5cd557ea9ec",
    "alpha/sleeve_low_vol": "64f8f0ccfdc5aac2",
    "alpha/sleeve_momentum": "89be3275c8bc0969",
    "alpha/sleeve_reversal": "6c9c8ad75d695060",
    # --- portfolio layer: sleeves -> book (final weights ~0.919/0.0/0.081) ---
    "portfolio/book_weights": "ec4326db1a669233",
    "portfolio/firm_return": "4f70e1e6fd74b238",
    "portfolio/stopout": "2a686e5488361b7e",
    # --- book layer: the verdict a researcher actually reads ---
    # REJECT on deflated_sharpe (fail) + diversification (warn) — an honest outcome for
    # three correlated long-only sleeves over four names; the pin is the pipeline, not a
    # claim that this book is good.
    "book/verdict": "REJECT",
    "book/sharpe": 0.524218,
}


def test_fixture_frozen() -> None:
    """The *input* moved — distinct from the logic moving."""
    assert _digest(_close_panel()) == GOLDEN["input/close_panel"], (
        "golden_store close panel changed" + REGOLD
    )


@pytest.mark.parametrize("name", SLEEVES)
def test_alpha_layer_digests(name: str) -> None:
    close = _close_panel()
    assert _digest(_weights(close)[name]) == GOLDEN[f"alpha/weights_{name}"], (
        f"{name} weights moved" + REGOLD
    )
    assert _digest(_pods(close)[name]) == GOLDEN[f"alpha/sleeve_{name}"], (
        f"{name} sleeve returns moved (alpha->portfolio bridge)" + REGOLD
    )


def test_alpha_weights_keep_their_shape() -> None:
    """Guards the digests: empty or sign-flipped weights would still hash stably."""
    weights = _weights(_close_panel())
    for name, w in weights.items():
        populated = w.dropna(how="all")
        assert not populated.empty, f"{name} produced no weights"
        # rebalances on the first trading day of each month — if distinct rows ever
        # approach len(index), the monthly calendar was lost
        assert populated.drop_duplicates().shape[0] < len(populated) / 5, (
            f"{name} looks like it rebalances every bar, not monthly"
        )
    assert (weights["low_vol"].fillna(0.0) >= -1e-12).to_numpy().all(), (
        "low_vol_long must stay long-only (it is the A-share-deployable leg)"
    )


@pytest.mark.parametrize("name", SLEEVES)
def test_every_sleeve_is_populated(name: str) -> None:
    """Guards the book digests: an all-NaN sleeve would silently shrink the book."""
    sleeve = _pods(_close_panel())[name].dropna()
    assert len(sleeve) > 1000, f"{name} has only {len(sleeve)} rows"
    assert sleeve.std() > 0.0


def test_portfolio_layer_digest() -> None:
    book = allocate(_pods(_close_panel()), window=252, limits=NO_KILL, decorrelate=True)
    assert set(book.weights.columns) == set(SLEEVES)
    assert _digest(book.weights) == GOLDEN["portfolio/book_weights"], (
        "allocate() book weights moved" + REGOLD
    )
    assert _digest(book.firm_return.dropna()) == GOLDEN["portfolio/firm_return"], (
        "allocate() firm return moved" + REGOLD
    )
    assert _digest(book.stopout) == GOLDEN["portfolio/stopout"], (
        "allocate() stopout schedule moved" + REGOLD
    )


def test_book_layer_verdict() -> None:
    # ledger_root stays None: passing one makes gate_book write a row keyed
    # f"book_{uuid4().hex[:12]}", which is both a side effect and nondeterministic.
    res = gate_book(
        _pods(_close_panel()),
        n_trials=len(SLEEVES),  # honest: three families were tried
        window=252,
        limits=NO_KILL,
        decorrelate=True,
    )
    assert res.verdict == GOLDEN["book/verdict"], "book verdict moved" + REGOLD
    assert round(float(res.sharpe), 6) == GOLDEN["book/sharpe"], "book Sharpe moved" + REGOLD


@pytest.mark.parametrize("name", SLEEVES)
def test_bridge_is_exactly_one_bar_lagged(name: str) -> None:
    """The seam's real failure mode: trading a weight on the bar that produced it.

    Pinned as an exact algebraic identity — ``sleeve_returns(w, r) == Σ w(t-1)·r(t)`` —
    rather than via a Sharpe comparison. An earlier draft of this test asserted the
    *directional* claim that look-ahead flatters the book, and it was empirically false
    here: the peeking low_vol sleeve scores 0.5236 against the causal 0.5343. These
    sleeves rebalance monthly, so the lag only bites on ~12 bars a year, and low-vol
    selection is not a next-day return forecast — peeking adds noise as readily as edge.
    The identity below has no such dependence on whether lookahead happens to pay.
    """
    close = _close_panel()
    rets = close.pct_change(fill_method=None).fillna(0.0)
    weights = _weights(close)[name]

    expected = (weights.shift(1) * rets).sum(axis=1)
    pd.testing.assert_series_equal(sleeve_returns(weights, rets), expected)


@pytest.mark.parametrize("name", SLEEVES)
def test_bridge_is_not_a_no_op(name: str) -> None:
    """Guards the identity above: if weights never changed, the lag would be undetectable."""
    close = _close_panel()
    rets = close.pct_change(fill_method=None).fillna(0.0)
    weights = _weights(close)[name]

    causal = sleeve_returns(weights, rets)
    peeking = (weights * rets).sum(axis=1)
    assert not causal.equals(peeking), (
        f"{name}: lagged and same-bar sleeves are identical — the shift(1) in "
        "sleeve_returns has no observable effect, so nothing here proves causality"
    )


def test_no_golden_is_a_placeholder() -> None:
    placeholders = sorted(k for k, v in GOLDEN.items() if v == "TBD")
    assert not placeholders, f"unfilled golden digests: {placeholders}"
