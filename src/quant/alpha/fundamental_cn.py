"""A-share fundamental factor library — the first NON price-volume source in our catalog.

Our catalog carries 2271 factors across nine origins (alpha101/191, qlib158/360, tsfresh, ta,
generator, scouted, vault) and every one of them is a price-volume construction. This module
adds the missing half of the cross-section: accounting characteristics.

**Why it is worth the trouble** (measured 2026-08-17 on 180 months of jqdata, 66 prototypes):
fundamental x price-volume cross-correlation runs at a median |rho| of 0.043, versus 0.104
*within* the fundamental block. The block is genuinely orthogonal to what we already own —
new information, not a re-spelling of momentum.

**Design**: :class:`FundamentalPanels` swallows the whole point-in-time problem exactly
once — asof-joining statements by ``pubDate``, converting year-to-date cumulative flows to
single quarters, rolling TTM, dropping stale reports — so a factor definition collapses to
one expression over aligned panels. That is deliberate: PIT correctness is the part that
silently ruins a study, so it lives in one tested place rather than in 100 factor bodies.

**Provenance**: the factor set follows the JKP taxonomy (Jensen, Kelly & Pedersen, "Is There
a Replication Crisis in Finance?", Journal of Finance 2023, doi:10.1111/jofi.13249), whose
153 characteristics and cluster labels are published openly at github.com/bkelly-lab/jkp-data
and .../ReplicationCrisis/GlobalFactors. Formulas are facts from the literature; the A-share
implementation here is ours, written against jqdata fields. No third-party file is vendored.

**Not included on purpose**: any performance-based selection of which factors to keep.
Keeping the survivors of a per-factor backtest is a SELECTION and must be charged as one —
see ``quant.experiment.battery.charge_synthesis`` and qs-ijga. This module hands over every
factor it can compute; what a campaign then does with them is that campaign's charge to pay.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeAlias

import numpy as np
import pandas as pd

from quant.data.cn_ashare import cn_axis

Panel: TypeAlias = pd.DataFrame

JKP_SOURCE = (
    "JKP taxonomy — Jensen, Kelly & Pedersen, Journal of Finance 2023 "
    "(doi:10.1111/jofi.13249); definitions public at github.com/bkelly-lab/jkp-data. "
    "A-share implementation ours (jqdata fields)."
)
JKP_LICENSE = "own implementation; formulas are published literature"

# jqdata statement fields we consume. Explicit so a schema drift surfaces as a missing column
# at load time rather than as a silently all-NaN factor.
_INCOME_FLOWS = (
    "operating_revenue",
    "total_operating_revenue",
    "operating_cost",
    "operating_profit",
    "net_profit",
    "np_parent_company_owners",
    "total_profit",
    "income_tax_expense",
    "sale_expense",
    "administration_expense",
    "financial_expense",
    "rd_expenses",
    "asset_impairment_loss",
    "non_operating_revenue",
    "non_operating_expense",
    "investment_income",
)
_CASHFLOW_FLOWS = (
    "net_operate_cash_flow",
    "net_invest_cash_flow",
    "net_finance_cash_flow",
    "fix_intan_other_asset_acqui_cash",
    "goods_sale_and_service_render_cash",
    "dividend_interest_payment",
    "cash_from_borrowing",
    "borrowing_repayment",
    "cash_from_invest",
    "cash_from_bonds_issue",
    "invest_cash_paid",
)
_BALANCE_LEVELS = (
    "total_assets",
    "total_liability",
    "total_current_assets",
    "total_current_liability",
    "cash_equivalents",
    "inventories",
    "account_receivable",
    "bill_receivable",
    "accounts_payable",
    "notes_payable",
    "fixed_assets",
    "intangible_assets",
    "good_will",
    "total_owner_equities",
    "equities_parent_company_owners",
    "shortterm_loan",
    "longterm_loan",
    "bonds_payable",
    "paidin_capital",
    "retained_profit",
    "capital_reserve_fund",
    "constru_in_process",
    "total_non_current_liability",
    "total_non_current_assets",
    "deferred_tax_assets",
    "longterm_equity_invest",
    "advance_peceipts",
    "trading_assets",
)
_INDICATORS = (
    "roe",
    "roa",
    "gross_profit_margin",
    "net_profit_margin",
    "adjusted_profit",
    "inc_revenue_year_on_year",
    "inc_net_profit_year_on_year",
    "inc_total_revenue_year_on_year",
    "ocf_to_revenue",
    "operating_profit_to_profit",
)
_STALE_DAYS = 550  # ~18 months: an accounting number older than this is not "current"


@dataclass(frozen=True)
class FundamentalSpec:
    """One accounting characteristic: cluster label, human formula, and the expression.

    ``compute`` receives the aligned :class:`FundamentalPanels` and returns a
    (month x code) panel. Every PIT concern is already handled by the panels object, so a
    body that looks like a naive ratio genuinely is one."""

    name: str
    cluster: str
    formula: str
    compute: Callable[[FundamentalPanels], Panel]
    source: str = JKP_SOURCE
    license: str = JKP_LICENSE


def _to_quarterly(frame: pd.DataFrame, cols: Sequence[str]) -> pd.DataFrame:
    """jqdata income/cashflow are YEAR-TO-DATE cumulative; difference into single quarters.

    Q1 is already a single quarter. Q2..Q4 are cumulative minus the previous quarter's
    cumulative, and ONLY when the previous row is the immediately preceding quarter of the
    same year — a gap (a skipped filing) must produce NaN rather than a difference taken
    across a year boundary, which would manufacture a wildly wrong quarter."""
    out = frame.sort_values(["code", "statDate"]).copy()
    cols = list(cols)
    stat = pd.to_datetime(out["statDate"])
    q = stat.dt.quarter
    prev = out.groupby("code")[cols].shift(1)
    prev_stat = pd.to_datetime(out.groupby("code")["statDate"].shift(1))
    contiguous = prev_stat.dt.quarter.eq(q - 1) & prev_stat.dt.year.eq(stat.dt.year)
    single = out[cols].where(q == 1, out[cols] - prev.where(contiguous, np.nan))
    single = single.mask((q != 1) & ~contiguous)
    out[cols] = single
    return out


def _ttm(frame: pd.DataFrame, cols: Sequence[str]) -> pd.DataFrame:
    """Trailing four single quarters. min_periods=4 on purpose: three quarters summed is not
    a TTM figure, and letting it through would put a ~25% low number into every ratio."""
    out = frame.sort_values(["code", "statDate"]).copy()
    for c in cols:
        out[c] = out.groupby("code")[c].transform(lambda s: s.rolling(4, min_periods=4).sum())
    return out


@dataclass
class FundamentalPanels:
    """PIT-aligned accounting + market panels — the one place the timing problem is solved.

    Pipeline, in order, because each step depends on the previous being right:

    1. read the three statements plus the indicator sheet;
    2. cumulative -> single quarter (:func:`_to_quarterly`), then TTM over four quarters;
    3. asof-join every statement row onto month ends by ``pubDate`` (jqdata's publication
       stamp, the equivalent of tushare ``f_ann_date``) — never ``statDate``, which is the
       period the numbers describe, not a date anyone could have acted on;
    4. blank out rows whose report period is more than ~18 months stale;
    5. pivot to (month x code) panels on the requested calendar and universe.

    A restated figure therefore only appears from its own publication month onward, which is
    the property that makes back-tested fundamentals honest."""

    months: pd.Index  # 'YYYY-MM' strings
    codes: list[str]
    mcap: Panel  # market equity, CNY
    _flow: dict[str, Panel] = field(default_factory=dict, repr=False)
    _level: dict[str, Panel] = field(default_factory=dict, repr=False)
    _lagged: dict[str, Panel] = field(default_factory=dict, repr=False)
    _ind: dict[str, Panel] = field(default_factory=dict, repr=False)
    extra: dict[str, Panel] = field(default_factory=dict, repr=False)

    def flow(self, name: str) -> Panel:
        """A TTM income/cashflow flow (trailing four single quarters)."""
        return self._flow.get(name, self.nan())

    def level(self, name: str) -> Panel:
        """A balance-sheet level as most recently published."""
        return self._level.get(name, self.nan())

    def level_lag(self, name: str) -> Panel:
        """The same level four quarters earlier — the denominator of every growth factor."""
        return self._lagged.get(name, self.nan())

    def indicator(self, name: str) -> Panel:
        return self._ind.get(name, self.nan())

    def market(self, name: str) -> Panel:
        """A market-side panel supplied by the caller (turnover, volatility, ...)."""
        return self.extra.get(name, self.nan())

    def nan(self) -> Panel:
        return pd.DataFrame(np.nan, index=self.months, columns=self.codes)


# The panels object is market-agnostic — the US block (quant.alpha.fundamental_us) builds
# the same shape from EDGAR. Alias kept so existing CN callers and tests are untouched.
CnFundamentalPanels = FundamentalPanels


def _pivot(long: pd.DataFrame, value: str, months: pd.Index, codes: list[str]) -> Panel:
    wide = long.pivot_table(index="month", columns="code", values=value, aggfunc="last")
    return wide.reindex(index=months, columns=codes)


def _align(
    raw: pd.DataFrame,
    cols: Sequence[str],
    grid: pd.DataFrame,
    codes: list[str],
    *,
    cumulative: bool,
) -> pd.DataFrame:
    """asof-join one statement onto the month grid by publication date, per code."""
    if raw.empty:
        return pd.DataFrame()
    keep = [c for c in cols if c in raw.columns]
    if not keep:
        return pd.DataFrame()
    f = raw[["code", "statDate", "pubDate", *keep]].copy()
    f["statDate"] = pd.to_datetime(f["statDate"])
    f["pubDate"] = pd.to_datetime(f["pubDate"])
    f = f[f["code"].isin(codes) & f["pubDate"].notna()]
    if f.empty:
        return pd.DataFrame()
    if cumulative:
        f = _ttm(_to_quarterly(f, keep), keep)
    # one row per (code, pubDate): a filing day carrying several periods keeps the latest
    f = f.sort_values(["code", "pubDate", "statDate"]).drop_duplicates(
        ["code", "pubDate"], keep="last"
    )
    left = grid.sort_values("asof")
    parts: list[pd.DataFrame] = []
    for code, sub in f.groupby("code", sort=False):
        joined = pd.merge_asof(
            left,
            sub.sort_values("pubDate"),
            left_on="asof",
            right_on="pubDate",
            direction="backward",
            allow_exact_matches=True,
        )
        joined["code"] = code
        parts.append(joined)
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    if out.empty:
        return out
    stale = (out["asof"] - out["statDate"]).dt.days > _STALE_DAYS
    out.loc[stale, keep] = np.nan
    return out


def build_panels(
    months: Sequence[str],
    codes: Sequence[str],
    market_cap: Panel,
    *,
    root: str | Path | None = None,
    extra: dict[str, Panel] | None = None,
) -> FundamentalPanels:
    """Assemble PIT-aligned accounting panels for the requested months and universe.

    ``market_cap`` is passed in rather than read here so the caller owns the market side
    (jqdata reports it in units of 100M CNY (yi yuan) — convert before calling). ``extra`` carries any caller-built
    market panels (turnover, realised vol, ...) that market-and-accounting factors need.
    A missing axis degrades to an all-NaN panel, which surfaces downstream as low factor
    coverage rather than as a crash — the same fail-visible-not-loud choice the data layer
    makes elsewhere."""
    months_idx = pd.Index([str(m) for m in months], name="month")
    codes = list(codes)
    panels = FundamentalPanels(
        months=months_idx, codes=codes, mcap=market_cap, extra=dict(extra or {})
    )

    inc = cn_axis("fin_income", root=root)
    bal = cn_axis("fin_balance", root=root)
    cfl = cn_axis("fin_cashflow", root=root)
    ind = cn_axis("fin_indicator", root=root)
    if inc.empty and bal.empty and cfl.empty and ind.empty:
        return panels

    month_end = pd.PeriodIndex(months_idx, freq="M").to_timestamp(how="end").normalize()
    grid = pd.DataFrame({"month": months_idx, "asof": month_end})

    inc_a = _align(inc, _INCOME_FLOWS, grid, codes, cumulative=True)
    cfl_a = _align(cfl, _CASHFLOW_FLOWS, grid, codes, cumulative=True)
    ind_a = _align(ind, _INDICATORS, grid, codes, cumulative=False)

    bal_l = bal
    lag_cols: tuple[str, ...] = ()
    if not bal.empty:
        bal_l = bal.sort_values(["code", "statDate"]).copy()
        present = [c for c in _BALANCE_LEVELS if c in bal_l.columns]
        for c in present:
            bal_l[c + "__lag4"] = bal_l.groupby("code")[c].shift(4)
        lag_cols = tuple(c + "__lag4" for c in present)
    bal_a = _align(bal_l, tuple(_BALANCE_LEVELS) + lag_cols, grid, codes, cumulative=False)

    for src, cols, sink in (
        (inc_a, _INCOME_FLOWS, panels._flow),
        (cfl_a, _CASHFLOW_FLOWS, panels._flow),
        (ind_a, _INDICATORS, panels._ind),
    ):
        if src.empty:
            continue
        for c in cols:
            if c in src.columns:
                sink[c] = _pivot(src, c, months_idx, codes)
    if not bal_a.empty:
        for c in _BALANCE_LEVELS:
            if c in bal_a.columns:
                panels._level[c] = _pivot(bal_a, c, months_idx, codes)
            if c + "__lag4" in bal_a.columns:
                panels._lagged[c] = _pivot(bal_a, c + "__lag4", months_idx, codes)
    return panels
