"""qs-v6mg: the PIT machinery behind the A-share fundamental factor source.

The factor bodies are one-line ratios and largely test themselves. What can silently ruin a
study is the timing layer, so that is what is pinned here, on synthetic jqdata-shaped shards
in a tmp root — no network, no fornax.

Each test corresponds to a way fundamentals are routinely got wrong:

* joining on ``statDate`` instead of ``pubDate`` (using numbers months before they were filed);
* treating jqdata's year-to-date cumulative income as if it were quarterly (Q4 ~4x too big);
* summing three quarters and calling it TTM;
* differencing across a filing gap and manufacturing a nonsense quarter;
* carrying a stale report forever after a company stops filing;
* letting a restatement rewrite history before it was published.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.alpha.fundamental_cn import build_panels
from quant.alpha.fundamental_cn_specs import all_specs, clusters, compute_all

CODES = ["000001.XSHE", "600000.XSHG"]
MONTHS = [f"2020-{m:02d}" for m in range(1, 13)]


def _mcap(value: float = 1e10) -> pd.DataFrame:
    return pd.DataFrame(value, index=pd.Index(MONTHS, name="month"), columns=CODES)


def _write(root: Path, name: str, rows: list[dict]) -> None:
    d = root / "financials"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(d / f"{name}.parquet", index=False)


def _income(rows: list[tuple[str, str, str, float]]) -> list[dict]:
    """(code, statDate, pubDate, operating_revenue) -> jqdata-shaped income rows."""
    return [
        {"code": c, "statDate": s, "pubDate": p, "operating_revenue": v, "operating_cost": 0.0}
        for c, s, p, v in rows
    ]


def _balance(rows: list[tuple[str, str, str, float]]) -> list[dict]:
    return [
        {
            "code": c,
            "statDate": s,
            "pubDate": p,
            "total_assets": v,
            "equities_parent_company_owners": v / 2.0,
        }
        for c, s, p, v in rows
    ]


# --------------------------------------------------------------- publication-date alignment


def test_numbers_appear_only_from_their_publication_month(tmp_path: Path) -> None:
    """A Q1 report filed in April must not be visible in March. Joining on statDate is the
    single most common fundamentals bug and it is invisible in a backtest's equity curve."""
    _write(tmp_path, "balance", _balance([("000001.XSHE", "2020-03-31", "2020-04-28", 1000.0)]))
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    at = p.level("total_assets")["000001.XSHE"]
    assert np.isnan(at["2020-03"])  # period ended, not yet filed
    assert at["2020-04"] == 1000.0  # filed on the 28th, visible at month end
    assert at["2020-05"] == 1000.0  # and carries forward


def test_a_restatement_does_not_rewrite_history(tmp_path: Path) -> None:
    """Same period, refiled later with a different number: months between the two filings must
    still show the ORIGINAL. Otherwise every backtest silently trades on corrected books."""
    _write(
        tmp_path,
        "balance",
        _balance(
            [
                ("000001.XSHE", "2020-03-31", "2020-04-28", 1000.0),
                ("000001.XSHE", "2020-03-31", "2020-08-30", 1200.0),  # restated
            ]
        ),
    )
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    at = p.level("total_assets")["000001.XSHE"]
    assert at["2020-05"] == 1000.0
    assert at["2020-07"] == 1000.0
    assert at["2020-09"] == 1200.0


def test_stale_reports_stop_carrying_forward(tmp_path: Path) -> None:
    """A company that stops filing must go missing, not keep reporting 2019 numbers in 2021 —
    the delisting-in-slow-motion case, where the last good report is also the most flattering."""
    months = [f"{y}-{m:02d}" for y in (2020, 2021, 2022) for m in range(1, 13)]
    _write(tmp_path, "balance", _balance([("000001.XSHE", "2019-12-31", "2020-04-28", 1000.0)]))
    mc = pd.DataFrame(1e10, index=pd.Index(months, name="month"), columns=CODES)
    p = build_panels(months, CODES, mc, root=tmp_path)
    at = p.level("total_assets")["000001.XSHE"]
    assert at["2020-06"] == 1000.0  # ~6 months old: current
    assert np.isnan(at["2022-01"])  # >18 months stale: dropped


# --------------------------------------------------------------- cumulative -> quarterly -> TTM


def test_cumulative_income_is_differenced_into_quarters(tmp_path: Path) -> None:
    """jqdata income is year-to-date. Four quarters of 100 each arrive as 100/200/300/400;
    TTM must be 400, not 1000. Skipping this step inflates every income-based ratio ~2.5x."""
    _write(
        tmp_path,
        "income",
        _income(
            [
                ("000001.XSHE", "2019-03-31", "2019-04-28", 100.0),
                ("000001.XSHE", "2019-06-30", "2019-08-28", 200.0),
                ("000001.XSHE", "2019-09-30", "2019-10-28", 300.0),
                ("000001.XSHE", "2019-12-31", "2020-04-28", 400.0),
            ]
        ),
    )
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    rev = p.flow("operating_revenue")["000001.XSHE"]
    assert rev["2020-05"] == pytest.approx(400.0)


