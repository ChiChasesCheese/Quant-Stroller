"""Cross-modal seed alphas — public formula definitions combining price with fundamentals.

These are transcriptions of *canonical, openly-published* cross-sectional predictors onto the
Alpha-Jungle DSL, so the miner starts a cross-modal search from economically-literate priors
instead of re-discovering value/quality from scratch. Each seed combines a fundamental panel
(from :class:`~quant.alpha.providers.FundamentalProvider`) with the ``ohlcv`` ``close`` panel —
the interaction a mutation proposer cannot invent but the literature has documented for decades.

Sources (formula definitions are open; no proprietary data): Fama & French (HML book/price),
Basu 1977 (E/P), Novy-Marx 2013 (gross profitability), and the Chen & Zimmermann *Open Source
Asset Pricing* catalog (openassetpricing.com) which publishes ~200 predictor definitions. Only
the definitions are used here; nothing is copied from any dataset.

Each seed leaves here as a *candidate*: it earns a verdict only from ``run_experiment``
(purged-CV / DSR / PBO), never from being on this list. Jungle proposes; the gates dispose.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CrossModalSeed:
    """One public cross-modal formula. ``fields`` are the non-price panels it needs (beyond
    ``ohlcv``); a bundle must carry them for the formula to evaluate."""

    name: str
    formula: str
    fields: tuple[str, ...]
    mechanism: str
    source: str


_SEEDS: tuple[CrossModalSeed, ...] = (
    CrossModalSeed(
        "earnings_yield",
        "Rank(net_income / close)",
        ("net_income",),
        "E/P value: cheap-earnings names outperform; the loser is the extrapolator overpaying "
        "for growth.",
        "Basu 1977; Chen-Zimmermann 'EP'",
    ),
    CrossModalSeed(
        "book_to_price",
        "Rank(equity / close)",
        ("equity",),
        "B/P value (the classic HML long leg): high book-to-price is the value premium.",
        "Fama-French 1992 (HML)",
    ),
    CrossModalSeed(
        "sales_to_price",
        "Rank(revenue / close)",
        ("revenue",),
        "S/P value: robust to earnings management that distorts E/P (revenue is harder to game).",
        "Chen-Zimmermann 'SP'",
    ),
    CrossModalSeed(
        "gross_profitability",
        "Rank(net_income / assets)",
        ("net_income", "assets"),
        "Profitability/quality (ROA proxy): profitable firms earn higher returns at equal price.",
        "Novy-Marx 2013",
    ),
    CrossModalSeed(
        "roe_quality",
        "Rank(roe)",
        ("roe",),
        "Return-on-equity quality: persistent profitability the market under-extrapolates.",
        "Chen-Zimmermann 'roe' family",
    ),
    CrossModalSeed(
        "revenue_growth",
        "Rank(Pct(revenue, 252))",
        ("revenue",),
        "Year-over-year sales growth; a fundamental-momentum axis orthogonal to price momentum.",
        "Chen-Zimmermann growth family",
    ),
    CrossModalSeed(
        "value_x_momentum",
        "Rank(net_income / close) * Rank(Pct(close, 126))",
        ("net_income",),
        "Value AND price-momentum together — the cross-modal interaction: cheap names that have "
        "started to work. The archetypal edge a price-only or fundamental-only miner cannot see.",
        "Asness-Moskowitz-Pedersen 2013 (value+momentum) — combination is the novelty",
    ),
)

#: name -> seed, the public interface.
CROSSMODAL_SEEDS: dict[str, CrossModalSeed] = {s.name: s for s in _SEEDS}
