"""Short-rate resolution for financing costs (qs-be5w).

The data-layer half of :mod:`quant.core.financing`. That module is pure arithmetic — it takes a
rate and charges it — because a costing primitive in ``core`` must not import ``data`` (it would
make the top-level packages cyclic, and ``lint-imports`` rejects that). Finding out *what* the
rate was on a given day is a data question, so it lives here.

**Time-varying on purpose.** A flat 4% is wrong by ~400bp in both 2009 and 2023, and the financing
charge is large enough for that error to matter: 4%/yr on a 9.2%-vol book is 0.44 of Sharpe, so a
400bp misestimate is worth more Sharpe than most of the alphas this repo hunts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

from quant.core.financing import DEFAULT_ANNUAL_RATE

if TYPE_CHECKING:  # pragma: no cover - annotation only; the runtime import stays lazy
    from quant.data.macro.store import MacroStore

#: The committed macro series used as the USD financing rate (percent, daily, 1990->).
_SERIES = "UST3M"

#: Label for a rate that came off the committed store. ``:network`` is appended when a vendor
#: answered instead — see :func:`short_rate_series`.
_CACHE_LABEL = "ust3m"
_NETWORK_SUFFIX = ":network"


def short_rate_series(
    index: pd.DatetimeIndex,
    *,
    store: MacroStore | None = None,
    allow_network: bool = False,
) -> tuple[pd.Series, str]:
    """``(annual rate aligned to index, source label)``.

    Never returns zero and never raises: an absent macro store (off-host), an empty read, or an
    index that predates the series all fall back to :data:`~quant.core.financing.DEFAULT_ANNUAL_RATE`
    for the uncovered stretch, and the label says which happened. A silent zero is the failure
    mode the whole charge exists to remove, so it is not among the outcomes.

    **Cache-only by default, and the label names the store, not just the series** (qs-e1nu.31).
    This function is on the verdict path — ``run_experiment`` charges financing with it — so
    the number it returns has to be the same number on every machine and from every working
    directory. Two things used to break that, and both are fixed here rather than papered over
    by callers:

    * the store root was the *relative* ``"market_data/macro"``, so launching a run from any
      directory other than the repo root pointed it at an empty tree, which ``MacroStore``
      created and ``load_macro`` then filled **from a vendor**: measured, the financing mean over
      the baseline golden panel went ``0.005739`` -> ``0.000555`` and every Sharpe moved. The
      root is now repo-anchored by :class:`~quant.data.macro.store.MacroStore` itself;
    * the label said ``"ust3m"`` either way — it named which *series* answered, not which
      *store* — so ``assert source == "ust3m"`` guards stayed green across a refetch, and the
      one caller that records it (``research/target_20pct_feasibility.py``) wrote a vendor pull
      into its output as the committed cache. A vendor answer is now labelled
      ``"ust3m:network"``, and it can only happen when the caller asked for it with
      ``allow_network=True``. (The label still stops at ``run_experiment``, which discards it
      before the ledger — that gap is qs-e1nu.33, not this function's to close.)

    ``store`` overrides the committed store (scratch/fixture roots; pass an absolute path).
    """
    fallback = pd.Series(DEFAULT_ANNUAL_RATE, index=index, dtype=float)
    if len(index) == 0:
        return fallback, "default"
    try:
        from quant.data.macro.ingest import macro_panel
        from quant.data.macro.store import MacroStore

        store = store or MacroStore()
        envelope_before = store.fetched_envelope(_SERIES)
        panel = macro_panel(
            [_SERIES],
            index[0].to_pydatetime(),
            index[-1].to_pydatetime(),
            store=store,
            offline=not allow_network,
        )
        # A widened fetch envelope is the store's own record that it went out for this series;
        # a cache hit leaves it untouched. Nothing else in the read can tell the two apart.
        served_by_vendor = allow_network and store.fetched_envelope(_SERIES) != envelope_before
    except Exception:
        return fallback, "default"
    if panel.empty or _SERIES not in panel.columns:
        return fallback, "default"
    # The macro series is quoted in percent; a 5.25% print means 0.0525 of financing.
    rate = (panel[_SERIES].astype(float) / 100.0).reindex(index.union(panel.index)).ffill()
    rate = rate.reindex(index)
    if not rate.notna().any():
        return fallback, "default"
    label = _CACHE_LABEL + (_NETWORK_SUFFIX if served_by_vendor else "")
    covered = float(rate.notna().mean())
    return rate.fillna(DEFAULT_ANNUAL_RATE), (
        label if covered > 0.99 else f"{label}+default({1 - covered:.0%})"
    )