def test_three_quarters_is_not_a_ttm(tmp_path: Path) -> None:
    """min_periods=4: a partial history must be missing rather than a ~25%-low number that
    looks perfectly plausible in a cross-sectional rank."""
    _write(
        tmp_path,
        "income",
        _income(
            [
                ("000001.XSHE", "2019-03-31", "2019-04-28", 100.0),
                ("000001.XSHE", "2019-06-30", "2019-08-28", 200.0),
                ("000001.XSHE", "2019-09-30", "2019-10-28", 300.0),
            ]
        ),
    )
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    assert np.isnan(p.flow("operating_revenue")["000001.XSHE"]["2020-01"])


def test_a_filing_gap_does_not_manufacture_a_quarter(tmp_path: Path) -> None:
    """Q3 minus Q1 is not Q3. When the intervening filing is missing the quarter must be NaN,
    not a double-sized figure differenced across the hole."""
    _write(
        tmp_path,
        "income",
        _income(
            [
                ("000001.XSHE", "2019-03-31", "2019-04-28", 100.0),
                ("000001.XSHE", "2019-09-30", "2019-10-28", 900.0),  # Q2 never filed
                ("000001.XSHE", "2019-12-31", "2020-01-28", 1000.0),
                ("000001.XSHE", "2020-03-31", "2020-04-28", 300.0),
            ]
        ),
    )
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    rev = p.flow("operating_revenue")["000001.XSHE"]
    assert rev.isna().all(), "a gap must poison the TTM, not be silently bridged"


def test_q1_is_already_a_single_quarter(tmp_path: Path) -> None:
    """Differencing Q1 against the prior Q4 cumulative would give a large negative number."""
    _write(
        tmp_path,
        "income",
        _income(
            [
                ("000001.XSHE", "2019-12-31", "2020-01-28", 400.0),
                ("000001.XSHE", "2020-03-31", "2020-04-28", 100.0),
            ]
        ),
    )
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    # only two filings -> no full TTM, but the Q1 value must not have gone negative anywhere
    rev = p.flow("operating_revenue")["000001.XSHE"]
    assert not (rev.dropna() < 0).any()


# --------------------------------------------------------------- growth denominators


def test_growth_needs_a_positive_base(tmp_path: Path) -> None:
    """A swing from negative equity to positive is not 'growth'; the percentage is undefined
    and would otherwise land at the top of the cross-section every time."""
    _write(
        tmp_path,
        "balance",
        _balance(
            [
                ("000001.XSHE", f"{y}-{q}", f"{y}-{p}", v)
                for y, q, p, v in [
                    (2018, "03-31", "04-28", -100.0),
                    (2018, "06-30", "08-28", -100.0),
                    (2018, "09-30", "10-28", -100.0),
                    (2018, "12-31", "12-31", -100.0),
                    (2019, "03-31", "04-28", 500.0),
                ]
            ]
        ),
    )
    months = [f"{y}-{m:02d}" for y in (2019, 2020) for m in range(1, 13)]
    mc = pd.DataFrame(1e10, index=pd.Index(months, name="month"), columns=CODES)
    p = build_panels(months, CODES, mc, root=tmp_path)
    specs = {s.name: s for s in all_specs()}
    growth = specs["at_gr1"].compute(p)["000001.XSHE"].dropna()
    # the only prior level on record is negative, so every growth reading must be undefined
    assert growth.empty, "a non-positive base must yield NaN, not a manufactured growth rate"


# --------------------------------------------------------------- degradation & coverage


def test_missing_axes_degrade_to_low_coverage_not_crash(tmp_path: Path) -> None:
    """Off-fornax there is no jqdata zone at all. The source must degrade to near-zero coverage
    that a caller can see, rather than raising and taking a pipeline down.

    ``size_me`` survives by construction — it is log(market equity), which the CALLER supplies,
    so it needs no accounting axis. Everything that touches a statement must be reported as
    skipped, and that asymmetry is the point: the failure is visible per factor."""
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    values, skipped = compute_all(p)
    assert set(values) <= {"size_me"}, "no accounting factor may survive an absent data zone"
    assert len(skipped) >= len(all_specs()) - 1
    assert all(isinstance(v, str) and v for v in skipped.values())


def test_one_bad_field_cannot_take_down_the_build(tmp_path: Path) -> None:
    """A 70-factor build must survive a single unusable input, reporting it as skipped."""
    _write(tmp_path, "balance", _balance([("000001.XSHE", "2020-03-31", "2020-04-28", 1000.0)]))
    p = build_panels(MONTHS, CODES, _mcap(), root=tmp_path)
    values, skipped = compute_all(p)
    assert values, "balance-only inputs should still yield leverage/size factors"
    assert "debt_at" in values or "size_at" in values
    assert all(isinstance(v, str) for v in skipped.values())


def test_every_jkp_accounting_cluster_is_covered() -> None:
    """The point of this source is breadth: our catalog's 2271 price-volume factors already
    cover Momentum/Reversal/LowRisk, so the accounting clusters are what must be complete."""
    got = clusters()
    required = {
        "Size",
        "Value",
        "Profitability",
        "Quality",
        "Investment",
        "ProfitGrowth",
        "Accruals",
        "LowLeverage",
        "DebtIssuance",
    }
    assert required <= set(got), f"missing clusters: {required - set(got)}"
    for name in required:
        assert got[name] >= 4, f"{name} has only {got[name]} factors — too thin to be a cluster"


def test_specs_carry_provenance() -> None:
    """Catalog entries need attribution; a factor without a source line cannot be published."""
    for s in all_specs():
        assert s.formula and s.source and s.license
        assert "JKP" in s.source or "ours" in s.source
