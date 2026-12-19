"""``quant.factortiming``'s CLI surface — the all-weather timed book (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.
"""

from __future__ import annotations

import click


@click.command("allweather")
@click.option(
    "--store",
    "store_root",
    default=None,
    help=(
        "FactorReturnStore root (default: market_data/factors). A RELATIVE path is "
        "anchored at the repo root, not at your cwd (qs-z040)."
    ),
)
@click.option(
    "--markets",
    default="us,cn,fx",
    show_default=True,
    help="Comma-separated market shorthands (us/cn/fx/crypto) to pool. crypto history "
    "starts 2018 and truncates the pooled complete-row panel — add it deliberately "
    "with a smaller --min-train.",
)
@click.option(
    "--min-train",
    default=96,
    show_default=True,
    help="Min training months (pooled multi-market panels are history-bound; raise it "
    "for single-market runs with deep history)",
)
@click.option(
    "--exclude",
    default="",
    help="Comma-separated factor ids to drop BEFORE the complete-row filter "
    "(a short-history factor would otherwise truncate the pooled panel)",
)
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON")
def allweather(
    store_root: str | None, markets: str, min_train: int, exclude: str, as_json: bool
) -> None:
    """All-weather factor-timing book: standardized factor library -> three-layer shrinkage
    timing -> target weights + lambda risk dashboard.

    Pools every store-resident factor of the chosen markets into one shrinkage-timed
    book (Lehnherr-Mehta-Nagel 2025), prints the OOS evidence (gross/net Sharpe vs
    static / equal-weight / un-shrunk), the λ stability diagnosis (an ex-ante
    do-not-deploy signal), and the deployable next-period target book (gross = 1).
    """
    import json as _json

    from quant.data.factors.store import FactorReturnStore
    from quant.factortiming.allweather import (
        AllWeatherConfig,
        load_factor_library,
        run_allweather,
    )

    shorthand = {
        "us": "us.stock",
        "cn": "cn.stock",
        "fx": "fx.spot",
        "crypto": "crypto.spot",
    }
    try:
        chosen = tuple(shorthand[m.strip()] for m in markets.split(",") if m.strip())
    except KeyError as exc:
        raise click.BadParameter(f"unknown market {exc.args[0]!r}; use us/cn/fx/crypto") from exc
    store = FactorReturnStore(root=store_root) if store_root else FactorReturnStore()
    excluded = tuple(x.strip() for x in exclude.split(",") if x.strip())
    try:
        library = load_factor_library(store, markets=chosen, exclude=excluded)
        result = run_allweather(library, AllWeatherConfig(min_train=min_train))
    except ValueError as exc:
        # actionable diagnosis: the pooled complete-row panel is as short as its
        # latest-starting factor — name the culprits so --exclude can fix it.
        starts = []
        for fid in store.list_factors():
            lo, _hi = store.coverage(fid)
            if lo is not None:
                starts.append((str(lo.date()), fid))
        latest = ", ".join(f"{fid} (from {d})" for d, fid in sorted(starts, reverse=True)[:5])
        raise click.ClickException(
            f"{exc}\n  Pooled panel is only as long as its latest-starting factor. "
            f"Latest starters: {latest}.\n  Fix: --exclude <short-history ids>, drop a "
            f"market, or lower --min-train."
        ) from exc

    if as_json:
        click.echo(
            _json.dumps(
                {
                    "summary": result.summary(),
                    "target_weights": {
                        k: round(float(v), 6) for k, v in result.target_weights.items()
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    s = result.summary()
    click.echo(
        f"All-weather timed book — {s['n_factors']} factors, OOS {s['oos_start']} → {s['oos_end']}"
    )
    click.echo(
        f"  Sharpe: timed {s['sharpe_timed_gross']} (net {s['sharpe_timed_net']}) | "
        f"static {s['sharpe_static']} | equal-weight {s['sharpe_equal_weight']} | "
        f"naive λ=0 {s['sharpe_naive_lambda0']}"
    )
    click.echo(
        f"  turnover {s['ann_turnover_x']}x/yr | lambda_diagnosis: {s['lambda_diagnosis']} "
        f"(deploy λ={s['deploy_lambda']})"
    )
    click.echo(f"  target book (as of {s['target_asof']}, gross=1):")
    for fid, w in result.target_weights.sort_values(key=lambda x: -x.abs()).items():
        click.echo(f"    {fid:16s} {w:+.4f}")
    click.echo(f"  gross by market: {s['target_gross_by_market']}")


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(allweather)
