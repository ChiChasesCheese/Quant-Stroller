"""sell-vol ruin boundary — how big can the short straddle get before a real crash blows it up?

The friction gate (qs-y1na.5) already established that the pod is **statistically** alive at
the realistic cost point: Sharpe 0.76, PSR 0.984. What it did not answer is the question that
actually decides whether this can be switched on: **short vol does not decay, it detonates.**
That table's own MaxDD column goes -17% at 6.0 vol points and -26% at 7.5. A Sharpe is a
statement about the middle of the distribution; a written straddle dies in the tail.

The machinery to model that already exists and is NOT re-implemented here:
:class:`~quant.broker.paper_options.PaperOptionsBroker` carries Deribit-shaped margin
(``pct * notional + mark liability``), a maintenance level at half the initial rate, and a
forced liquidation that fills ``gap_through_pct`` **through** the ask — precisely the fill a
short-gamma book does not get in the move that liquidates it. This script drives that broker;
writing a parallel margin calculation here would test the wrong rules.

**Scenarios are measured, not invented.** A grid of round numbers would silently assume spot
and vol move independently. They do not: over 1952 days of BTC/DVOL (2021-03 onward) the
daily spot-vol correlation is **-0.33** — the crash and the vol spike arrive together, and
both hurt a written straddle. So each stress is a real (return, DVOL change) PAIR observed on
one real day, ranked by damage to a short straddle rather than by headline drop. The worst
observed joint shock is the FTX collapse (2022-11-09: spot -14.3% with DVOL +38.1 points).

Two honesty notes on the scenario set:

* **Beyond-sample tail.** DVOL history begins 2021-03, so it never saw 2020-03-12 (BTC -50%
  in a day). Excluding that because the vol index did not exist yet would let the worst crash
  in the asset's history define the safe size. Those rows are included, flagged
  ``beyond-sample``, with the IV shock stated as an assumption rather than a measurement.
* **One-day shocks only.** This measures a gap, not a grind: a multi-day crash that keeps
  re-margining a surviving book is worse than any single row here. The boundary this produces
  is therefore an **upper** bound on safe size.

The deliverable is a *risk* boundary, not an alpha verdict, so nothing here is written to the
experiment ledger — the ledger records gate verdicts, and conflating the two would let a
stress test masquerade as a passed gate (the same line ``papertrack.sellvol_forward`` draws).

    uv run python research/sellvol_ruin_boundary_e2e.py
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.broker.paper_options import PaperOptionsBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.options.black_scholes import black_scholes_price

# --- book under test: the structure papertrack actually runs ------------------------------
_UNDERLYING = "BTC"
_TARGET_DTE_DAYS = 7.0  # strategy.sell_vol.select_straddle default
_INITIAL_CAPITAL = 100_000.0
_STRIKE_STEP = 1_000.0  # Deribit BTC strike grid
_BASE_SPOT = 100_000.0  # normalised; results are ratios, so the level only sets rounding

#: Half-spread as a fraction of premium. 2.5% is the broker's own derived prior (the measured
#: 1.20-vol-point ATM half-spread ~= 2.4% of a short-dated ATM premium at 50 vol,
#: research-log 2026-07-26). A CALM-regime number: in the moves stressed here the real spread
#: blows out, which is exactly what ``gap_through_pct`` on the liquidation is standing in for.
_HALF_SPREAD_PCT = 0.025

#: Margin utilisations to probe: fraction of equity posted as INITIAL margin at entry.
_MARGIN_UTILS = (0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50)

_MACRO_START = datetime(2021, 1, 1, tzinfo=UTC)  # DVOL history begins 2021-03


@dataclass(frozen=True)
class Shock:
    """A one-day joint (spot, implied-vol) move applied the day after the straddle is sold."""

    label: str
    spot_ret: float  # fractional spot return
    dvol_chg: float  # change in DVOL, in vol POINTS (annualised %, e.g. +38.1)
    source: str  # observed date, or the assumption behind a beyond-sample row


def load_joint_history() -> pd.DataFrame:
    """Daily BTC return alongside the same day's DVOL change (the joint shock distribution)."""
    store = MacroStore(root="market_data/macro")
    panel = (
        macro_panel([_UNDERLYING, "DVOL_BTC"], _MACRO_START, datetime.now(tz=UTC), store=store)
        .ffill()
        .dropna()
    )
    joint = pd.DataFrame(
        {
            "spot": panel[_UNDERLYING],
            "ret": panel[_UNDERLYING].pct_change(fill_method=None),
            "dvol_chg": panel["DVOL_BTC"].diff(),
            "dvol": panel["DVOL_BTC"],
        }
    ).dropna()
    return joint


