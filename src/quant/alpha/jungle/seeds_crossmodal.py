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

``fields`` are panel keys inside a resolved bundle; ``requirements`` are the
:func:`~quant.alpha.providers.resolve_bundle` axes that unlock those panels
(``net_income`` → ``fundamental``). :func:`seed_formulas_for_panels` feeds applicable
formulas into :class:`~quant.alpha.jungle.proposer.RefineRequest` ``zoo_examples`` so the
proposer sees literature priors from iteration 0 — not an inert catalog.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

# Panel key → data_requirement axis. Price fields stay on ``ohlcv``; everything else maps to
# the provider that emits it (FundamentalProvider / ShortInterestProvider / …).
FIELD_REQUIREMENTS: dict[str, str] = {
    # US EDGAR raw + CN jqdata valuation (FundamentalProvider)
    "net_income": "fundamental",
    "equity": "fundamental",
    "revenue": "fundamental",
    "assets": "fundamental",
    "roe": "fundamental",
    "pe": "fundamental",
    "pb": "fundamental",
    "ps": "fundamental",
    "mcap": "fundamental",
    "turnover": "fundamental",
    "npgrowth": "fundamental",
    # short / margin
    "short_interest": "short",
    "short_ratio": "margin",
    "margin_bal": "margin",
}


@dataclass(frozen=True)
class CrossModalSeed:
    """One public cross-modal formula.

    ``fields`` are the non-price panel keys the formula references; a bundle must carry them
    for the formula to evaluate. ``requirements`` (derived) are the provider axes a caller
    must pass to :func:`~quant.alpha.providers.resolve_bundle` to unlock those panels —
    panel keys alone cannot drive bundle resolution.
    """

    name: str
    formula: str
    fields: tuple[str, ...]
    mechanism: str
    source: str

    @property
    def requirements(self) -> tuple[str, ...]:
        """``("ohlcv", …)`` axes needed to resolve a bundle that can evaluate this seed."""
        axes = {"ohlcv"}
        for field in self.fields:
            try:
                axes.add(FIELD_REQUIREMENTS[field])
            except KeyError as exc:
                raise KeyError(
                    f"seed {self.name!r} field {field!r} has no FIELD_REQUIREMENTS mapping"
                ) from exc
        # ohlcv first, then sorted extras — stable for AlphaDef / resolve_bundle callers
        return ("ohlcv", *sorted(a for a in axes if a != "ohlcv"))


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


def seed_formulas_for_panels(panel_keys: Iterable[str]) -> list[str]:
    """Formulas of seeds whose declared ``fields`` are all present in ``panel_keys``.

    Used as few-shot priors for :class:`~quant.alpha.jungle.proposer.RefineRequest`
    ``zoo_examples`` when the search bundle is cross-modal. OHLCV-only keys yield ``[]`` —
    price-only searches must not pretend fundamental priors are available.
    """
    available = frozenset(panel_keys)
    return [s.formula for s in _SEEDS if set(s.fields) <= available]
