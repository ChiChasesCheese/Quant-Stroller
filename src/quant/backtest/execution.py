"""execution — generalized maker/taker execution cost model.

A single, signed-bps cost model shared by the vectorized research gate
(``run_experiment(fee_bps=...)``) and the e2e gate, so the two can't disagree on
what a trade costs. Fees follow NautilusTrader's sign convention verbatim:
*positive bps = commission paid, NEGATIVE bps = rebate earned* — a pure-maker
strategy that earns the exchange's maker rebate therefore has a NEGATIVE
effective cost.

Three OSS fee semantics motivate the shape:

- **Nautilus** (the model we mirror — we already run ``NautilusEngine``) carries
  signed ``maker_fee`` / ``taker_fee`` on the instrument and reads the liquidity
  side off the order (``LiquiditySide.MAKER`` / ``TAKER``); it is the only
  framework that *probabilistically* models passive (maker) fills, via
  ``FillModel(prob_fill_on_limit=...)`` — the queue-position / adverse-selection
  proxy mirrored here by ``maker_fill_prob``. ``NautilusEngine(order_type="limit",
  prob_fill_on_limit=...)`` wires that model on the replay path (qs-m7l); the
  research-gate cost model here stays the signed-bps summary, not a book sim.
- **freqtrade** collapses to a single ``fee`` charged twice (entry + exit) and,
  when unset, pulls ``max(maker, taker)`` from ccxt — i.e. conservatively assumes
  the taker side. That conservatism is our default ``style="taker"``.
- **hummingbot** splits maker/taker percent fees per connector, where a negative
  maker decimal denotes a rebate (same sign convention adopted here).

``FeeSpec`` reads the per-market ``fees:`` yaml block; ``ExecutionModel`` turns a
trading style (taker / passive maker, with a fill probability and an optional
``chase_unfilled`` taker fallback) into a single ``cost_bps()`` float that the
cost wall consumes directly.
"""

from __future__ import annotations

from dataclasses import dataclass

from quant.config import market_config


@dataclass(frozen=True)
class FeeSpec:
    """Signed per-side fees in basis points for one market.

    ``taker_bps`` / ``maker_bps`` follow the Nautilus / hummingbot sign
    convention: positive = commission paid, negative = rebate earned.
    ``slippage_bps`` is the modeled spread-crossing / impact penalty incurred when
    *taking* liquidity (a resting maker order does not cross the spread).
    """

    taker_bps: float
    maker_bps: float
    slippage_bps: float

    @classmethod
    def from_market(cls, market_full: str) -> FeeSpec:
        """Read the ``fees:`` block of ``config/markets/<market>.yaml``.

        Fallbacks (so markets that don't split maker/taker still resolve, mirroring
        :func:`quant.core.instruments.instrument_spec`):

        - missing ``taker_bps`` -> ``commission_bps`` (cn.stock carries a bps
          commission) or ``0.0`` (us.stock is commission-free; its per-share
          ``commission_per_share`` is not a bps rate, so it maps to ~0 here);
        - missing ``maker_bps`` -> ``taker_bps`` (freqtrade-style single fee, i.e.
          assume the maker pays the same as the taker absent a quoted rebate);
        - missing ``slippage_bps`` -> ``0.0``.
        """
        fees = market_config(market_full).get("fees", {})
        taker = float(fees.get("taker_bps", fees.get("commission_bps", 0.0)) or 0.0)
        maker_raw = fees.get("maker_bps")
        maker = float(taker if maker_raw is None else maker_raw)
        slippage = float(fees.get("slippage_bps", 0.0) or 0.0)
        return cls(taker_bps=taker, maker_bps=maker, slippage_bps=slippage)


@dataclass(frozen=True)
class ExecutionModel:
    """Trading style -> a single one-way ``cost_bps()`` for the cost wall.

    ``style`` is either:

    - ``"taker"`` (aggressive / market / spread-crossing limit) — the default and
      conservative choice, matching freqtrade's ``max(maker, taker)``; or
    - ``"maker"`` (passive / resting limit) — pays the (possibly negative)
      ``maker_bps`` on the fraction that actually fills.

    For a maker strategy ``maker_fill_prob`` is the fraction of intended size that
    fills passively — Nautilus's ``FillModel(prob_fill_on_limit=...)`` queue /
    adverse-selection proxy. When ``chase_unfilled`` is True the unfilled remainder
    is assumed to be chased as a taker (paying ``taker_bps + slippage_bps`` on that
    fraction); otherwise it is simply not traded. ``chase_unfilled`` is the
    adverse-selection guard: it keeps a "free" negative-fee edge from being booked
    at the full rebate, since the size you fail to fill passively is exactly the
    size you must chase across the spread.
    """

    fee: FeeSpec
    style: str = "taker"
    maker_fill_prob: float = 1.0
    chase_unfilled: bool = False

    @classmethod
    def from_market(
        cls,
        market_full: str,
        *,
        style: str = "taker",
        maker_fill_prob: float = 1.0,
        chase_unfilled: bool = False,
    ) -> ExecutionModel:
        """Build from the market yaml's fee block (see :meth:`FeeSpec.from_market`)."""
        return cls(
            fee=FeeSpec.from_market(market_full),
            style=style,
            maker_fill_prob=maker_fill_prob,
            chase_unfilled=chase_unfilled,
        )

    def cost_bps(self) -> float:
        """One-way effective cost in bps for this style (signed; may be negative).

        - **taker**: ``taker_bps + slippage_bps`` — cross the spread every time.
        - **maker**: ``maker_fill_prob * maker_bps`` on the passively-filled
          fraction (``maker_bps`` may be negative = rebate), plus, iff
          ``chase_unfilled``, ``(1 - maker_fill_prob) * (taker_bps + slippage_bps)``
          on the remainder chased as a taker.

        Consumed directly by ``run_experiment(fee_bps=model.cost_bps())``, which
        applies ``fee = fee_bps / 1e4`` and books ``weights * ret - turnover * fee``.
        A pure-maker rebate strategy can therefore yield a *negative* cost, which
        the cost wall treats as a credit per unit turnover.
        """
        taker_cost = self.fee.taker_bps + self.fee.slippage_bps
        if self.style == "taker":
            return taker_cost
        if self.style == "maker":
            filled = self.maker_fill_prob * self.fee.maker_bps
            chased = (1.0 - self.maker_fill_prob) * taker_cost if self.chase_unfilled else 0.0
            return filled + chased
        raise ValueError(f"unknown execution style {self.style!r}; expected 'taker' or 'maker'")
