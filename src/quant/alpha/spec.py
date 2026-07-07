"""AlphaDef — the declarative alpha artifact (decoupled design <-> test queue).

An alpha is a *declaration*: "I need these data panels, and here is a pure transform
producing a higher=long signal." It carries no knowledge of how data is fetched or how
it is gated. Authoring sources (the combinatorial generator, web-scouted candidates, a
fundamental-factor library, hand-written, an LLM) all emit ``AlphaDef``s into one queue;
:mod:`quant.experiment.alpha_queue` resolves the declared data and runs the standard
gate. Adding a data source is a new provider, not a change to the queue.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class AlphaDef:
    """One declarative alpha. ``formula`` is a :mod:`quant.alpha.formulaic` expression over
    the panels named by ``data_requirements`` (higher = more long). ``data_requirements`` is
    the set of data keys the alpha AND its tradeable book need (always includes the price
    for the book — declare ``"ohlcv"`` even for a fundamental alpha)."""

    name: str
    formula: str
    market: str = "us.stock"
    data_requirements: tuple[str, ...] = ("ohlcv",)
    horizon: int = 21
    long_short: bool = True
    frac: float = 0.2
    n_trials: int = 1
    family: str = ""
    source: str = ""
    mechanism: str = ""
    extra: dict[str, str] = field(default_factory=dict)

    def content_id(self) -> str:
        """Stable, market-specific id = ``aq_<market>_<family>_<hash(formula, market, reqs)>``.

        Market-specific because the SAME formula on a different market is a different
        experiment (its values/verdict differ); the hash makes re-submitting an identical
        alpha idempotent (same id -> the queue skips a ledgered id)."""
        short = self.market.split(".")[0]
        slug = re.sub(r"[^a-z0-9]+", "_", (self.family or self.name).lower()).strip("_")[:24]
        payload = f"{self.formula}|{self.market}|{','.join(sorted(self.data_requirements))}"
        digest = hashlib.sha1(payload.encode()).hexdigest()[:8]
        return f"aq_{short}_{slug}_{digest}"
