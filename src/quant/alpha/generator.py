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
    # --- 2026-07-06 expansion: +10 mechanism families (family x window = 50+ new candidates
    # + pairwise composites) ---
    {
        "family": "kurtosis",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).kurt())",
        "mechanism": "肥尾(峰度):高峰度=彩票式尾部,被高估随后跑输(区别于偏度)",
    },
    {
        "family": "downside_vol",
        "sign": "-",
        "tmpl": f"({_RET}.clip(upper=0).rolling({{k}}).std())",
        "mechanism": "下行半波动:只惩罚下跌波动,低下行风险票赚溢价(good-bad vol)",
    },
    {
        "family": "rsv",
        "sign": "-",
        "tmpl": "((close - low.rolling({k}).min()) / (high.rolling({k}).max() - low.rolling({k}).min() + 1e-12))",
        "mechanism": "随机指标 %K(区间位置):近高位=超买,短期反转(Williams %R 家族)",
    },
    {
        "family": "ma_dev",
        "sign": "-",
        "tmpl": "(close / close.rolling({k}).mean() - 1)",
        "mechanism": "偏离均线(MAD):高于均线=拉伸,均值回归(区别于点对点反转)",
    },
    {
        "family": "intraday_ret",
        "sign": "-",
        "tmpl": "((close / open_ - 1).rolling({k}).mean())",
        "mechanism": "日内分量(open→close)反转:流动性需求交易随后回吐(隔夜的镜像腿)",
    },
    {
        "family": "up_days",
        "sign": "+",
        "tmpl": f"(({_RET} > 0).astype(float).rolling({{k}}).mean())",
        "mechanism": "上涨日占比(趋势持续性,非幅度):持续赢家渐进信息欠反应延续(CNTP)",
    },
    {
        "family": "residual_mom",
        "sign": "+",
        "tmpl": f"({_RET}.sub({_RET}.mean(axis=1), axis=0).rolling({{k}}).mean())",
        "mechanism": "市场相对(残差)动量:剥掉大盘分量的个股特异延续,弱化动量崩盘",
    },
    {
        "family": "vol_regime",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).std() / ({_RET}.rolling({{k}} * 3).std() + 1e-12))",
        "mechanism": "波动率体制(短/长波比):波动抬升的票风险上行随后跑输",
    },
    {
        "family": "turnover_cv",
        "sign": "-",
        "tmpl": "(volume.rolling({k}).std() / (volume.rolling({k}).mean() + 1e-12))",
        "mechanism": "成交量变异系数:量能不稳=价格发现差(Kyle λ 宽),高变异票跑输(Aldridge 2026)",
    },
    {
        "family": "money_flow",
        "sign": "+",
        "tmpl": "(((close - close.shift(1)) * volume).rolling({k}).sum() / (volume.rolling({k}).sum() * close + 1e-12))",
        "mechanism": "资金流(价变x量的累计):净买压的方向签名量代理,预测下期",
    },
    # --- 2026-07-07 full expansion: another +19 mechanism families (every OHLCV mechanism
    # we could think of) ---
    {
        "family": "trend_eff",
        "sign": "+",
        "tmpl": "((close - close.shift({k})) / (close.diff().abs().rolling({k}).sum() + 1e-12))",
        "mechanism": "有向效率比(Kaufman ER):净移动/路径长度,干净上行趋势延续",
    },
    {
        "family": "reversal_purge",
        "sign": "+",
        "tmpl": "(close.shift(5) / close.shift({k}) - 1)",
        "mechanism": "跳过近周的纯动量:剔除嵌入的短期反转,提纯动量(DRIF/Gao 2026)",
    },
    {
        "family": "dist_low",
        "sign": "-",
        "tmpl": "(close / (close.rolling({k}).min() + 1e-12))",
        "mechanism": "距滚动低点:远高于低点=拉伸,均值回归(near_high 的镜像)",
    },
    {
        "family": "upside_vol",
        "sign": "+",
        "tmpl": f"({_RET}.clip(lower=0).rolling({{k}}).std())",
        "mechanism": "上行半波动:好波动被正向定价(good-minus-bad vol 的上腿)",
    },
    {
        "family": "semivol_ratio",
        "sign": "+",
        "tmpl": f"({_RET}.clip(lower=0).rolling({{k}}).std() / ({_RET}.clip(upper=0).rolling({{k}}).std() + 1e-12))",
        "mechanism": "上/下半波比:上行占优=健康,负偏(下行占优)被抛售",
    },
    {
        "family": "parkinson_vol",
        "sign": "-",
        "tmpl": "(np.log(high / (low + 1e-12)).pow(2).rolling({k}).mean())",
        "mechanism": "Parkinson 区间波动估计:比 close-to-close 更高效的波动代理=风险",
    },
    {
        "family": "vol_of_vol",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).std().rolling({{k}}).std())",
        "mechanism": "波动的波动:波动本身不稳定=不确定性被高估",
    },
    {
        "family": "idio_vol",
        "sign": "-",
        "tmpl": f"({_RET}.sub({_RET}.mean(axis=1), axis=0).rolling({{k}}).std())",
        "mechanism": "特异波动(市场相对):低 IVOL 异象,高 IVOL 被彩票需求高估",
    },
    {
        "family": "volume_trend",
        "sign": "+",
        "tmpl": "(volume.rolling({k}).mean() / (volume.rolling({k} * 3).mean() + 1e-12))",
        "mechanism": "量能扩张趋势(短/长量比):关注度上升的趋势性版本",
    },
    {
        "family": "size_dv",
        "sign": "-",
        "tmpl": "(np.log1p((close * volume).rolling({k}).mean()))",
        "mechanism": "规模(美元成交额,取负=小盘做多):小盘溢价,OHLCV-only size 代理",
    },
    {
        "family": "vwap_dev",
        "sign": "-",
        "tmpl": "(close / ((((high + low + close) / 3) * volume).rolling({k}).sum() / (volume.rolling({k}).sum() + 1e-12) + 1e-12) - 1)",
        "mechanism": "VWAP 偏离(close vs 量加权典型价):高于 VWAP 回归",
    },
    {
        "family": "upper_shadow",
        "sign": "-",
        "tmpl": "(((high - close) / (high - low + 1e-12)).rolling({k}).mean())",
        "mechanism": "上影线占比:高位被卖压拒绝(冲高回落)预示走弱",
    },
    {
        "family": "bar_position",
        "sign": "+",
        "tmpl": "(((close - low) / (high - low + 1e-12)).rolling({k}).mean())",
        "mechanism": "K 线内收盘位置:收在区间上沿=当日买盘强(区别于 k 日 RSV)",
    },
    {
        "family": "bar_strength",
        "sign": "+",
        "tmpl": "(((close - open_) / (high - low + 1e-12)).rolling({k}).mean())",
        "mechanism": "bar 强度(实体/全幅):净移动穿透当日区间的力度",
    },
    {
        "family": "min_crash",
        "sign": "-",
        "tmpl": f"({_RET}.rolling({{k}}).min())",
        "mechanism": "MIN(近端最差单日,取负=做多崩过的):极端下跌后过度反应反弹",
    },
    {
        "family": "tail_freq",
        "sign": "+",
        "tmpl": f"(({_RET}.abs() > 0.05).astype(float).rolling({{k}}).mean())",
        "mechanism": "尾部事件频率:特异跳跃被补偿(Andersen 2026 tail dispersion)",
    },
    {
        "family": "rsi",
        "sign": "-",
        "tmpl": "(close.diff().clip(lower=0).rolling({k}).mean() / (close.diff().abs().rolling({k}).mean() + 1e-12))",
        "mechanism": "RSI(上涨动量占比):超买回落,短期反转振荡器",
    },
    {
        "family": "cci",
        "sign": "-",
        "tmpl": "(((high + low + close) / 3 - ((high + low + close) / 3).rolling({k}).mean()) / (0.015 * ((high + low + close) / 3).rolling({k}).std() + 1e-12))",
        "mechanism": "CCI(典型价偏离标准化):超买超卖振荡,极值回归",
    },
    {
        "family": "bollinger_z",
        "sign": "-",
        "tmpl": "((close - close.rolling({k}).mean()) / (close.rolling({k}).std() + 1e-12))",
        "mechanism": "布林 z 分(波动标准化的偏离):比 MAD 更抗波动的均值回归",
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
    the "permutations and combinations" that blend two orthogonal mechanisms into one signal.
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
