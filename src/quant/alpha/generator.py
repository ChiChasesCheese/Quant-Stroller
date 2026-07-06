"""Combinatorial formulaic-alpha generator — propose factors, the gates dispose.

Enumerates interpretable factor formulas by permuting {field, operator, window} over a
set of mechanism families drawn from the published literature (momentum, reversal, vol,
range, volume, lottery, seasonality-free price structure...), plus optional pairwise
rank composites. Emits formula strings for :mod:`quant.alpha.formulaic` — higher = long,
causal (past-only), cross-sectional (``rank(axis=1)``).

This is deliberately a *generator*, not a judge: it floods the funnel with well-formed
candidates. The honesty burden is downstream — the Deflated Sharpe must be charged for
the FULL generated count (``n_trials = len(generate_formulas())`` + the web seeds), not
just the survivors, or this becomes a p-hacking machine. See ``research/alpha_factory.py``.

Deterministic: the enumeration order is fixed, so a routine re-run proposes the same pool
(idempotent gating keys on the formula hash).
"""

from __future__ import annotations

from typing import Any

DEFAULT_WINDOWS = (5, 10, 20, 60, 120)

# Each family is a template with a ``{k}`` window slot (and some a ``{s}`` skip slot).
# ``sign`` is the higher=long orientation the literature reports; ``mechanism`` documents why.
# ``_RET`` is the daily simple return, reused so ex-div/adjustment stays in one place.
_RET = "close.pct_change()"
_FAMILIES: list[dict[str, Any]] = [
    {
        "family": "reversal",
        "sign": "-",
        "tmpl": "(close / close.shift({k}) - 1)",
        "mechanism": "短期反转:近端赢家回吐(流动性提供补偿/过度反应修正)",
    },
    {
        "family": "momentum",
        "sign": "+",
        "tmpl": "(close.shift({s}) / close.shift({k}) - 1)",
        "mechanism": "中期动量:信息缓慢扩散驱动的收益延续(跳过最近 {s} 天避开反转)",
        "skip": True,
    },
    {
        "family": "low_vol",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).std())",
        "mechanism": "低波异象:高波票被彩票需求高估,低波风险调整后更优",
    },
    {
        "family": "low_range",
        "sign": "-",
        "tmpl": "(((high - low) / close).rolling({k}).mean())",
        "mechanism": "低振幅(ATR 代理):真实波幅是比 close-to-close 更干净的风险代理",
    },
    {
        "family": "vol_shock",
        "sign": "+",
        "tmpl": "(volume / volume.rolling({k}).mean())",
        "mechanism": "高成交量溢价(Gervais):关注度升高带来后续需求",
    },
    {
        "family": "pv_corr",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).corr(volume.pct_change()))",
        "mechanism": "量价同涨=投机性关注驱动定价,随后回落(Alpha191-001 家族)",
    },
    {
        "family": "overnight",
        "sign": "+",
        "tmpl": "((open_ / close.shift(1) - 1).rolling({k}).mean())",
        "mechanism": "隔夜分量持续:情绪/信息客群的需求月月延续(tug-of-war)",
    },
    {
        "family": "near_high",
        "sign": "+",
        "tmpl": "(close / close.rolling({k}).max())",
        "mechanism": "52周高点锚定:近高点则近期表现延续(锚定/欠反应)",
    },
    {
        "family": "max_lottery",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).max())",
        "mechanism": "彩票需求:近端极端单日大涨的票被高估,随后跑输(MAX)",
    },
    {
        "family": "skew",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).skew())",
        "mechanism": "正偏(彩票)票被高估;低/负偏票赚溢价",
    },
    {
        "family": "amihud",
        "sign": "+",
        "tmpl": f"(({_RET}.abs() / (close * volume + 1e-12)).rolling({{k}}).mean())",
        "mechanism": "Amihud 非流动性:每单位成交额价格冲击被补偿",
    },
    {
        "family": "accel",
        "sign": "+",
        "tmpl": "((close / close.shift({k}) - 1) - (close.shift({k}) / close.shift(2 * {k}) - 1))",
        "mechanism": "价格加速度(动量的二阶导):趋势起点先于水平型动量",
    },
    {
        "family": "signed_flow",
        "sign": "+",
        "tmpl": f"((np.sign({_RET}) * volume).rolling({{k}}).sum() / (volume.rolling({{k}}).sum() + 1e-12))",
        "mechanism": "方向签名成交量(OBV 型):净买压预测下期收益",
    },
    {
        "family": "vol_of_range",
        "sign": "-",
        "tmpl": "(((high - low) / close).rolling({k}).std())",
        "mechanism": "振幅不稳定(vol-of-vol 代理):估值不确定被乐观者高估",
    },
]


def _formula(fam: dict[str, Any], k: int) -> str:
    skip = max(1, k // 20) if fam.get("skip") else 0
    body = fam["tmpl"].format(k=k, s=skip)
    return f"{fam['sign']}{body}.rank(axis=1)"


def generate_formulas(
    *, windows: tuple[int, ...] = DEFAULT_WINDOWS, pairwise: bool = False
) -> list[dict[str, Any]]:
    """Enumerate factor specs (``{id, formula, family, mechanism}``), deduped, deterministic.

    ``pairwise=True`` adds rank-average composites of distinct single-window families —
    the "排列组合" that blends two orthogonal mechanisms into one signal.
    """
    specs: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(fid: str, formula: str, family: str, mechanism: str) -> None:
        if formula in seen:
            return
        seen.add(formula)
        specs.append({"id": fid, "formula": formula, "family": family, "mechanism": mechanism})

    for fam in _FAMILIES:
        for k in windows:
            add(f"gen_{fam['family']}_{k}", _formula(fam, k), fam["family"], fam["mechanism"])

    if pairwise:
        # blend two families at a mid window: rank-average is the standard composite.
        mid = windows[len(windows) // 2]
        singles = [(fam, _formula(fam, mid)) for fam in _FAMILIES]
        for i, (fa, ea) in enumerate(singles):
            for fb, eb in singles[i + 1 :]:
                formula = f"(({ea}) + ({eb})).rank(axis=1)"
                add(
                    f"gen_{fa['family']}_x_{fb['family']}_{mid}",
                    formula,
                    f"{fa['family']}+{fb['family']}",
                    f"复合:{fa['family']} 与 {fb['family']} 的 rank 平均(两正交机制融合)",
                )
    return specs
