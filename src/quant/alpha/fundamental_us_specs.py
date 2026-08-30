"""US fundamental factor definitions — deliberately mirroring the A-share cluster layout.

The point of this block is a CN-vs-US comparison, so the clusters and, where the accounting
allows, the individual factors line up with :mod:`quant.alpha.fundamental_cn_specs`. Where a
US concept has no clean A-share counterpart (share-based compensation, buybacks) it is still
included — dropping it would make the US block artificially A-share-shaped — but the reader
should expect those to have no CN twin.

Divergences forced by the data, not by choice:

* non-current quantities are derived (total - current); the tags exist but only ~2.5k of 16k
  filers report them (see ``fundamental_us`` docstring);
* gross profit prefers the reported tag and falls back to revenue - cost, because the tag
  covers 6.8k filers against 8.4k for cost of revenue;
* there is no vendor "indicator sheet" as in jqdata, so growth factors are computed from
  levels and TTM flows here rather than read off a ready-made YoY column.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.fundamental_cn import FundamentalPanels, FundamentalSpec, Panel

US_SOURCE = (
    "SEC EDGAR Financial Statement Data Sets (public domain); us-gaap concept mapping and "
    "factor implementation ours. Cluster taxonomy follows JKP (Jensen, Kelly & Pedersen, "
    "Journal of Finance 2023, doi:10.1111/jofi.13249)."
)
US_LICENSE = "own implementation; source data public domain (SEC)"


def _safe(num: Panel, den: Panel) -> Panel:
    """Zero denominator is MISSING, not infinite — an inf would dominate any rank it enters."""
    return num.div(den.replace(0.0, np.nan))


def _growth(cur: Panel, prev: Panel) -> Panel:
    """Growth off a strictly positive base; a negative prior level makes the ratio meaningless."""
    return cur.div(prev.where(prev > 0.0)) - 1.0


def _log(panel: Panel) -> Panel:
    return np.log(panel.where(panel > 0.0))


def _gp(p: FundamentalPanels) -> Panel:
    """Gross profit: reported where available, else revenue - cost (see module docstring)."""
    derived = p.flow("GrossProfitDerived")
    return derived if derived.notna().to_numpy().any() else p.flow("GrossProfit")


def all_specs() -> list[FundamentalSpec]:
    out: list[FundamentalSpec] = []

    def add(name: str, cluster: str, formula: str, fn) -> None:  # type: ignore[no-untyped-def]
        out.append(
            FundamentalSpec(
                name=name,
                cluster=cluster,
                formula=formula,
                compute=fn,
                source=US_SOURCE,
                license=US_LICENSE,
            )
        )

    # ---------------------------------------------------------------- Size
    add("size_me", "Size", "log(market equity)", lambda p: _log(p.mcap))
    add("size_at", "Size", "log(total assets)", lambda p: _log(p.level("Assets")))
    add("size_sale", "Size", "log(TTM revenue)", lambda p: _log(p.flow("Revenues")))
    add("size_be", "Size", "log(book equity)", lambda p: _log(p.level("StockholdersEquity")))

    # ---------------------------------------------------------------- Value
    add(
        "be_me",
        "Value",
        "book equity / market equity",
        lambda p: _safe(p.level("StockholdersEquity"), p.mcap),
    )
    add(
        "at_me", "Value", "total assets / market equity", lambda p: _safe(p.level("Assets"), p.mcap)
    )
    add(
        "ni_me",
        "Value",
        "TTM net income / market equity (earnings yield)",
        lambda p: _safe(p.flow("NetIncome"), p.mcap),
    )
    add(
        "sale_me",
        "Value",
        "TTM revenue / market equity",
        lambda p: _safe(p.flow("Revenues"), p.mcap),
    )
    add(
        "ocf_me",
        "Value",
        "TTM operating cash flow / market equity",
        lambda p: _safe(p.flow("OperatingCashFlow"), p.mcap),
    )
    add(
        "ebit_me",
        "Value",
        "TTM operating income / market equity",
        lambda p: _safe(p.flow("OperatingIncome"), p.mcap),
    )
    add(
        "div_me",
        "Value",
        "TTM dividends paid / market equity",
        lambda p: _safe(p.flow("Dividends"), p.mcap),
    )
    add(
        "ni_be",
        "Value",
        "TTM net income / book equity",
        lambda p: _safe(p.flow("NetIncome"), p.level("StockholdersEquity")),
    )
    add(
        "ebit_ev",
        "Value",
        "TTM operating income / enterprise value (ME + debt - cash)",
        lambda p: _safe(
            p.flow("OperatingIncome"),
            p.mcap.add(p.level("Liabilities"), fill_value=np.nan).sub(
                p.level("Cash"), fill_value=np.nan
            ),
        ),
    )
    add("cash_me", "Value", "cash / market equity", lambda p: _safe(p.level("Cash"), p.mcap))
    add(
        "nwc_me",
        "Value",
        "net working capital / market equity",
        lambda p: _safe(p.level("AssetsCurrent").sub(p.level("LiabilitiesCurrent")), p.mcap),
    )

    # ---------------------------------------------------------------- Profitability
    add(
        "ni_at",
        "Profitability",
        "TTM net income / assets (ROA)",
        lambda p: _safe(p.flow("NetIncome"), p.level("Assets")),
    )
    add(
        "gp_at",
        "Profitability",
        "TTM gross profit / assets (Novy-Marx)",
        lambda p: _safe(_gp(p), p.level("Assets")),
    )
    add(
        "ebit_at",
        "Profitability",
        "TTM operating income / assets",
        lambda p: _safe(p.flow("OperatingIncome"), p.level("Assets")),
    )
    add(
        "ocf_at",
        "Profitability",
        "TTM operating cash flow / assets",
        lambda p: _safe(p.flow("OperatingCashFlow"), p.level("Assets")),
    )
    add(
        "ni_sale",
        "Profitability",
        "TTM net margin",
        lambda p: _safe(p.flow("NetIncome"), p.flow("Revenues")),
    )
    add(
        "ebit_sale",
        "Profitability",
        "TTM operating margin",
        lambda p: _safe(p.flow("OperatingIncome"), p.flow("Revenues")),
    )
    add("gp_sale", "Profitability", "TTM gross margin", lambda p: _safe(_gp(p), p.flow("Revenues")))
    add(
        "pretax_at",
        "Profitability",
        "TTM pre-tax income / assets",
        lambda p: _safe(p.flow("PretaxIncome"), p.level("Assets")),
    )
    add(
        "roe",
        "Profitability",
        "TTM net income / book equity (ROE)",
        lambda p: _safe(p.flow("NetIncome"), p.level("StockholdersEquity")),
    )

    # ---------------------------------------------------------------- Quality
    add(
        "at_turn",
        "Quality",
        "TTM revenue / assets (asset turnover)",
        lambda p: _safe(p.flow("Revenues"), p.level("Assets")),
    )
    add("cash_at", "Quality", "cash / assets", lambda p: _safe(p.level("Cash"), p.level("Assets")))
    add(
        "rd_sale",
        "Quality",
        "TTM R&D / revenue",
        lambda p: _safe(p.flow("ResearchAndDevelopment"), p.flow("Revenues")),
    )
    add(
        "rd_at",
        "Quality",
        "TTM R&D / assets",
        lambda p: _safe(p.flow("ResearchAndDevelopment"), p.level("Assets")),
    )
    add(
        "tax_rate",
        "Quality",
        "TTM effective tax rate",
        lambda p: _safe(p.flow("IncomeTax"), p.flow("PretaxIncome")),
    )
    add(
        "opex_sale",
        "Quality",
        "TTM SG&A / revenue (cost discipline)",
        lambda p: _safe(p.flow("SellingGeneralAdmin"), p.flow("Revenues")),
    )
    add(
        "ocf_ni",
        "Quality",
        "TTM operating cash flow / net income (earnings backed by cash)",
        lambda p: _safe(p.flow("OperatingCashFlow"), p.flow("NetIncome")),
    )
    add(
        "intan_at",
        "Quality",
        "(goodwill + intangibles) / assets",
        lambda p: _safe(
            p.level("Goodwill").add(p.level("IntangiblesExGoodwill"), fill_value=0.0),
            p.level("Assets"),
        ),
    )
    add(
        "noa_at",
        "Quality",
        "net operating assets / assets",
        lambda p: _safe(
            p.level("Assets")
            .sub(p.level("Cash"))
            .sub(
                p.level("Liabilities")
                .sub(p.level("LongTermDebt"), fill_value=0.0)
                .sub(p.level("ShortTermDebt"), fill_value=0.0)
            ),
            p.level("Assets"),
        ),
    )
    add(
        "sbc_sale",
        "Quality",
        "TTM share-based comp / revenue (no clean CN twin)",
        lambda p: _safe(p.flow("ShareBasedComp"), p.flow("Revenues")),
    )
    add(
        "dep_at",
        "Quality",
        "TTM depreciation+amortisation / assets",
        lambda p: _safe(p.flow("DepreciationAmortization"), p.level("Assets")),
    )

    # ---------------------------------------------------------------- Investment
    add(
        "at_gr1",
        "Investment",
        "YoY asset growth (Cooper-Gulen-Schill)",
        lambda p: _growth(p.level("Assets"), p.level_lag("Assets")),
    )
    add(
        "capx_at",
        "Investment",
        "TTM capex / assets",
        lambda p: _safe(p.flow("CapEx"), p.level("Assets")),
    )
    add(
        "inv_gr1",
        "Investment",
        "YoY inventory growth",
        lambda p: _growth(p.level("Inventory"), p.level_lag("Inventory")),
    )
    add(
        "ppe_gr1",
        "Investment",
        "YoY net PP&E growth",
        lambda p: _growth(p.level("PPE"), p.level_lag("PPE")),
    )
    add(
        "coa_gr1",
        "Investment",
        "YoY current-asset growth",
        lambda p: _growth(p.level("AssetsCurrent"), p.level_lag("AssetsCurrent")),
    )
    add(
        "ncoa_gr1",
        "Investment",
        "YoY non-current asset growth (derived: assets - current)",
        lambda p: _growth(
            p.level("AssetsNoncurrentDerived"),
            p.level_lag("Assets").sub(p.level_lag("AssetsCurrent")),
        ),
    )
    add(
        "gw_gr1",
        "Investment",
        "YoY goodwill growth (acquisition intensity)",
        lambda p: _growth(p.level("Goodwill"), p.level_lag("Goodwill")),
    )
    add(
        "be_gr1",
        "Investment",
        "YoY book equity growth",
        lambda p: _growth(p.level("StockholdersEquity"), p.level_lag("StockholdersEquity")),
    )

    # ---------------------------------------------------------------- Profit Growth
    add(
        "ni_gr1",
        "ProfitGrowth",
        "YoY TTM net-income growth",
        lambda p: _growth(p.flow("NetIncome"), p.market("NetIncome__prior")),
    )
    add(
        "sale_gr1",
        "ProfitGrowth",
        "YoY TTM revenue growth",
        lambda p: _growth(p.flow("Revenues"), p.market("Revenues__prior")),
    )
    add(
        "ebit_gr1",
        "ProfitGrowth",
        "YoY TTM operating-income growth",
        lambda p: _growth(p.flow("OperatingIncome"), p.market("OperatingIncome__prior")),
    )
    add(
        "ocf_gr1",
        "ProfitGrowth",
        "YoY TTM operating-cash-flow growth",
        lambda p: _growth(p.flow("OperatingCashFlow"), p.market("OperatingCashFlow__prior")),
    )
    add(
        "re_gr1",
        "ProfitGrowth",
        "YoY retained-earnings growth",
        lambda p: _growth(p.level("RetainedEarnings"), p.level_lag("RetainedEarnings")),
    )
    add(
        "ni_gr_at",
        "ProfitGrowth",
        "TTM net income scaled by LAGGED assets",
        lambda p: _safe(p.flow("NetIncome"), p.level_lag("Assets")),
    )
    add(
        "gp_gr_at",
        "ProfitGrowth",
        "TTM gross profit scaled by LAGGED assets",
        lambda p: _safe(_gp(p), p.level_lag("Assets")),
    )

    # ---------------------------------------------------------------- Accruals
    add(
        "taccr_at",
        "Accruals",
        "(TTM net income - TTM OCF) / assets (Sloan)",
        lambda p: _safe(p.flow("NetIncome").sub(p.flow("OperatingCashFlow")), p.level("Assets")),
    )
    add(
        "wcaccr_at",
        "Accruals",
        "YoY change in net working capital / assets",
        lambda p: _safe(
            p.level("AssetsCurrent")
            .sub(p.level("LiabilitiesCurrent"))
            .sub(p.level_lag("AssetsCurrent").sub(p.level_lag("LiabilitiesCurrent"))),
            p.level("Assets"),
        ),
    )
    add(
        "ar_gr_sale",
        "Accruals",
        "YoY receivable growth minus revenue growth (channel stuffing)",
        lambda p: _growth(p.level("Receivables"), p.level_lag("Receivables")).sub(
            _growth(p.flow("Revenues"), p.market("Revenues__prior"))
        ),
    )
    add(
        "inv_gr_sale",
        "Accruals",
        "YoY inventory growth minus revenue growth",
        lambda p: _growth(p.level("Inventory"), p.level_lag("Inventory")).sub(
            _growth(p.flow("Revenues"), p.market("Revenues__prior"))
        ),
    )
    add(
        "dsri",
        "Accruals",
        "receivables / TTM revenue (days sales in receivables)",
        lambda p: _safe(p.level("Receivables"), p.flow("Revenues")),
    )
    add(
        "dep_ppe",
        "Accruals",
        "TTM D&A / net PP&E (depreciation-rate manipulation check)",
        lambda p: _safe(p.flow("DepreciationAmortization"), p.level("PPE")),
    )

    # ---------------------------------------------------------------- Low Leverage
    add(
        "debt_at",
        "LowLeverage",
        "total liabilities / assets",
        lambda p: _safe(p.level("Liabilities"), p.level("Assets")),
    )
    add(
        "debt_be",
        "LowLeverage",
        "total liabilities / book equity",
        lambda p: _safe(p.level("Liabilities"), p.level("StockholdersEquity")),
    )
    add(
        "curr_ratio",
        "LowLeverage",
        "current assets / current liabilities",
        lambda p: _safe(p.level("AssetsCurrent"), p.level("LiabilitiesCurrent")),
    )
    add(
        "quick_ratio",
        "LowLeverage",
        "(current assets - inventory) / current liabilities",
        lambda p: _safe(
            p.level("AssetsCurrent").sub(p.level("Inventory"), fill_value=0.0),
            p.level("LiabilitiesCurrent"),
        ),
    )
    add(
        "cash_debt",
        "LowLeverage",
        "cash / total liabilities",
        lambda p: _safe(p.level("Cash"), p.level("Liabilities")),
    )
    add(
        "intcov",
        "LowLeverage",
        "TTM operating income / TTM interest expense",
        lambda p: _safe(p.flow("OperatingIncome"), p.flow("InterestExpense")),
    )
    add(
        "ltdebt_at",
        "LowLeverage",
        "long-term debt / assets",
        lambda p: _safe(p.level("LongTermDebt"), p.level("Assets")),
    )

    # ---------------------------------------------------------------- Debt / Equity Issuance
    add(
        "debt_gr1",
        "DebtIssuance",
        "YoY total-liability growth",
        lambda p: _growth(p.level("Liabilities"), p.level_lag("Liabilities")),
    )
    add(
        "ltdebt_gr1",
        "DebtIssuance",
        "YoY long-term debt growth",
        lambda p: _growth(p.level("LongTermDebt"), p.level_lag("LongTermDebt")),
    )
    add(
        "stdebt_share",
        "DebtIssuance",
        "short-term debt / total liabilities",
        lambda p: _safe(p.level("ShortTermDebt"), p.level("Liabilities")),
    )
    add(
        "eqiss_share",
        "DebtIssuance",
        "YoY growth in shares outstanding (dilution)",
        lambda p: _growth(
            p.level("CommonStockSharesOutstanding"), p.level_lag("CommonStockSharesOutstanding")
        ),
    )
    add(
        "eqiss_cash",
        "DebtIssuance",
        "TTM stock issued / assets",
        lambda p: _safe(p.flow("StockIssued"), p.level("Assets")),
    )
    add(
        "fin_cf_at",
        "DebtIssuance",
        "TTM financing cash flow / assets (net external funding)",
        lambda p: _safe(p.flow("FinancingCashFlow"), p.level("Assets")),
    )

    # -------------------------------------------- accounting x market
    add(
        "noa_me",
        "Value",
        "net operating assets / market equity",
        lambda p: _safe(p.level("Assets").sub(p.level("Cash")), p.mcap),
    )
    add(
        "at_me_gr",
        "Value",
        "YoY asset growth scaled by market equity",
        lambda p: _safe(p.level("Assets").sub(p.level_lag("Assets")), p.mcap),
    )

    return out


def compute_all(panels: FundamentalPanels) -> tuple[dict[str, Panel], dict[str, str]]:
    """Run every spec; failures are reported per factor, never raised."""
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
                skipped[spec.name] = "all missing (inputs absent?)"
                continue
            values[spec.name] = panel
        except Exception as exc:
            skipped[spec.name] = f"{type(exc).__name__}: {exc}"
    return values, skipped


def clusters() -> dict[str, int]:
    out: dict[str, int] = {}
    for s in all_specs():
        out[s.cluster] = out.get(s.cluster, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
