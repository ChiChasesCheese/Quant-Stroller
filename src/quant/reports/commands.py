"""``quant.reports``'s CLI surface — the F1-F5 risk-layer report (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.

``factor-report`` lives here rather than in ``quant.risk`` for a structural reason: it
reaches ``quant.experiment.capacity`` and ``quant.reports.ensemble_lab``, and both of
those import ``quant.risk`` — putting the command under ``risk`` would close a cycle
that ``.importlinter``'s acyclic-siblings contract forbids. ``quant.reports`` already
sits above every package this command touches.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import click

from quant.data.commands import load_us_stock_panels

if TYPE_CHECKING:
    import pandas as pd


@click.command("factor-report")
@click.option("--lookback", default=252, show_default=True, help="Momentum formation window (bars)")
@click.option(
    "--fit",
    type=click.Choice(["ols", "gls"]),
    default="ols",
    show_default=True,
    help="Risk-model fit",
)
@click.option(
    "--ensemble/--no-ensemble",
    default=False,
    show_default=True,
    help="Also blend momentum+reversal (F2) and print the optimizer's neutral target book",
)
def factor_report(lookback: int, fit: str, ensemble: bool) -> None:
    """The Citadel risk layer (F1-F5) on the local us.stock baseline cache (no network).

    Builds style/sector exposures + a factor risk model, factor-neutralizes a 12-1 momentum
    L/S book, and reports: PnL attribution (factor vs specific), deployability (capacity /
    turnover / decay), and whether a transient factor is hiding in the residuals. With
    ``--ensemble``, additionally blends momentum+reversal into one book (F2, causal
    min-variance) and prints the constrained optimizer's factor/dollar-neutral target weights.
    """
    from typing import cast

    from quant.data.reference import us_static_reference
    from quant.reports import factor_lab
    from quant.risk.market import market_exposures

    panels = load_us_stock_panels()
    close = panels["close"]
    volume = panels.get("volume")

    # qs-zadr: the CLI is a **thin rendering shell** -- all numbers are produced in quant.reports
    # (the contract at the top of reports/__init__.py). It used to re-implement the whole
    # F1/F3/F4/F5 line inline (~110 lines), which had diverged from the factor_lab the web layer
    # uses. The one thing that must not be lost is the **richer yardstick**: real market cap +
    # sector (#202), which style-only lacks -- so it is injected as `exposures` rather than
    # downgrading the CLI to style-only.
    shares, sector_map = us_static_reference(close.columns)
    exposures = market_exposures(
        "us.stock",
        close,
        volume=volume,
        shares_outstanding=shares if not shares.empty else None,
        sector_map=sector_map or None,
    )
    lab = factor_lab(close, volume=volume, fit=fit, lookback=int(lookback), exposures=exposures)

    factor_names = cast("list[str]", lab["factor_names"])
    span_start = cast("pd.Timestamp", lab["start"]).date()
    span_end = cast("pd.Timestamp", lab["end"]).date()
    click.echo(f"universe {lab['n_names']} names, {span_start} -> {span_end}")
    n_sectors = sum(1 for f in factor_names if f.startswith("sector_"))
    click.echo(
        f"risk model ({fit}): {len(factor_names)} factors "
        f"(size={'yes' if 'size' in factor_names else 'no'}, industries={n_sectors})"
    )
    click.echo(f"  factors = {factor_names}\n")

    attr = cast("dict[str, float]", lab["summary"])
    click.echo("PnL attribution (factor-neutral momentum book):")
    click.echo(
        f"  factor {attr['factor']:+.3f} | specific {attr['specific']:+.3f} "
        f"| total {attr['total']:+.3f}"
    )
    click.echo(f"  factor share = {attr['factor_share']:.1%} (lower = purer stock-picking)\n")

    dep = cast("dict[str, object]", lab["deployability"])
    dk = cast("dict[str, float]", dep["decay"])
    click.echo("deployability:")
    click.echo(f"  annual one-way turnover = {float(cast('float', dep['annual_turnover'])):.1f}x")
    if "capacity_usd" in dep:
        click.echo(f"  capacity @10% ADV       = ${float(cast('float', dep['capacity_usd'])):,.0f}")
    click.echo(
        f"  Sharpe decay {dk['first_half_sharpe']:+.2f} -> {dk['second_half_sharpe']:+.2f}"
        f"  gate={lab['decay_gate']}\n"
    )

    # The risk-calibration section below still needs these two intermediates; take them from
    # the lab instead of recomputing.
    neutral = cast("pd.DataFrame", lab["neutral_book"])
    returns = close.pct_change(fill_method=None)

    tf = cast("dict[str, object] | None", lab["transient"])
    if tf is None:
        click.echo("transient factor: none admitted (no persistent residual driver OOS)")
    else:
        click.echo(
            f"transient factor 'regime': OOS explained "
            f"{float(cast('float', tf['oos_explained'])):.1%} "
            f"vs baseline {float(cast('float', tf['baseline'])):.1%}"
        )

    if ensemble:
        from typing import cast

        from quant.reports import ensemble_lab

        ens = ensemble_lab(close, volume=volume, lookback=int(lookback))
        eq = cast("pd.DataFrame", ens["equity"])
        click.echo("\nF2 ensemble (momentum + reversal, causal min-variance blend):")
        for col in eq.columns:
            click.echo(f"  {col:<14} cumulative return {eq[col].iloc[-1] - 1.0:+.1%}")
        tw = cast("pd.Series", ens["target_weights"])
        top = tw.reindex(tw.abs().sort_values(ascending=False).head(10).index)
        click.echo("\noptimizer target book (latest date, factor+dollar neutral, |w|<=5%):")
        for name_, w_ in top.items():
            click.echo(f"  {name_:<8} {w_:+.3f}")
        click.echo(f"  sum(w) = {tw.sum():+.4f}   gross = {tw.abs().sum():.2f}")

    # P7 predicted-vs-realized risk calibration (research/backlog/risk.md): rolling, causal
    # refit of the same risk model against the momentum book above, ratio should hover ~1.0.
    from typing import cast

    from quant.risk.calibration import calibration_summary, predicted_vs_realized

    calib_window = 21
    calib = predicted_vs_realized(
        returns, exposures, neutral, window=calib_window, min_train=252, method=fit
    )
    calib_summary = calibration_summary(calib)
    n_periods = cast("int", calib_summary["n_periods"])
    click.echo("\npredicted-vs-realized risk calibration (rolling, causal refit):")
    if n_periods == 0:
        click.echo("  not enough history for a rolling calibration check")
    else:
        median_ratio = cast("float", calib_summary["median_ratio"])
        n_outside = cast("int", calib_summary["n_outside_band"])
        frac_outside = cast("float", calib_summary["frac_outside_band"])
        lo_band, hi_band = cast("tuple[float, float]", calib_summary["band"])
        click.echo(
            f"  {n_periods} rolling {calib_window}-bar periods, median ratio "
            f"(realized/predicted vol) = {median_ratio:.2f}"
        )
        click.echo(
            f"  {n_outside}/{n_periods} periods outside [{lo_band:.1f}, {hi_band:.1f}] band "
            f"({frac_outside:.1%}) — systematic drift flags a miscalibrated / "
            "missing-factor risk model"
        )


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(factor_report)
