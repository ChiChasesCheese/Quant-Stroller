"""Alpha sources — every authoring path emits ``AlphaDef``s into the one queue.

The decoupling made concrete: the combinatorial generator, the web-scouted candidates,
the fundamental-factor library, and the public alpha-zoo (Alpha101+GTJA191) are just
functions returning ``list[AlphaDef]``. The queue (:mod:`quant.experiment.alpha_queue`)
consumes them identically. Adding a new authoring path (or a new data axis like
fundamentals) is a new source function here — the queue and gate are untouched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from quant.alpha.generator import generate_formulas
from quant.alpha.spec import AlphaDef

if TYPE_CHECKING:
    from quant.alpha.library import FactorSpec

_SCOUTED = Path(__file__).resolve().parents[3] / "research" / "alpha2026_candidates.json"
_SCOUTED_APPLIES = {
    "equity": {"us.stock", "cn.stock"},
    "fx": {"fx.spot"},
    "crypto": {"crypto.spot"},
    "any": {"us.stock", "cn.stock", "fx.spot", "crypto.spot"},
}

# Classic fundamental cross-section (value / quality / growth / size), OHLCV+fundamental.
# Names match FundamentalProvider's panels. higher = long. These were mostly REJECTED on
# CN when tested directly (BACKLOG 2026-07-04); the value here is the pluggable path +
# fundamental x price composites, not re-litigating the anomalies.
_FUNDAMENTAL: list[tuple[str, str, str]] = [
    ("value_ep", "(1.0 / (pe + 1e-9)).rank(axis=1)", "earnings yield 1/PE:低估值做多"),
    ("value_bp", "(1.0 / (pb + 1e-9)).rank(axis=1)", "book/price 1/PB:低估值做多"),
    ("value_sp", "(1.0 / (ps + 1e-9)).rank(axis=1)", "sales/price 1/PS:低估值做多"),
    ("quality_roe", "roe.rank(axis=1)", "高 ROE 质量做多"),
    ("growth_np", "npgrowth.rank(axis=1)", "净利同比增长做多(PEAD 代理)"),
    ("size_small", "(-mcap).rank(axis=1)", "小市值溢价"),
    ("low_turnover", "(-turnover).rank(axis=1)", "低换手(低关注/低投机)做多"),
    # fundamental x price composite — the genuinely new angle the axis unlocks
    (
        "value_x_mom",
        "((1.0 / (pe + 1e-9)).rank(axis=1) + (close.shift(21) / close.shift(252) - 1).rank(axis=1))",
        "价值+动量复合",
    ),
    (
        "quality_x_lowvol",
        "(roe.rank(axis=1) + (-close.pct_change().rolling(60).std()).rank(axis=1))",
        "质量+低波复合",
    ),
]


def generated_alphas(market: str, *, horizon: int = 21) -> list[AlphaDef]:
    """The combinatorial generator's pool as AlphaDefs (OHLCV-only)."""
    specs = generate_formulas(pairwise=True)
    n = len(specs)
    long_short = market != "cn.stock"
    return [
        AlphaDef(
            name=s["id"],
            formula=s["formula"],
            market=market,
            horizon=horizon,
            long_short=long_short,
            n_trials=n,
            family=s["family"],
            source="generator",
            mechanism=s["mechanism"],
        )
        for s in specs
    ]


def scouted_alphas(market: str, *, horizon: int = 21) -> list[AlphaDef]:
    """Web-scouted 2026 candidates applicable to ``market`` as AlphaDefs (OHLCV-only)."""
    if not _SCOUTED.exists():
        return []
    cands = json.loads(_SCOUTED.read_text())
    applicable = [
        c
        for c in cands
        if market
        in set().union(*(_SCOUTED_APPLIES.get(t, set()) for t in c.get("markets", ["any"])))
    ]
    n = len(applicable)
    long_short = market != "cn.stock"
    return [
        AlphaDef(
            name=c["id"],
            formula=c["formula_py"],
            market=market,
            horizon=horizon,
            long_short=long_short,
            n_trials=n,
            family=c["id"],
            source=str(c.get("source", "scouted")),
            mechanism=str(c.get("mechanism", "")),
        )
        for c in applicable
    ]


def margin_alphas(market: str, *, horizon: int = 21) -> list[AlphaDef]:
    """两融 leverage/short-interest alphas (+ margin x price composite). cn.stock long-only.
    Reads MarginProvider panels margin_bal/short_ratio/fin_flow."""
    if market != "cn.stock":
        return []
    defs = [
        (
            "margin_crowd_rev",
            "(-(margin_bal / margin_bal.rolling(20).mean() - 1)).rank(axis=1)",
            "融资余额激增=拥挤多头,均值回归(降杠杆做多未拥挤)",
        ),
        ("short_squeeze", "short_ratio.rank(axis=1)", "融券占比高=挤空上行潜力"),
        (
            "fin_flow_mom",
            "fin_flow.rolling(5).mean().rank(axis=1)",
            "净融资流入=杠杆资金关注(动量)",
        ),
        (
            "margin_x_rev",
            "((-(margin_bal / margin_bal.rolling(20).mean() - 1)).rank(axis=1) + (-(close / close.shift(5) - 1)).rank(axis=1))",
            "融资拥挤反转 x 短期价格反转复合",
        ),
    ]
    n = len(defs)
    return [
        AlphaDef(
            name=name,
            formula=f,
            market=market,
            horizon=horizon,
            long_short=False,
            n_trials=n,
            family=name,
            data_requirements=("ohlcv", "margin"),
            source="margin_lib",
            mechanism=m,
        )
        for name, f, m in defs
    ]


