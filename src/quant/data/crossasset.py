"""fornax 跨资产 panel loaders(raw->panel) —— 把 ~/dataset 里raw-only 的资产类接成
干净、对齐、可喂 pipeline 的 (dates x names) 面板。

覆盖:中国期货(continuous + 期限carry + 持仓龙虎)· 中国期权(ATM IV via BS 反推)·
商品现货 · 全球股票(12 国 npz)· FX · 加密。A股/美股已有 cn_panel / quant.data.raw,不在此。

**读 npz 的那三个(全球股票 / FX / 加密)宇宙是 vendor 的当前在市快照,不是 PIT 名单** ——
退市 / 下架的名字不在 ``pairs.txt`` 里,幸存者偏差随之进入任何横截面结果。逐个 loader 的
docstring 写了各自的实测状态(只有 ``stock_data/us`` 量过),另见 ``NpzMatrixSource``
(qs-5kkj / qs-e1nu.17)。

每个 loader 返回 dict[str, DataFrame],至少含 close;能有的加 volume/oi/carry/iv。
只读 ``$FORNAX_DATASET``(默认 ``~/dataset``,vendor 只读),不写——**fornax-gated**:本机无数据时
loader 抛 FileNotFoundError,只在 fornax(或挂了 ``~/dataset`` 的机器)上跑。A股/美股已有
``cn_panel`` / ``quant.data.raw``,不在此。跑法::

    scripts/fornax 'uv run python -m quant.data.crossasset'   # 六资产自检
"""

from __future__ import annotations

import glob
import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.cn_ashare import cn_archive_root

__all__ = [
    "CN_FUTURES_RECODES",
    "CN_FUTURES_SYNTHETIC_SUFFIXES",
    "cn_futures_continuous",
    "cn_futures_contracts",
    "cn_futures_member_positions",
    "cn_futures_panel",
    "cn_options_iv_panel",
    "commodities_panel",
    "crypto_panel",
    "fx_panel",
    "global_equity_panel",
]


def _npz_panel(path: str, pairs_file: str, ts_file: str) -> pd.DataFrame:
    """通用 npz(coins/tickers x dates 或反)-> (dates x names) close 面板。

    三个 npz loader 的公共缝。``names`` 直接来自 ``pairs_file`` —— 也就是 vendor 的**当前在市
    快照**,不是 PIT 名单;这里保留 NaN 而不前向填充,那是**填充规则,不是覆盖范围**。警示与
    实测见调用方(:func:`global_equity_panel` / :func:`fx_panel` / :func:`crypto_panel`)与
    :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource`(qs-5kkj / qs-e1nu.17)。
    """
    arr = np.load(path, allow_pickle=True)["data"]
    names = [x.strip() for x in Path(pairs_file).read_text().splitlines() if x.strip()]
    ts = np.load(ts_file, allow_pickle=True)
    dates = (
        pd.to_datetime(ts, unit="s", utc=True)
        if np.issubdtype(ts.dtype, np.number)
        else pd.to_datetime(ts, utc=True)
    )
    # 方向自适应:哪个维度 == len(dates) 就当行
    if arr.shape[0] == len(dates):
        df = pd.DataFrame(arr, index=dates, columns=names[: arr.shape[1]])
    else:
        df = pd.DataFrame(arr.T, index=dates, columns=names[: arr.shape[0]])
    return df.sort_index().where(lambda x: x > 0)


# ---------------- 中国期货 ----------------
def _truncate_at_discontinuity(panel: pd.DataFrame, *, max_abs_return: float = 1.0) -> pd.DataFrame:
    """报价改制清洗:单日 |ret|>max_abs_return 的断点前历史置 NaN(只留最后断点后的段)。

    连续合约里 >100% 的单日跳变不是行情,是**计价单位改制**(真实案例:FB 纤维板
    2019-12-03,96.5 → 1412.58,大商所改交易单位)——改制前后是两条不同计价序列,
    直接 pct_change 会产出一根不可能收益、喂坏 data_quality 闸。原则:带单位断点的
    "连续"序列 = 两条序列,只有当前计价制度的段可用。"""
    rets = panel.pct_change(fill_method=None)
    out = panel.copy()
    for col in panel.columns:
        bad = rets.index[rets[col].abs() > max_abs_return]
        if len(bad):
            out.loc[out.index < bad[-1], col] = float("nan")
    return out