def straddle_damage(joint: pd.DataFrame) -> pd.Series:
    """Rank days by damage to a written straddle, not by headline drop.

    A short straddle loses on |spot move| (gamma) AND on rising implied vol (vega), so ranking
    by return alone would miss a vol-spike day that barely moved spot. This is a deliberately
    crude ordering — its only job is to SELECT which real days to simulate properly; the
    actual P&L comes from repricing both legs through the broker."""
    return joint["ret"].abs() + 0.01 * joint["dvol_chg"].clip(lower=0.0)


def build_scenarios(joint: pd.DataFrame, *, n_observed: int = 6) -> list[Shock]:
    """The worst observed joint shocks, plus the beyond-sample crashes DVOL never saw."""
    worst = joint.loc[straddle_damage(joint).nlargest(n_observed).index].sort_values("ret")
    shocks = [
        Shock(
            label=f"{ts:%Y-%m-%d}",
            spot_ret=float(row.ret),
            dvol_chg=float(row.dvol_chg),
            source=f"observed (spot {row.ret:+.1%}, DVOL {row.dvol_chg:+.1f}pt)",
        )
        for ts, row in worst.iterrows()
    ]
    # Beyond-sample: DVOL starts 2021-03, so the asset's worst day is absent from the panel.
    # The IV shock is an ASSUMPTION (scaled from the observed spot-vol slope), not a reading.
    slope = _observed_vol_slope(joint)
    for ret, name in ((-0.30, "-30% gap"), (-0.50, "2020-03-12 style -50%")):
        shocks.append(
            Shock(
                label=name,
                spot_ret=ret,
                dvol_chg=abs(ret) * slope,
                source=f"beyond-sample; IV shock ASSUMED = |ret| x {slope:.0f} (fitted slope)",
            )
        )
    return shocks


def _observed_vol_slope(joint: pd.DataFrame) -> float:
    """DVOL points per unit of down-move, fitted on down days — the basis for tail IV shocks."""
    down = joint[joint["ret"] < 0]
    slope, _ = np.polyfit(-down["ret"].to_numpy(), down["dvol_chg"].to_numpy(), 1)
    return float(slope)


def _symbols(strike: float, expiry: date) -> tuple[Symbol, Symbol]:
    tok = f"{expiry.day:02d}{expiry.strftime('%b').upper()}{expiry.strftime('%y')}"
    call = Symbol.parse(f"crypto.option.{_UNDERLYING}-{tok}-{strike:.0f}-C")
    put = Symbol.parse(f"crypto.option.{_UNDERLYING}-{tok}-{strike:.0f}-P")
    return call, put


def _coin_premium(spot: float, strike: float, t_years: float, iv: float, *, is_call: bool) -> float:
    """Deribit quotes premium in the COIN, so the USD Black-Scholes price is divided by spot."""
    usd = float(black_scholes_price(spot, strike, t_years, iv, is_call=is_call))
    return max(usd / spot, 0.0)


def _quote_both(
    broker: PaperOptionsBroker,
    syms: tuple[Symbol, Symbol],
    *,
    spot: float,
    strike: float,
    t_years: float,
    iv: float,
    ts: datetime,
) -> None:
    """Push a two-sided quote for each leg, priced off the current (spot, iv, t)."""
    for sym, is_call in zip(syms, (True, False), strict=True):
        mid = _coin_premium(spot, strike, t_years, iv, is_call=is_call)
        half = mid * _HALF_SPREAD_PCT
        broker.set_quote(sym, bid=max(mid - half, 0.0), ask=mid + half, underlying=spot, ts=ts)


