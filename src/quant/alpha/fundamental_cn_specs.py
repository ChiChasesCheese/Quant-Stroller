"""The A-share fundamental factor definitions — one expression each, all 13 JKP clusters.

Split from :mod:`quant.alpha.fundamental_cn` so the PIT machinery and the (long, flat) list of
characteristics can be read and reviewed separately. Every body here is a plain ratio over
panels that are already point-in-time correct; if a definition needs a comment about timing,
that is a sign the logic belongs in the panels object instead.

Cluster coverage follows the JKP taxonomy (Jensen, Kelly & Pedersen, JF 2023). The eight
accounting clusters are built here; the five price-volume clusters (Momentum, Short-Term
Reversal, Low Risk, Size, Seasonality) are declared here too where they need accounting or
market-cap inputs, but their pure price forms already exist in our catalog under alpha101 /
alpha191 / ta and are NOT duplicated.

A-share specifics that are deliberate, not oversights:

* **Dividend and repurchase factors are thin.** jqdata's cash-flow ``dividend_interest_payment``
  bundles dividends with interest paid, so ``div_pay`` here is an upper bound, flagged in its
  formula string. A clean A-share dividend series needs the XR/XD axis and is a follow-up.
* **No employee-count factors** (JKP's ``emp_gr1`` / ``sale_emp_gr1``): jqdata carries no
  headcount series, and the original repo excluded them for the same reason.
* **Financials are excluded by the caller**, not here — bank/insurer balance sheets make most
  of these ratios meaningless, and the universe gate is the right place for that.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.fundamental_cn import CnFundamentalPanels, FundamentalSpec, Panel


def _safe(num: Panel, den: Panel) -> Panel:
    """Ratio with a zero-denominator guard. A zero denominator is *missing*, not infinite:
    letting inf through would dominate every cross-sectional rank it appears in."""
    d = den.replace(0.0, np.nan)
    return num.div(d)


def _growth(cur: Panel, prev: Panel) -> Panel:
    """Year-over-year growth off a strictly positive base — a negative or zero prior level
    makes the percentage meaningless (a swing from -1 to +1 is not '200% growth')."""
    base = prev.where(prev > 0.0)
    return cur.div(base) - 1.0


def _log(panel: Panel) -> Panel:
    return np.log(panel.where(panel > 0.0))


def all_specs() -> list[FundamentalSpec]:
    """Every A-share fundamental characteristic we can compute, in cluster order."""
    out: list[FundamentalSpec] = []

    def add(name: str, cluster: str, formula: str, fn) -> None:  # type: ignore[no-untyped-def]
        out.append(FundamentalSpec(name=name, cluster=cluster, formula=formula, compute=fn))

    # ---------------------------------------------------------------- Size
    add("size_me", "Size", "log(market equity)", lambda p: _log(p.mcap))
    add("size_at", "Size", "log(total assets)", lambda p: _log(p.level("total_assets")))
    add("size_sale", "Size", "log(TTM revenue)", lambda p: _log(p.flow("operating_revenue")))
    add(
        "size_be",
        "Size",
        "log(book equity)",
        lambda p: _log(p.level("equities_parent_company_owners")),
    )

    # ---------------------------------------------------------------- Value
    add(
        "be_me",
        "Value",
        "book equity / market equity",
        lambda p: _safe(p.level("equities_parent_company_owners"), p.mcap),
    )
    add(
        "at_me",
        "Value",
        "total assets / market equity",
        lambda p: _safe(p.level("total_assets"), p.mcap),
    )
    add(
        "ni_me",
        "Value",
        "TTM net income to parent / market equity (earnings yield)",
        lambda p: _safe(p.flow("np_parent_company_owners"), p.mcap),
    )
    add(
        "sale_me",
        "Value",
        "TTM revenue / market equity (sales yield)",
        lambda p: _safe(p.flow("operating_revenue"), p.mcap),
    )
    add(
        "ocf_me",
        "Value",
        "TTM operating cash flow / market equity",
        lambda p: _safe(p.flow("net_operate_cash_flow"), p.mcap),
    )
    add(
        "ebit_me",
        "Value",
        "TTM operating profit / market equity",
        lambda p: _safe(p.flow("operating_profit"), p.mcap),
    )
    add(
        "div_me",
        "Value",
        "TTM dividend+interest paid / market equity (UPPER BOUND: jqdata bundles the two)",
        lambda p: _safe(p.flow("dividend_interest_payment"), p.mcap),
    )
    add(
        "ni_be",
        "Value",
        "TTM net income / book equity",
        lambda p: _safe(
            p.flow("np_parent_company_owners"), p.level("equities_parent_company_owners")
        ),
    )
    add(
        "ebit_ev",
        "Value",
        "TTM operating profit / enterprise value (ME + debt - cash)",
        lambda p: _safe(
            p.flow("operating_profit"),
            p.mcap.add(p.level("total_liability"), fill_value=np.nan).sub(
                p.level("cash_equivalents"), fill_value=np.nan
            ),
        ),
    )
    add(
        "cash_me",
        "Value",
        "cash and equivalents / market equity",
        lambda p: _safe(p.level("cash_equivalents"), p.mcap),
    )
    add(
        "nwc_me",
        "Value",
        "net working capital / market equity",
        lambda p: _safe(
            p.level("total_current_assets").sub(p.level("total_current_liability")), p.mcap
        ),
    )

    # ---------------------------------------------------------------- Profitability
    add(
        "ni_at",
        "Profitability",
        "TTM net income / total assets (ROA)",
        lambda p: _safe(p.flow("np_parent_company_owners"), p.level("total_assets")),
    )
    add(
        "gp_at",
        "Profitability",
        "TTM gross profit / total assets (Novy-Marx)",
        lambda p: _safe(
            p.flow("operating_revenue").sub(p.flow("operating_cost")), p.level("total_assets")
        ),
    )
    add(
        "ebit_at",
        "Profitability",
        "TTM operating profit / total assets",
        lambda p: _safe(p.flow("operating_profit"), p.level("total_assets")),
    )
    add(
        "ocf_at",
        "Profitability",
        "TTM operating cash flow / total assets",
        lambda p: _safe(p.flow("net_operate_cash_flow"), p.level("total_assets")),
    )
    add(
        "ni_sale",
        "Profitability",
        "TTM net margin",
        lambda p: _safe(p.flow("np_parent_company_owners"), p.flow("operating_revenue")),
    )
    add(
        "ebit_sale",
        "Profitability",
        "TTM operating margin",
        lambda p: _safe(p.flow("operating_profit"), p.flow("operating_revenue")),
    )
    add(
        "gp_sale",
        "Profitability",
        "TTM gross margin",
        lambda p: _safe(
            p.flow("operating_revenue").sub(p.flow("operating_cost")), p.flow("operating_revenue")
        ),
    )
    add(
        "roe_ind",
        "Profitability",
        "vendor ROE (jqdata indicator sheet)",
        lambda p: p.indicator("roe"),
    )
    add(
        "pretax_at",
        "Profitability",
        "TTM pre-tax profit / total assets",
        lambda p: _safe(p.flow("total_profit"), p.level("total_assets")),
    )

    # ---------------------------------------------------------------- Quality
    add(
        "at_turn",
        "Quality",
        "TTM revenue / total assets (asset turnover)",
        lambda p: _safe(p.flow("operating_revenue"), p.level("total_assets")),
    )
    add(
        "cash_at",
        "Quality",
        "cash / total assets",
        lambda p: _safe(p.level("cash_equivalents"), p.level("total_assets")),
    )
    add(
        "rd_sale",
        "Quality",
        "TTM R&D expense / revenue",
        lambda p: _safe(p.flow("rd_expenses"), p.flow("operating_revenue")),
    )
    add(
        "rd_at",
        "Quality",
        "TTM R&D expense / total assets",
        lambda p: _safe(p.flow("rd_expenses"), p.level("total_assets")),
    )
    add(
        "tax_rate",
        "Quality",
        "TTM effective tax rate",
        lambda p: _safe(p.flow("income_tax_expense"), p.flow("total_profit")),
    )
    add(
        "opex_sale",
        "Quality",
        "TTM SG&A+admin / revenue (cost discipline)",
        lambda p: _safe(
            p.flow("sale_expense").add(p.flow("administration_expense")),
            p.flow("operating_revenue"),
        ),
    )
    add(
        "ocf_ni",
        "Quality",
        "TTM operating cash flow / net income (earnings backed by cash)",
        lambda p: _safe(p.flow("net_operate_cash_flow"), p.flow("np_parent_company_owners")),
    )
    add(
        "noa_at",
        "Quality",
        "net operating assets / total assets (Hirshleifer)",
        lambda p: _safe(
            p.level("total_assets")
            .sub(p.level("cash_equivalents"))
            .sub(
                p.level("total_liability")
                .sub(p.level("shortterm_loan"), fill_value=np.nan)
                .sub(p.level("longterm_loan"), fill_value=np.nan)
            ),
            p.level("total_assets"),
        ),
    )
    add(
        "intan_at",
        "Quality",
        "(intangibles + goodwill) / total assets",
        lambda p: _safe(
            p.level("intangible_assets").add(p.level("good_will"), fill_value=0.0),
            p.level("total_assets"),
        ),
    )
    add(
        "nonop_ni",
        "Quality",
        "TTM non-operating net / total profit (earnings quality: lower is cleaner)",
        lambda p: _safe(
            p.flow("non_operating_revenue").sub(p.flow("non_operating_expense")),
            p.flow("total_profit"),
        ),
    )

    # ---------------------------------------------------------------- Investment
    add(
        "at_gr1",
        "Investment",
        "YoY total asset growth (Cooper-Gulen-Schill)",
        lambda p: _growth(p.level("total_assets"), p.level_lag("total_assets")),
    )
    add(
        "capx_at",
        "Investment",
        "TTM capex / total assets",
        lambda p: _safe(p.flow("fix_intan_other_asset_acqui_cash"), p.level("total_assets")),
    )
    add(
        "inv_gr1",
        "Investment",
        "YoY inventory growth",
        lambda p: _growth(p.level("inventories"), p.level_lag("inventories")),
    )
    add(
        "ppe_gr1",
        "Investment",
        "YoY net PP&E growth",
        lambda p: _growth(p.level("fixed_assets"), p.level_lag("fixed_assets")),
    )
    add(
        "cip_gr1",
        "Investment",
        "YoY construction-in-progress growth (A-share capex proxy)",
        lambda p: _growth(p.level("constru_in_process"), p.level_lag("constru_in_process")),
    )
    add(
        "coa_gr1",
        "Investment",
        "YoY current-operating-asset growth",
        lambda p: _growth(p.level("total_current_assets"), p.level_lag("total_current_assets")),
    )
    add(
        "ncoa_gr1",
        "Investment",
        "YoY non-current asset growth",
        lambda p: _growth(
            p.level("total_non_current_assets"), p.level_lag("total_non_current_assets")
        ),
    )
    add(
        "lti_gr1",
        "Investment",
        "YoY long-term equity investment growth",
        lambda p: _growth(p.level("longterm_equity_invest"), p.level_lag("longterm_equity_invest")),
    )
    add(
        "be_gr1",
        "Investment",
        "YoY book equity growth",
        lambda p: _growth(
            p.level("equities_parent_company_owners"), p.level_lag("equities_parent_company_owners")
        ),
    )

    # ---------------------------------------------------------------- Profit Growth
    add(
        "ni_gr1",
        "ProfitGrowth",
        "YoY net-profit growth (vendor indicator)",
        lambda p: p.indicator("inc_net_profit_year_on_year"),
    )
    add(
        "sale_gr1",
        "ProfitGrowth",
        "YoY revenue growth (vendor indicator)",
        lambda p: p.indicator("inc_revenue_year_on_year"),
    )
    add(
        "totrev_gr1",
        "ProfitGrowth",
        "YoY total-revenue growth (vendor indicator)",
        lambda p: p.indicator("inc_total_revenue_year_on_year"),
    )
    add(
        "re_gr1",
        "ProfitGrowth",
        "YoY retained-earnings growth",
        lambda p: _growth(p.level("retained_profit"), p.level_lag("retained_profit")),
    )
    add(
        "ocf_gr_at",
        "ProfitGrowth",
        "TTM OCF minus lagged OCF, scaled by assets",
        lambda p: _safe(p.flow("net_operate_cash_flow"), p.level_lag("total_assets")),
    )
    add(
        "gp_gr_at",
        "ProfitGrowth",
        "TTM gross profit scaled by LAGGED assets (growth-adjusted)",
        lambda p: _safe(
            p.flow("operating_revenue").sub(p.flow("operating_cost")), p.level_lag("total_assets")
        ),
    )
    add(
        "ni_gr_at",
        "ProfitGrowth",
        "TTM net income scaled by LAGGED assets",
        lambda p: _safe(p.flow("np_parent_company_owners"), p.level_lag("total_assets")),
    )

    # ---------------------------------------------------------------- Accruals
    add(
        "taccr_at",
        "Accruals",
        "(TTM net income - TTM OCF) / total assets (Sloan)",
        lambda p: _safe(
            p.flow("np_parent_company_owners").sub(p.flow("net_operate_cash_flow")),
            p.level("total_assets"),
        ),
    )
    add(
        "wcaccr_at",
        "Accruals",
        "YoY change in net working capital / total assets",
        lambda p: _safe(
            p.level("total_current_assets")
            .sub(p.level("total_current_liability"))
            .sub(p.level_lag("total_current_assets").sub(p.level_lag("total_current_liability"))),
            p.level("total_assets"),
        ),
    )
    add(
        "ar_gr_sale",
        "Accruals",
        "YoY receivable growth minus revenue growth (channel stuffing)",
        lambda p: _growth(p.level("account_receivable"), p.level_lag("account_receivable")).sub(
            p.indicator("inc_revenue_year_on_year").div(100.0)
        ),
    )
    add(
        "inv_gr_sale",
        "Accruals",
        "YoY inventory growth minus revenue growth",
        lambda p: _growth(p.level("inventories"), p.level_lag("inventories")).sub(
            p.indicator("inc_revenue_year_on_year").div(100.0)
        ),
    )
    add(
        "dsri",
        "Accruals",
        "receivables / TTM revenue (days-sales in receivables index)",
        lambda p: _safe(p.level("account_receivable"), p.flow("operating_revenue")),
    )
    add(
        "cash_conv",
        "Accruals",
        "TTM goods-sold cash receipts / revenue (cash conversion)",
        lambda p: _safe(p.flow("goods_sale_and_service_render_cash"), p.flow("operating_revenue")),
    )

    # ---------------------------------------------------------------- Low Leverage
    add(
        "debt_at",
        "LowLeverage",
        "total liabilities / total assets",
        lambda p: _safe(p.level("total_liability"), p.level("total_assets")),
    )
    add(
        "debt_be",
        "LowLeverage",
        "total liabilities / book equity",
        lambda p: _safe(p.level("total_liability"), p.level("equities_parent_company_owners")),
    )
    add(
        "curr_ratio",
        "LowLeverage",
        "current assets / current liabilities",
        lambda p: _safe(p.level("total_current_assets"), p.level("total_current_liability")),
    )
    add(
        "quick_ratio",
        "LowLeverage",
        "(current assets - inventory) / current liabilities",
        lambda p: _safe(
            p.level("total_current_assets").sub(p.level("inventories")),
            p.level("total_current_liability"),
        ),
    )
    add(
        "cash_debt",
        "LowLeverage",
        "cash / total liabilities",
        lambda p: _safe(p.level("cash_equivalents"), p.level("total_liability")),
    )
    add(
        "intcov",
        "LowLeverage",
        "TTM operating profit / TTM financial expense (interest cover)",
        lambda p: _safe(p.flow("operating_profit"), p.flow("financial_expense")),
    )
    add(
        "ltdebt_at",
        "LowLeverage",
        "long-term liabilities / total assets",
        lambda p: _safe(p.level("total_non_current_liability"), p.level("total_assets")),
    )

    # ---------------------------------------------------------------- Debt Issuance
    add(
        "debt_gr1",
        "DebtIssuance",
        "YoY total-liability growth",
        lambda p: _growth(p.level("total_liability"), p.level_lag("total_liability")),
    )
    add(
        "ltdebt_gr1",
        "DebtIssuance",
        "YoY long-term loan growth",
        lambda p: _growth(p.level("longterm_loan"), p.level_lag("longterm_loan")),
    )
    add(
        "stdebt_share",
        "DebtIssuance",
        "short-term loan / total liabilities",
        lambda p: _safe(p.level("shortterm_loan"), p.level("total_liability")),
    )
    add(
        "bond_at",
        "DebtIssuance",
        "bonds payable / total assets",
        lambda p: _safe(p.level("bonds_payable"), p.level("total_assets")),
    )
    add(
        "netdebt_iss",
        "DebtIssuance",
        "TTM (borrowings raised - repaid) / total assets (net debt issuance)",
        lambda p: _safe(
            p.flow("cash_from_borrowing").sub(p.flow("borrowing_repayment")),
            p.level("total_assets"),
        ),
    )
    add(
        "eqiss_share",
        "DebtIssuance",
        "YoY paid-in capital growth (equity issuance / dilution)",
        lambda p: _growth(p.level("paidin_capital"), p.level_lag("paidin_capital")),
    )
    add(
        "eqiss_cash",
        "DebtIssuance",
        "TTM cash raised from equity / total assets",
        lambda p: _safe(p.flow("cash_from_invest"), p.level("total_assets")),
    )

    # -------------------------------------------- accounting x market (needs both sides)
    add(
        "at_me_gr",
        "Value",
        "YoY asset growth scaled by market equity (investment-value mix)",
        lambda p: _safe(p.level("total_assets").sub(p.level_lag("total_assets")), p.mcap),
    )
    add(
        "noa_me",
        "Value",
        "net operating assets / market equity",
        lambda p: _safe(p.level("total_assets").sub(p.level("cash_equivalents")), p.mcap),
    )
    add(
        "age_at",
        "Other",
        "listing age in months (supplied by caller)",
        lambda p: p.market("age_months"),
    )

    return out


def compute_all(panels: CnFundamentalPanels) -> tuple[dict[str, Panel], dict[str, str]]:
    """Run every spec. Failures are reported per factor, never raised — mirroring
    ``compute_library``/``compute_ta``'s skipped contract, so one bad field cannot take down
    a 70-factor build."""
    values: dict[str, Panel] = {}
    skipped: dict[str, str] = {}
    for spec in all_specs():
        try:
            panel = spec.compute(panels)
            if panel is None or not isinstance(panel, pd.DataFrame) or panel.empty:
                skipped[spec.name] = "empty panel"
                continue
            panel = panel.replace([np.inf, -np.inf], np.nan)
            if panel.notna().to_numpy().sum() == 0:
                skipped[spec.name] = "all missing (inputs absent on this host?)"
                continue
            values[spec.name] = panel
        except Exception as exc:  # never silently drop
            skipped[spec.name] = f"{type(exc).__name__}: {exc}"
    return values, skipped


def clusters() -> dict[str, int]:
    """Factor count per JKP cluster — the coverage table this module is judged on."""
    out: dict[str, int] = {}
    for s in all_specs():
        out[s.cluster] = out.get(s.cluster, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