def cn_futures_continuous(code: str, *, since: str | None = None) -> pd.Series:
    """单一连续合约的 close(tz-aware UTC),从合约起点(或 ``since``)起,内含 roll+基差/贴水。

    数据层拥有 L0 访问(``~/dataset/cn_futures/continuous/<code>.parquet``,vendor 只读);研究/
    对冲代码调本函数而非直接开 vendor 文件(layer discipline)。``code`` = 主力连续代码,如
    ``IF8888.CCFX``(沪深300,2010-04 起)/ ``IC8888.CCFX``(中证500)/ ``IM8888.CCFX``(中证1000)。
    单位改制断点前的历史置 NaN(见 :func:`_truncate_at_discontinuity`)。本机无数据抛
    ``FileNotFoundError``(fornax-gated)。"""
    fp = f"{cn_archive_root()}/cn_futures/continuous/{code}.parquet"
    if not os.path.exists(fp):
        raise FileNotFoundError(f"continuous futures not found (fornax-only): {fp}")
    s = pd.read_parquet(fp, columns=["date", "close"]).set_index("date")["close"]
    s = s[s > 0]
    idx = pd.to_datetime(s.index)
    s.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    s = s.sort_index()
    if since is not None:
        s = s.loc[s.index >= pd.Timestamp(since, tz="UTC")]
    cleaned = _truncate_at_discontinuity(s.to_frame(code))[code]
    return cleaned.rename(code)


#: jqdata 合约代码里的**非合约**后缀:8888 = 主力拼接(换月跳空当收益)、9999 = 指数、0000 = 次主力。
#: 它们同时躺在 ``continuous/`` 和 ``daily/`` 里(podT 实测 190 份)—— 逐合约读取必须剔除(podR run 1
#: 就因 glob 吃进 IC9999 而作废)。
CN_FUTURES_SYNTHETIC_SUFFIXES = ("8888", "9999", "0000")

#: 交易所对**同一标的**的改码(旧品种 -> 新品种)。期限结构/carry 必须沿 lineage 串起来,否则
#: 甲醇、菜油、强麦、普麦、早籼稻、动力煤会丢掉改码前的历史(podT trap 6)。
CN_FUTURES_RECODES: dict[str, str] = {
    "ME": "MA",  # ZCE 甲醇
    "TC": "ZC",  # ZCE 动力煤
    "WS": "WH",  # ZCE 强麦
    "WT": "PM",  # ZCE 硬麦 -> 普麦
    "ER": "RI",  # ZCE 早籼稻
    "RO": "OI",  # ZCE 菜籽油
}

_CN_FUT_CODE = re.compile(r"^([A-Za-z]+)(\d{3,4})\.([A-Z]+)$")
_CN_FUT_COLUMNS = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "money",
    "open_interest",
    "high_limit",
    "low_limit",
    "pre_close",
)


def _cn_fut_parse(code: str) -> tuple[str, str] | None:
    """``CU0805.XSGE`` -> ``("CU", "XSGE")``;vendor 拼接/指数序列 -> ``None``。"""
    m = _CN_FUT_CODE.match(code)
    if m is None or m.group(2) in CN_FUTURES_SYNTHETIC_SUFFIXES:
        return None
    return m.group(1).upper(), m.group(3)