def _contracts_for_util(
    *, util: float, equity: float, spot: float, strike: float, t_years: float, iv: float
) -> float:
    """Straddle size whose INITIAL margin equals ``util`` x equity, floored to the lot grid.

    Margin is linear in size (``pct * notional + mark liability`` scales with contracts), so
    the per-contract cost inverts directly. Floored to ``lot_size`` — the venue's 0.1 minimum
    is a hard structural floor and is never relaxed for a small book."""
    call_mid = _coin_premium(spot, strike, t_years, iv, is_call=True) * spot
    put_mid = _coin_premium(spot, strike, t_years, iv, is_call=False) * spot
    per_contract = 0.15 * spot * 2.0 + call_mid + put_mid  # short_margin_pct from the yaml
    raw = util * equity / per_contract
    return float(np.floor(raw / 0.1) * 0.1)


def run_case(shock: Shock, util: float, *, base_iv: float) -> dict[str, Any]:
    """Sell the straddle, apply the one-day joint shock, let the broker decide about ruin."""
    t0 = datetime(2025, 1, 1, tzinfo=UTC)
    expiry = date(2025, 1, 8)  # 7 DTE, the strategy default
    strike = round(_BASE_SPOT / _STRIKE_STEP) * _STRIKE_STEP
    syms = _symbols(strike, expiry)

    broker = PaperOptionsBroker(
        initial_cash=_INITIAL_CAPITAL, half_spread_pct=_HALF_SPREAD_PCT, now=t0
    )
    t_entry = _TARGET_DTE_DAYS / 365.0
    _quote_both(broker, syms, spot=_BASE_SPOT, strike=strike, t_years=t_entry, iv=base_iv, ts=t0)

    contracts = _contracts_for_util(
        util=util,
        equity=_INITIAL_CAPITAL,
        spot=_BASE_SPOT,
        strike=strike,
        t_years=t_entry,
        iv=base_iv,
    )
    if contracts <= 0:
        return {"contracts": 0.0, "note": "below lot floor"}

    for sym in syms:  # write both legs at the venue's bid
        broker.submit(
            Order(
                client_id=f"ruin-{sym.code}",
                symbol=sym,
                side=OrderSide.SELL,
                type=OrderType.MARKET,
                qty=contracts,
            )
        )

    entry = broker.account()
    margin_at_entry = broker.margin_used()

    # --- the shock: one day later, spot gapped and implied vol repriced -------------------
    t1 = t0 + pd.Timedelta(days=1).to_pytimedelta()
    spot1 = _BASE_SPOT * (1.0 + shock.spot_ret)
    iv1 = max(base_iv + shock.dvol_chg / 100.0, 0.01)
    t_after = max((_TARGET_DTE_DAYS - 1.0) / 365.0, 1e-6)
    _quote_both(broker, syms, spot=spot1, strike=strike, t_years=t_after, iv=iv1, ts=t1)

    after = broker.account()
    pnl_pct = (after.equity - entry.equity) / entry.equity
    return {
        "contracts": round(contracts, 2),
        "margin_util_actual": round(margin_at_entry / entry.equity, 3),
        "notional_x_equity": round(contracts * 2.0 * _BASE_SPOT / entry.equity, 2),
        "equity_after": round(after.equity, 0),
        "pnl_pct": round(pnl_pct, 4),
        "liquidated": bool(broker.liquidations),
        "ruined": after.equity <= 0.0,
    }