def billboard_alphas(market: str, *, horizon: int = 21) -> list[AlphaDef]:
    """龙虎榜 hot-money attention alphas (+ composite). cn.stock long-only.
    Reads BillboardProvider panel hot_net (aggregate net seat buying)."""
    if market != "cn.stock":
        return []
    defs = [
        ("hot_money_follow", "hot_net.rank(axis=1)", "游资净买入=跟随(关注/资金流)"),
        ("hot_money_fade", "(-hot_net).rank(axis=1)", "上榜关注见顶=反向(注意力反转)"),
        (
            "hot_x_mom",
            "(hot_net.rank(axis=1) + (close.shift(1) / close.shift(10) - 1).rank(axis=1))",
            "游资净买 x 短期动量确认复合",
        ),
    ]
    n = len(defs)
    return [
        AlphaDef(
            name=name,
            formula=f,
            market=market,
            horizon=horizon,
            long_short=False,
            n_trials=n,
            family=name,
            data_requirements=("ohlcv", "billboard"),
            source="billboard_lib",
            mechanism=m,
        )
        for name, f, m in defs
    ]


def guidance_alphas(market: str, *, horizon: int = 21) -> list[AlphaDef]:
    """CN earnings-guidance (业绩预告) surprise as AlphaDefs — the native PEAD axis.

    Declares ``("ohlcv", "guidance")``: the book trades on price, the signal reads the
    guidance surprise panel. Only meaningful for ``cn.stock`` (US guidance would need a
    separate provider). higher surprise = long; cn.stock is long-only."""
    if market != "cn.stock":
        return []
    defs = [
        ("pead_guidance", "guidance.rank(axis=1)", "业绩预告惊喜(预告净利变动%)的盘后漂移 PEAD"),
        (
            "pead_guidance_x_mom",
            "(guidance.rank(axis=1) + (close.shift(1) / close.shift(21) - 1).rank(axis=1))",
            "业绩预告惊喜 + 短期动量复合(信息扩散 + 价格确认)",
        ),
    ]
    n = len(defs)
    return [
        AlphaDef(
            name=name,
            formula=formula,
            market=market,
            horizon=horizon,
            long_short=False,
            n_trials=n,
            family=name,
            data_requirements=("ohlcv", "guidance"),
            source="guidance_lib",
            mechanism=mech,
        )
        for name, formula, mech in defs
    ]


def fundamental_alphas(market: str, *, horizon: int = 21) -> list[AlphaDef]:
    """Classic value/quality/growth/size + fundamental x price composites as AlphaDefs.

    Declare ``("ohlcv", "fundamental")`` — the book trades on price (ohlcv) while the
    signal reads fundamental panels (pe/roe/...). ``cn.stock`` is long-only (no
    single-stock short)."""
    n = len(_FUNDAMENTAL)
    long_short = market != "cn.stock"
    return [
        AlphaDef(
            name=name,
            formula=formula,
            market=market,
            horizon=horizon,
            long_short=long_short,
            n_trials=n,
            family=name,
            data_requirements=("ohlcv", "fundamental"),
            source="fundamental_lib",
            mechanism=mech,
        )
        for name, formula, mech in _FUNDAMENTAL
    ]


def zoo_alphas(
    market: str,
    *,
    horizon: int = 21,
    specs: dict[str, FactorSpec] | None = None,
    limit: int | None = None,
) -> list[AlphaDef]:
    """Public alpha-zoo (Alpha101 + GTJA191 FactorSpecs) as AlphaDefs for ``run_queue``.

    Each alpha carries ``extra["library"]=spec.name`` so :func:`run_alpha` evaluates via
    ``compute_library`` (ta_cn callables), not the formulaic compiler — the zoo formulas
    are not formulaic strings. Pass ``specs=`` to inject a hermetic subset in tests;
    default loads the full libraries (needs ``[alphas]``). ``cn.stock`` is long-only.
    Also seeds the process-local library registry so ``run_queue(n_jobs>)`` workers can
    resolve the same specs without re-loading ta_cn.
    """
    from quant.alpha.library import load_alpha101, load_alpha191
    from quant.experiment.alpha_queue import set_library_registry

    pool: dict[str, FactorSpec] = (
        dict(specs) if specs is not None else {**load_alpha101(), **load_alpha191()}
    )
    names = sorted(pool)[:limit]
    n = len(names)
    long_short = market != "cn.stock"
    out: list[AlphaDef] = []
    for name in names:
        spec = pool[name]
        out.append(
            AlphaDef(
                name=spec.name,
                # content_id payload: stable library key (not the human docstring)
                formula=f"__lib__:{spec.name}",
                market=market,
                horizon=horizon,
                long_short=long_short,
                n_trials=n,
                family=spec.family,
                source="zoo_library",
                mechanism=spec.formula[:200],
                extra={"library": spec.name},
            )
        )
    set_library_registry(dict(pool))
    return out