def cn_futures_contracts(
    varieties: Iterable[str] | None = None,
    *,
    include_financial: bool = False,
) -> pd.DataFrame:
    """**逐合约**日线(``cn_futures/daily/<CODE>.parquet``),2005-01-04 起,长表。

    期限结构 / carry / 换月研究的唯一入口 —— 不要再从 ``8888`` 主力拼接或手写 glob 推曲线。
    返回列:``date``(UTC)、``code``、``variety``、``lineage``(改码已串,见
    :data:`CN_FUTURES_RECODES`)、``exch``、``expiry``(meta 最后交易日,缺则 NaT)、
    OHLCV + ``money`` / ``open_interest`` / ``high_limit`` / ``low_limit`` / ``pre_close``,
    以及 ``settle``。档案语义(podT,qs-2ytu.6 实测)在这里一次处理掉:

    * **NaN 填充**:每个文件都被补到 2005-01-04 → 冻结日的完整日历;只保留 ``close`` 非空的行。
    * **无 settle 列**:jqdata 期货的 ``pre_close`` 是**前结算价**,所以
      ``settle(t) = pre_close(t+1)``(同一合约的下一交易行);合约最后一天为 NaN。
    * **零成交行不是价格**:``volume == 0`` 的行 OHLC 是占位(``open=high=low=前结算``)——
      本函数**保留**它们(持仓量/结算仍有意义),用曲线的调用方须自行 mask
      ``volume > 0 & open_interest > 0``。
    * **2016 前涨跌停字段脏**(ZCE 占位 1.07e9、SHFE 带宽不以 pre_close 为中心)——原样返回,
      判锁死的调用方应按 ``pre_close`` 重建带宽。
    * 8888/9999/0000 序列一律剔除;``include_financial=False`` 时剔除中金所(CCFX)。

    ``varieties``:只读这些品种代码(按**原始**代码或 lineage 都可,如 ``{"MA"}`` 会带上 ``ME``)。
    fornax-gated:本机无档案抛 ``FileNotFoundError``。
    """
    root = cn_archive_root() / "cn_futures"
    daily = root / "daily"
    if not daily.exists():
        raise FileNotFoundError(f"per-contract futures not found (fornax-only): {daily}")
    wanted = None if varieties is None else {str(v).upper() for v in varieties}
    expiry = pd.Series(dtype="datetime64[ns]")
    meta_fp = root / "meta" / "securities.parquet"
    if meta_fp.exists():
        meta = pd.read_parquet(meta_fp)
        if {"code", "end_date"}.issubset(meta.columns):
            expiry = pd.Series(
                pd.to_datetime(meta["end_date"], errors="coerce").to_numpy(),
                index=meta["code"].astype(str).to_numpy(),
            )
            expiry = expiry[~expiry.index.duplicated(keep="last")]
    frames: list[pd.DataFrame] = []
    for fp in sorted(daily.glob("*.parquet")):
        code = fp.name.removesuffix(".parquet")
        parsed = _cn_fut_parse(code)
        if parsed is None:
            continue
        var, exch = parsed
        if exch == "CCFX" and not include_financial:
            continue
        lineage = CN_FUTURES_RECODES.get(var, var)
        if wanted is not None and var not in wanted and lineage not in wanted:
            continue
        d = pd.read_parquet(fp)
        if d.empty or "close" not in d.columns or "date" not in d.columns:
            continue
        d = d.loc[d["close"].notna()]
        if d.empty:
            continue
        out = pd.DataFrame({"date": pd.to_datetime(d["date"], utc=True)})
        for col in _CN_FUT_COLUMNS:
            out[col] = (
                pd.to_numeric(d[col], errors="coerce").to_numpy() if col in d.columns else np.nan
            )
        out = out.sort_values("date").drop_duplicates("date", keep="last")
        out["settle"] = out["pre_close"].shift(-1)
        out.insert(1, "code", code)
        out.insert(2, "variety", var)
        out.insert(3, "lineage", lineage)
        out.insert(4, "exch", exch)
        exp = expiry.get(code, pd.NaT)
        out.insert(5, "expiry", pd.Timestamp(exp) if pd.notna(exp) else pd.NaT)
        frames.append(out)
    if not frames:
        return pd.DataFrame(
            columns=[
                "date",
                "code",
                "variety",
                "lineage",
                "exch",
                "expiry",
                *_CN_FUT_COLUMNS,
                "settle",
            ]
        )
    return pd.concat(frames, ignore_index=True)