#: Total seller haircut in VOL POINTS, matching the friction gate's ladder (qs-y1na.5):
#: 2.0 = spread only, 4.5 = term mismatch only, 6.0 = the realistic point, 7.5 = its upper
#: edge. Charged by filling the SALE at ``iv - haircut`` while marking the liability at the
#: true ``iv`` — you sold below mid, and you still owe the market's vol. Without this the
#: replay compounds an unearned premium, which inflates equity and therefore *understates*
#: ruin risk: the error runs in the dangerous direction, so it cannot be left out.
_VOL_HAIRCUTS = (0.0, 2.0, 4.5, 6.0, 7.5)


def replay_path(
    joint: pd.DataFrame, util: float, *, haircut_vol_pts: float = 6.0
) -> dict[str, Any]:
    """Roll a written straddle through the REAL 2021-2026 path and see whether it survives.

    The single-day table answers "what does the worst day do?". This answers the question
    that actually kills short-vol books: **what does the whole history do?** A writer rarely
    dies to one gap — it dies to a run of them, because every loss shrinks the equity that
    the next position is margined against, so the book keeps selling into a falling account.
    Only a path replay shows that compounding.

    Every week: sell the ATM straddle at that day's DVOL, hold to expiry, let the broker mark
    it daily off real spot and real DVOL. Sizing is re-derived from CURRENT equity each time,
    so a drawdown automatically reduces the next sale — the honest version of the feedback
    loop, and still it is the loop that does the damage."""
    ts0 = joint.index[0].to_pydatetime()
    broker = PaperOptionsBroker(
        initial_cash=_INITIAL_CAPITAL, half_spread_pct=_HALF_SPREAD_PCT, now=ts0
    )
    equity_curve: list[float] = []
    open_legs: tuple[Symbol, Symbol] | None = None
    strike = 0.0
    expiry: date | None = None
    n_sold = 0

    for ts, row in joint.iterrows():
        now = ts.to_pydatetime()
        spot, iv = float(row["spot"]), float(row["dvol"]) / 100.0
        broker.set_time(now)  # settles anything that expired on the way

        if open_legs is not None and expiry is not None and now.date() >= expiry:
            open_legs, expiry = None, None  # settled by set_time above

        if open_legs is None:  # open a fresh weekly straddle
            strike = round(spot / _STRIKE_STEP) * _STRIKE_STEP
            expiry = (now + pd.Timedelta(days=_TARGET_DTE_DAYS)).date()
            open_legs = _symbols(strike, expiry)
            t_entry = _TARGET_DTE_DAYS / 365.0
            # Fill the sale at a worse vol than the market's — the haircut, charged once.
            iv_sell = max(iv - haircut_vol_pts / 100.0, 0.01)
            _quote_both(
                broker, open_legs, spot=spot, strike=strike, t_years=t_entry, iv=iv_sell, ts=now
            )
            equity_now = broker.account().equity
            contracts = _contracts_for_util(
                util=util,
                equity=equity_now,
                spot=spot,
                strike=strike,
                t_years=t_entry,
                iv=iv,
            )
            if contracts > 0 and equity_now > 0:
                for sym in open_legs:
                    broker.submit(
                        Order(
                            client_id=f"roll-{n_sold}-{sym.code}",
                            symbol=sym,
                            side=OrderSide.SELL,
                            type=OrderType.MARKET,
                            qty=contracts,
                        )
                    )
                n_sold += 1
                # Re-mark at the TRUE vol immediately: the haircut is a cost taken at entry,
                # not one that quietly shows up a day later.
                _quote_both(
                    broker, open_legs, spot=spot, strike=strike, t_years=t_entry, iv=iv, ts=now
                )
        else:  # mark the open position against today's real spot and real DVOL
            t_left = max((expiry - now.date()).days / 365.0, 1e-6) if expiry else 1e-6
            _quote_both(broker, open_legs, spot=spot, strike=strike, t_years=t_left, iv=iv, ts=now)

        equity_curve.append(broker.account().equity)

    curve = pd.Series(equity_curve, index=joint.index)
    peak = curve.cummax()
    max_dd = float(((curve - peak) / peak).min())
    daily = curve.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan).dropna()
    sharpe = (
        float(daily.mean() / daily.std() * np.sqrt(365))
        if len(daily) > 1 and daily.std() > 0
        else float("nan")
    )
    years = len(curve) / 365.0
    ratio = float(curve.iloc[-1] / _INITIAL_CAPITAL)
    cagr = float(ratio ** (1.0 / years) - 1.0) if ratio > 0 and years > 0 else float("nan")
    return {
        "util": util,
        "straddles_sold": n_sold,
        "sharpe": round(sharpe, 2),
        "cagr": round(cagr, 4),
        "calmar": round(cagr / abs(max_dd), 2) if max_dd < 0 else float("nan"),
        "final_equity": round(float(curve.iloc[-1]), 0),
        "total_return": round(float(curve.iloc[-1] / _INITIAL_CAPITAL - 1.0), 4),
        "max_drawdown": round(max_dd, 4),
        "liquidations": len(broker.liquidations),
        "ruined": bool(curve.min() <= 0.0),
        "min_equity": round(float(curve.min()), 0),
    }


