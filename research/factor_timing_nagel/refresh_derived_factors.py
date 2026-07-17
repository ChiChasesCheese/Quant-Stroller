"""Refresh the derived factor libraries into the standardized FactorReturnStore.

The all-weather tool reads ONE store (``market_data/factors``) under the
``(factor_id, date, ret)`` contract. Ken French US series arrive via the
cache-first vendor path; the *derived* libraries are produced by our own
pipelines and persisted here:

* ``FX_*``     — Yahoo majors, monthly L/S baskets (mom / rev / low-vol / tsm);
* ``CRYPTO_*`` — OKX weekly baskets compounded to calendar months;
* ``CN_*``     — fornax jqdata individual-stock cross-section
  (``cn_stock_factors.py`` output ``cn_factors_long.csv``, rsync'd back).

Retention discipline: factor returns are derived zero-cost strategy series (NOT
market bars), so they are committed — reruns append/dedup via the store.

Usage:  uv run python research/factor_timing_nagel/refresh_derived_factors.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from quant.data.factors.base import FACTOR_COLS
from quant.data.factors.store import FactorReturnStore

sys.path.insert(0, str(Path(__file__).parent))
from cross_market import (
    cn_factor_panel as cn_index_factor_panel,
)
from cross_market import (
    crypto_factor_panel,
    fx_factor_panel,
)

_HERE = Path(__file__).parent


def _drop_unfinished_month(panel: pd.DataFrame) -> pd.DataFrame:
    """Drop the trailing month if it hasn't completed yet — a half-month stamped as a
    month-end return would poison predictors and the deploy target book."""
    if panel.empty:
        return panel
    # strict: a month-end stamp survives only once that month is fully over —
    # i.e. it must predate the START of the current month.
    now = pd.Timestamp.now(tz="UTC")
    return panel[panel.index < now.normalize().replace(day=1)]


def _to_long(panel: pd.DataFrame, prefix: str) -> pd.DataFrame:
    renamed = panel.rename(columns=lambda c: f"{prefix}{c.split('_', 1)[-1].upper()}")
    long = renamed.stack().rename("ret").reset_index()
    long.columns = ["date", "factor_id", "ret"]
    return long[FACTOR_COLS]


def _monthly(panel: pd.DataFrame) -> pd.DataFrame:
    """Compound sub-monthly (weekly) factor returns to calendar months (UTC month end)."""
    out = (1.0 + panel).resample("ME").prod() - 1.0
    # drop months with no underlying observations (prod of empty = 1 -> ret 0)
    counts = panel.resample("ME").count()
    out = out.where(counts > 0)
    out.index = pd.DatetimeIndex(out.index).normalize()
    return out.dropna(how="all")


def refresh(store: FactorReturnStore) -> dict[str, int]:
    written: dict[str, int] = {}

    fx = _drop_unfinished_month(fx_factor_panel())  # monthly already
    written["fx"] = store.write(_to_long(fx, "FX_"))

    crypto = _drop_unfinished_month(_monthly(crypto_factor_panel()))  # weekly -> monthly
    written["crypto"] = store.write(_to_long(crypto, "CRYPTO_"))

    # CN individual-stock library: fornax output, already in long store format
    cn_csv = _HERE / "cn_factors_long.csv"
    if cn_csv.exists():
        cn = pd.read_csv(cn_csv)
        cn["date"] = pd.to_datetime(cn["date"], utc=True)
        written["cn_stock"] = store.write(cn[FACTOR_COLS])
    else:
        written["cn_stock"] = 0

    # CN index-spread library (the LOW-dimensional arm of the ladder) — kept under
    # a distinct CNIDX_ prefix so the two arms never mix in one pooled book.
    cn_idx = _drop_unfinished_month(cn_index_factor_panel())
    cn_idx = cn_idx.rename(columns=lambda c: c.replace("cn_", "CNIDX_").upper())
    long = cn_idx.stack().rename("ret").reset_index()
    long.columns = ["date", "factor_id", "ret"]
    written["cn_index"] = store.write(long[FACTOR_COLS])

    return written


def main() -> None:
    store = FactorReturnStore()  # market_data/factors
    written = refresh(store)
    print({k: int(v) for k, v in written.items()})
    print(f"store now holds {len(store.list_factors())} factors at {store.root}")


if __name__ == "__main__":
    main()