def cn_futures_panel(*, min_hist: int = 500, since: str | None = None) -> dict[str, pd.DataFrame]:
    """连续合约:front(主力 8888)close/volume/oi + 期限 carry((指数9999 - 主力)/主力)。

    ``since=None``(默认)= 档案全长,2005-01-04 起。此前默认 ``"2016-01-01"`` 让读者把
    档案误读成「2016→2026, 10.5y」(qs-2ytu.2 因此被错判一次准入);要复现旧窗口请显式传。
    8888 是**拼接**序列,换月跳空进收益 —— 期限结构/carry 研究用 :func:`cn_futures_contracts`。
    """
    root = f"{cn_archive_root()}/cn_futures/continuous"
    fronts, vols, ois, idxs = {}, {}, {}, {}
    for f in sorted(glob.glob(f"{root}/*8888*.parquet")):
        prod = os.path.basename(f).split("8888")[0]
        d = pd.read_parquet(f, columns=["date", "close", "volume", "open_interest"])
        d["date"] = pd.to_datetime(d["date"], utc=True)
        d = d.set_index("date")
        if d["close"].notna().sum() > min_hist and d["volume"].tail(250).mean() > 1000:
            fronts[prod], vols[prod], ois[prod] = d["close"], d["volume"], d["open_interest"]
    for f in sorted(glob.glob(f"{root}/*9999*.parquet")):
        prod = os.path.basename(f).split("9999")[0]
        if prod in fronts:
            d = pd.read_parquet(f, columns=["date", "close"])
            d["date"] = pd.to_datetime(d["date"], utc=True)
            idxs[prod] = d.set_index("date")["close"]
    close = pd.DataFrame(fronts).sort_index()
    n_full = len(close)  # coverage floor is measured on the full archive, window or not
    if since is not None:
        close = close.loc[close.index >= pd.Timestamp(since, tz="UTC")]
    close = close.dropna(thresh=int(0.3 * n_full), axis=1)
    close = _truncate_at_discontinuity(close)

    def g(src: dict[str, pd.Series]) -> pd.DataFrame:
        return pd.DataFrame(src).reindex(index=close.index, columns=close.columns)

    idxp = g(idxs)
    valid = close.notna()
    return {
        "close": close,
        "volume": g(vols).where(valid),
        "open_interest": g(ois).where(valid),
        # contango>0(指数/远端均价高于主力);经典 carry 溢价 = 做多负值(backwardation)
        "carry": ((idxp - close) / close).where(valid),
    }


