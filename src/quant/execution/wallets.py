"""Wallets — capital accounting + position sizing, freqtrade's ``wallets.py`` analog.

freqtrade's Wallets tracks free/used/total balance and turns a "I want to enter
this pair" decision into a concrete stake via ``tradable_balance_ratio`` (keep a
cash buffer), ``max_open_trades`` (cap concurrent positions), and stake bounds.

We do the portfolio-native version: ``size_targets`` takes raw target *weights*
(what the signal wants) and the live account, and returns *sized* weights that
respect the capital policy — drop dust, cap any single stake, keep only the top
``max_open_trades`` by conviction, then scale gross exposure down to the tradable
ratio. It is a pure function, so it composes in front of ``LiveEngine.tick``:

    sized = wallets.size_targets(raw_weights, router.account())
    engine.tick(marks, sized, locked=locked)

Production path: ``run_track`` / ``BookSpec.wallets`` (``WalletsConfig``, yaml via
``from_mapping``) applies this composition before every tick. The research
``research/wallets_dryrun.py`` script is the same seam, offline.

Sizing only ever *shrinks* exposure (cap / drop / scale-down); it never levers up.
"""

from __future__ import annotations

from dataclasses import dataclass

from quant.core.symbols import Symbol
from quant.core.types import Account


def _clamp_magnitude(w: float, cap: float) -> float:
    """Clamp |w| to cap, preserving sign."""
    if w >= 0:
        return min(w, cap)
    return max(w, -cap)


@dataclass
class Wallets:
    """Capital policy applied to target weights.

    - ``tradable_balance_ratio``: max gross (sum of |weight|) to deploy; the rest
      stays as a cash buffer.
    - ``max_open_trades``: keep only the N highest-conviction names.
    - ``max_stake_ratio``: cap any single position's |weight|.
    - ``min_stake_ratio``: drop dust positions below this |weight|.
    """

    tradable_balance_ratio: float = 1.0
    max_open_trades: int | None = None
    max_stake_ratio: float | None = None
    min_stake_ratio: float = 0.0

    # ---- accounting (freqtrade free/used/total) ----
    def total(self, account: Account) -> float:
        return account.equity

    def used(self, account: Account) -> float:
        return sum(abs(p.market_value or 0.0) for p in account.positions)

    def free(self, account: Account) -> float:
        return account.cash

    # ---- sizing ----
    def size_targets(
        self, target_weights: dict[Symbol, float], account: Account
    ) -> dict[Symbol, float]:
        # 1. drop zeros and dust.
        items: list[tuple[Symbol, float]] = [
            (s, w) for s, w in target_weights.items() if w != 0.0 and abs(w) >= self.min_stake_ratio
        ]

        # 2. cap each single stake.
        if self.max_stake_ratio is not None:
            items = [(s, _clamp_magnitude(w, self.max_stake_ratio)) for s, w in items]

        # 3. keep the top-N by conviction (|weight|).
        if self.max_open_trades is not None:
            items = sorted(items, key=lambda kv: abs(kv[1]), reverse=True)[: self.max_open_trades]

        # 4. scale gross down to the tradable ratio (never up).
        gross = sum(abs(w) for _, w in items)
        if gross > self.tradable_balance_ratio and gross > 0.0:
            scale = self.tradable_balance_ratio / gross
            items = [(s, w * scale) for s, w in items]

        return dict(items)