def main() -> None:
    joint = load_joint_history()
    base_iv = float(joint["dvol"].median()) / 100.0
    slope = _observed_vol_slope(joint)

    print("sell-vol ruin boundary — real joint (spot, IV) shocks against the live margin rules")
    print(
        f"BTC/DVOL {joint.index.min():%Y-%m} -> {joint.index.max():%Y-%m} "
        f"({len(joint)} days) | spot-vol corr {joint.ret.corr(joint.dvol_chg):+.3f} | "
        f"base IV {base_iv:.0%} (DVOL median)"
    )
    print(
        f"book: short {_TARGET_DTE_DAYS:.0f}DTE ATM straddle, ${_INITIAL_CAPITAL:,.0f} capital, "
        f"Deribit margin 15%/7.5% maint, liquidation fills 20% through the ask"
    )
    print(f"down-day vol slope: {slope:.0f} DVOL points per 100% down-move (fitted)")

    scenarios = build_scenarios(joint)
    rows: list[dict[str, Any]] = []

    header = f"{'scenario':22} {'spot':>7} {'dIV':>7}  " + " ".join(
        f"{u:>7.0%}" for u in _MARGIN_UTILS
    )
    print(f"\n{'=' * 100}\nEQUITY CHANGE after the shock (LIQ = forced liquidation)\n{header}")
    for shock in scenarios:
        cells = []
        for util in _MARGIN_UTILS:
            res = run_case(shock, util, base_iv=base_iv)
            rows.append({"scenario": shock.label, "util": util, "source": shock.source, **res})
            if res.get("contracts", 0) <= 0:
                cells.append(f"{'--':>7}")
            elif res["liquidated"]:
                cells.append(f"{'LIQ':>7}")
            else:
                cells.append(f"{res['pnl_pct']:>+7.1%}")
        print(
            f"{shock.label:22} {shock.spot_ret:>+7.1%} {shock.dvol_chg:>+7.1f}  " + " ".join(cells)
        )

    _print_boundary(rows, scenarios)

    # --- the path test: the same book rolled through the whole real history ---------------
    print(
        f"\n{'=' * 100}\nPATH REPLAY — weekly ATM straddle rolled through the REAL 2021-2026 tape"
    )
    print("(the single-day table above is a gap; THIS is the compounding a writer actually faces)")
    print(
        "haircut = total seller cost in vol points (qs-y1na.5 ladder); cells are "
        "total return / max drawdown, LIQ marks a forced liquidation\n"
    )
    print(
        f"{'util':>6}  "
        + "  ".join(f"{h:>17}" for h in ("0.0pt", "2.0pt", "4.5pt", "6.0pt", "7.5pt"))
    )
    paths = []
    for util in _MARGIN_UTILS:
        cells = []
        for hc in _VOL_HAIRCUTS:
            p = replay_path(joint, util, haircut_vol_pts=hc)
            paths.append({"haircut_vol_pts": hc, **p})
            mark = "LIQ " if p["liquidations"] else ("RUIN" if p["ruined"] else "")
            cells.append(f"{p['total_return']:>+9.0%}/{p['max_drawdown']:>+5.0%}{mark:>4}")
        print(f"{util:>6.0%}  " + "  ".join(cells))

    _print_size_recommendation(paths)

    out = Path("research/sellvol_ruin_boundary_results.json")
    out.write_text(json.dumps({"shocks": rows, "paths": paths}, indent=2))
    print(f"\nwrote {out}")
    print(
        "UPPER BOUND: single-day gaps only — a multi-day crash that re-margins a surviving "
        "book is worse, so the safe size below is a ceiling, not a target."
    )