def cn_futures_member_positions(*, since: str | None = None) -> pd.DataFrame:
    """交易所每日公布的**会员持仓排名**聚成 (date x 品种) 的净持仓占比。

    每个品种每日:``(上榜会员多头持仓 - 上榜会员空头持仓) / 上榜会员总持仓`` ∈ 大致 [-1, 1]。
    只用两张**带方向**的排名表(持买单量 / 持卖单量);成交量排名不含方向,计入会把净额稀释成噪音。

    这一层此前没有 loader,研究脚本只能直接 glob ``~/dataset``——而那正是
    ``tests/data/test_layer_discipline`` 禁止的事。加在这里而不是给脚本开白名单,是因为
    ``member_rank`` 是一条**真实数据层**(21.5 年、每年 200 万行),不是某个实验的私有读法。
    """
    frames: list[pd.DataFrame] = []
    for f in sorted(glob.glob(f"{cn_archive_root()}/cn_futures/member_rank/*.parquet")):
        d = pd.read_parquet(f, columns=["day", "underlying_code", "rank_type", "indicator"])
        d = d[d["rank_type"].isin(("持买单量排名", "持卖单量排名"))]
        if d.empty:
            continue
        d["signed"] = np.where(d["rank_type"] == "持买单量排名", d["indicator"], -d["indicator"])
        frames.append(
            d.groupby(["day", "underlying_code"])
            .agg(net=("signed", "sum"), gross=("indicator", "sum"))
            .reset_index()
        )
    if not frames:
        return pd.DataFrame()
    rows = pd.concat(frames, ignore_index=True)
    rows["ratio"] = rows["net"] / rows["gross"].replace(0.0, np.nan)
    wide = rows.pivot_table(index="day", columns="underlying_code", values="ratio")
    wide.index = pd.to_datetime(wide.index, utc=True)
    wide = wide.sort_index()
    if since is not None:
        wide = wide.loc[wide.index >= pd.Timestamp(since, tz="UTC")]
    return wide


# ---------------- 中国期权(ATM IV via BS 反推) ----------------
def cn_options_iv_panel(*, r: float = 0.02, recent_days: int = 750) -> dict[str, pd.DataFrame]:
    """按标的的 ATM 隐含波动率(快速版):只取最近 recent_days、每个 (date,标的) 最 ATM 的一张合约,
    用向量化 Newton(4 步)从收盘价反推 BS IV,聚成 (date x 标的)。逐合约 brentq 太慢,弃用。"""
    from scipy.stats import norm

    daily = pd.concat(
        [
            pd.read_parquet(f, columns=["code", "date", "close", "exchange_code"])
            for f in sorted(glob.glob(f"{cn_archive_root()}/cn_options/daily/*.parquet"))
        ],
        ignore_index=True,
    )
    greeks = pd.concat(
        [
            pd.read_parquet(f, columns=["code", "date", "delta"])
            for f in sorted(glob.glob(f"{cn_archive_root()}/cn_options/greeks/*.parquet"))
        ],
        ignore_index=True,
    )
    info = pd.read_parquet(f"{cn_archive_root()}/cn_options/contract_info.parquet")
    cols = set(info.columns)
    kcol = next((c for c in ("strike_price", "exercise_price", "strike") if c in cols), None)
    tcol = next((c for c in ("expire_date", "last_trade_date", "maturity_date") if c in cols), None)
    if not (kcol and tcol):
        return {"iv": pd.DataFrame()}
    m = daily.merge(greeks, on=["code", "date"], how="inner").merge(
        info[["code", kcol, tcol]], on="code", how="inner"
    )
    m["date"] = pd.to_datetime(m["date"], utc=True)
    m[tcol] = pd.to_datetime(m[tcol], utc=True)
    m = m[m["date"] >= m["date"].max() - pd.Timedelta(days=recent_days)]
    m["T"] = (m[tcol] - m["date"]).dt.days / 365.0
    m = m[(m["T"] > 0.02) & (m["close"] > 0) & m["delta"].notna()]
    # 每个 (date, 标的) 取最 ATM 一张(|delta-0.5| 最小)
    m["atm"] = (m["delta"].abs() - 0.5).abs()
    m = m.sort_values("atm").groupby(["date", "exchange_code"], as_index=False).first()
    # 向量化 Newton 反推 IV(S≈K 的 ATM 近似)
    S = m[kcol].to_numpy(float)  # noqa: N806  Black-Scholes 记号
    K = S  # noqa: N806
    T = m["T"].to_numpy(float)  # noqa: N806
    C = m["close"].to_numpy(float)  # noqa: N806
    sig = np.full(len(m), 0.3)
    for _ in range(6):
        d1 = (np.log(S / K) + (r + sig**2 / 2) * T) / (sig * np.sqrt(T))
        d2 = d1 - sig * np.sqrt(T)
        price = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
        vega = S * norm.pdf(d1) * np.sqrt(T)
        sig = np.clip(sig - (price - C) / np.where(vega > 1e-8, vega, 1e-8), 1e-3, 5.0)
    m["iv"] = sig
    iv = m.pivot_table(
        index="date", columns="exchange_code", values="iv", aggfunc="median"
    ).sort_index()
    return {"iv": iv}


