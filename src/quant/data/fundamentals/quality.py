"""Quality gates for fundamentals. PIT integrity is the headline check: given the
aligned panel, no cell may be non-NaN on a date earlier than any record's filed_date
for that ticker (i.e. a value leaked before it was public)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.fundamentals.base import RECORD_COLS
from quant.data.quality import Severity
from quant.experiment.gates import GateResult

_KEY = ["ticker", "concept", "period_start", "period_end", "filed_date"]


def audit_fundamentals(
    records: pd.DataFrame,
    *,
    panel: pd.DataFrame | None = None,
    dates: pd.DatetimeIndex | None = None,
) -> list[GateResult]:
    out: list[GateResult] = []

    if records.empty or list(records.columns)[: len(RECORD_COLS)] != RECORD_COLS:
        out.append(GateResult("schema", Severity.FAIL, "empty or wrong columns", {}))
        return out
    out.append(GateResult("schema", Severity.OK, "columns ok", {}))

    dups = int(records.duplicated(subset=_KEY).sum())
    out.append(
        GateResult(
            "duplicate_keys",
            Severity.FAIL if dups else Severity.OK,
            f"{dups} duplicate (ticker,concept,period_end,filed_date)",
            {"dups": dups},
        )
    )

    bad = int((~np.isfinite(records["value"].to_numpy())).sum())
    out.append(
        GateResult(
            "finite_values",
            Severity.FAIL if bad else Severity.OK,
            f"{bad} non-finite values",
            {"n_bad": bad},
        )
    )

    if panel is not None and dates is not None:
        violations = 0
        for ticker in panel.columns:
            first_filed = records.loc[records["ticker"] == ticker, "filed_date"].min()
            if pd.isna(first_filed):
                continue
            early = panel.loc[panel.index < first_filed, ticker]
            violations += int(early.notna().sum())
        out.append(
            GateResult(
                "pit_integrity",
                Severity.FAIL if violations else Severity.OK,
                f"{violations} cells visible before their filed_date",
                {"violations": violations},
            )
        )
    return out