def _print_size_recommendation(paths: list[dict[str, Any]], *, realistic_pt: float = 6.0) -> None:
    """Turn the grid into the one number the pod needs: how big is it allowed to get?

    Read at the realistic cost point, because that is the one the friction gate called live.
    Growth-optimal size (the utilisation with the highest CAGR) is the Kelly peak — and
    Kelly is famously the point past which returns FALL while drawdown keeps climbing, so
    it is a ceiling to stay under, never a target. Half-Kelly is the standard practitioner
    haircut and is what gets reported as the recommendation."""
    df = pd.DataFrame([p for p in paths if p["haircut_vol_pts"] == realistic_pt])
    if df.empty:
        return
    peak = df.loc[df.cagr.idxmax()]
    half_kelly_util = peak["util"] / 2.0
    nearest = df.iloc[(df["util"] - half_kelly_util).abs().argsort().iloc[0]]
    print(
        f"\n{'=' * 100}\nSIZE RECOMMENDATION (at the realistic {realistic_pt:.1f} vol-point cost)"
    )
    print(f"{'util':>6} {'CAGR':>8} {'Sharpe':>8} {'max DD':>9} {'Calmar':>8}")
    for _, r in df.iterrows():
        flag = "  <- growth-optimal (Kelly ceiling)" if r["util"] == peak["util"] else ""
        flag = "  <- RECOMMENDED (half-Kelly)" if r["util"] == nearest["util"] else flag
        print(
            f"{r['util']:>6.0%} {r['cagr']:>+8.1%} {r['sharpe']:>8.2f} "
            f"{r['max_drawdown']:>+9.1%} {r['calmar']:>8.2f}{flag}"
        )
    print(
        f"\n  Kelly ceiling  {peak['util']:.0%} util -> CAGR {peak['cagr']:+.1%}, "
        f"max DD {peak['max_drawdown']:+.1%} (past here CAGR falls, drawdown keeps rising)"
    )
    print(
        f"  RECOMMENDATION {nearest['util']:.0%} util -> CAGR {nearest['cagr']:+.1%}, "
        f"max DD {nearest['max_drawdown']:+.1%}, Calmar {nearest['calmar']:.2f}"
    )


def _print_boundary(rows: list[dict[str, Any]], scenarios: list[Shock]) -> None:
    """The actual deliverable: the largest utilisation that survives each scenario set."""
    df = pd.DataFrame(rows)
    observed = {s.label for s in scenarios if s.source.startswith("observed")}
    print(f"\n{'=' * 100}\nSAFE SIZE — largest margin utilisation with no forced liquidation")
    for name, subset in (
        ("observed history (2021-03+)", df[df.scenario.isin(observed)]),
        ("incl. beyond-sample tail", df),
    ):
        survivors = [
            u
            for u in _MARGIN_UTILS
            if not subset[(subset.util == u) & subset.liquidated].shape[0]
            and subset[subset.util == u].contracts.gt(0).all()
        ]
        worst = subset[subset.util == max(survivors)].pnl_pct.min() if survivors else float("nan")
        cap = f"{max(survivors):.0%}" if survivors else "NONE (liquidated at every size)"
        print(f"  {name:30} -> max util {cap:>10}   worst-case equity {worst:+.1%}")


if __name__ == "__main__":
    main()