# ---------------- 商品现货 ----------------
def commodities_panel() -> dict[str, pd.DataFrame]:
    """多品种商品价(每文件单值序列 value)-> (date x 品种) close。"""
    cols = {}
    for f in sorted(glob.glob(f"{cn_archive_root()}/commodities/*.parquet")):
        name = os.path.basename(f).replace(".parquet", "")
        d = pd.read_parquet(f)
        vc = "value" if "value" in d.columns else d.columns[-1]
        idx = pd.to_datetime(d.index if d.index.name else d.iloc[:, 0], utc=True, errors="coerce")
        cols[name] = pd.Series(d[vc].to_numpy(), index=idx)
    close = pd.DataFrame(cols).sort_index()
    return {"close": close.where(close > 0)}


# ---------------- 全球股票 ----------------
def global_equity_panel(country: str = "us") -> dict[str, pd.DataFrame]:
    """stock_data/<country> npz -> (date x ticker) close/volume。

    **宇宙是当前在市快照(currently-listed snapshot),不是 PIT 名单。** ``pairs.txt`` 是 vendor
    今日在市 ticker 列表向前回填,退市的名字根本不在矩阵里,幸存者偏差(survivor-biased)极重。
    2026-08-02 实测 ``stock_data/us``(51 687 ticker x 16 778 日,1962→2026):在有 ≥250 观测的
    46 657 只里,末次观测年份只有 6 个取值且全部 ≥2021 —— 64 年零退市;ENRN / LEH / WCOM /
    TWTR / ATVI / SIVB / FRC 一只都不在。11 个非美目录出自同一条 vendor 管线,但**未实测** ——
    没量过不等于干净。

    :func:`_npz_panel` 保留 NaN 而不前向填充,这很容易被读成「退市的名字在里面」——**填充规则
    不是覆盖范围**,它不说明哪些 ticker 进了快照。偏差方向是让结果变好看 ⇒ 站在一个**已经为负**
    的判决背后是安全的(甚至更死),站在一个**为正**的横截面选股判决背后不可采信;对冲腿、机制
    原型、管道测试可用。

    完整实测与用途边界见 :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource`(读同一批
    npz 的另一条路),契约 ``config/data_contracts/global_equity.yaml``(``pit: false``);
    票 qs-5kkj / qs-e1nu.17。
    """
    base = f"{cn_archive_root()}/stock_data/{country}"
    out = {}
    for field, fn in [("close", "adjusted_close.npz"), ("volume", "volume.npz")]:
        p = f"{base}/{fn}"
        if os.path.exists(p):
            out[field] = _npz_panel(p, f"{base}/pairs.txt", f"{base}/timestamps.npy")
    return out


# ---------------- FX / 加密 ----------------
def fx_panel() -> dict[str, pd.DataFrame]:
    """fx_data npz -> (date x pair) close。

    **宇宙是当前在市快照(currently-listed snapshot),不是 PIT 名单。** ``pairs.txt`` 是 vendor
    今日在报价的货币对列表向前回填 —— 与 qs-5kkj 在 ``stock_data/us`` 上实测出幸存者偏差
    (survivor-biased)的是同一套 npz 构造(pairs.txt + timestamps.npy + 矩阵)。

    但 ``fx_data`` 本身**未实测**,而且货币对宇宙不是股票退市宇宙:货币对是因改制 / 换锚 / 欧元
    legacy 退役而离场,不是因破产,所以效应的**大小甚至方向都未知**。契约的 ``pit: false`` 记录
    的是「PIT 这个主张没有证据」,**不是**「偏差已被量化」——别把这里的谨慎当成一次实测引用。

    见 :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource`(读同一批 npz 的另一条路)与
    ``config/data_contracts/fx_rates.yaml``;票 qs-5kkj / qs-e1nu.17。
    """
    b = f"{cn_archive_root()}/fx_data"
    return {"close": _npz_panel(f"{b}/close.npz", f"{b}/pairs.txt", f"{b}/timestamps.npy")}


def crypto_panel(*, top: int = 150, since: str = "2019-01-01") -> dict[str, pd.DataFrame]:
    """crypto_data npz -> (date x coin) close,按成交额取 top-N 并剔除数据故障。

    **宇宙是当前在市快照(currently-listed snapshot),不是 PIT 名单。** ``pairs.txt`` 是 vendor
    今日在交易的交易对列表向前回填 —— 与 qs-5kkj 在 ``stock_data/us`` 上实测出幸存者偏差
    (survivor-biased)的是同一套 npz 构造(pairs.txt + timestamps.npy + 矩阵)。``crypto_data``
    本身**未实测**;契约的 ``pit: false`` 记录的是「PIT 这个主张没有证据」,不是「偏差已被量化」。

    这里有**两层**不同的收缩,别混:``top`` / ``since`` / 故障过滤是本函数**故意**做的横截面裁剪
    (可复现、可调参);快照宇宙是**上游 vendor 已经做掉**的裁剪,调什么参数都找不回来。死掉的
    币和下架的交易对正是快照最会丢的那一群,而加密的下架率很高 ⇒ 任何**正**的横截面结果在换成
    含下架的宇宙重跑之前都算未证实。

    见 :class:`~quant.data.sources.npz_matrix_src.NpzMatrixSource`(读同一批 npz 的另一条路)与
    ``config/data_contracts/crypto_prices.yaml``;票 qs-5kkj / qs-e1nu.17。
    """
    b = f"{cn_archive_root()}/crypto_data"
    cl = _npz_panel(f"{b}/adjusted_close.npz", f"{b}/pairs.txt", f"{b}/timestamps.npy")
    vl = _npz_panel(f"{b}/volume.npz", f"{b}/pairs.txt", f"{b}/timestamps.npy").reindex_like(cl)
    cl = cl.loc[cl.index >= since]
    dv = (cl * vl).tail(250).mean().sort_values(ascending=False)
    keep = [c for c in dv.head(top).index if cl[c].notna().sum() > 400]
    cl = cl[keep]
    bad = (cl.pct_change(fill_method=None).abs() > 3.0).any(axis=0)  # 去数据故障
    cl = cl.loc[:, ~bad]
    return {"close": cl[cl.notna().sum(axis=1) >= 30]}


LOADERS: dict[str, Callable[[], dict[str, pd.DataFrame]]] = {
    "中国期货": cn_futures_panel,
    "中国期权IV": cn_options_iv_panel,
    "商品现货": commodities_panel,
    "全球股票US": lambda: global_equity_panel("us"),
    "FX外汇": fx_panel,
    "加密": crypto_panel,
}


def self_check() -> None:
    """六资产 loader 自检(须在 fornax / 有 ~/dataset 的机器上跑)。"""
    print("=== fornax 跨资产 panel loaders 自检 ===")
    for name, fn in LOADERS.items():
        try:
            d = fn()
            close = d.get("close", d.get("iv", pd.DataFrame()))
            extra = ",".join(k for k in d if k not in ("close",))
            rng = f"{close.index[0].date()}~{close.index[-1].date()}" if len(close) else "空"
            print(
                f"  ✓ {name:12s} {close.shape[1]:4d} names x {len(close):5d} days  {rng}  字段: close,{extra}"
            )
        except Exception as e:
            print(f"  ✗ {name:12s} FAIL: {type(e).__name__}: {str(e)[:80]}")


if __name__ == "__main__":
    self_check()
