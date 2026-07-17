# Polymarket Phase 0 + Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 接入 Polymarket 事件市场数据族——Phase 0 出三个预注册研究判决,Phase 1 落地 A 档数据层(api/source/fees/archiver/lake/panel + 事件评估模块)。

**Architecture:** 新市场前缀 `polymarket.binary.<slug>`,新包 `quant.data.polymarket/`(镜像 `quant.data.macro/` 族结构),评估双轨(路径策略走现有 `run_experiment`,终端策略走新 `quant.experiment.events`)。设计决策 D1–D7 见 spec `docs/superpowers/specs/2026-07-09-polymarket-event-market-design.md`。

**Tech Stack:** requests + pandas(零新依赖);测试用 `tests/fixtures/polymarket/` 已录制的真实报文(2026-07-09),零网络。

## Global Constraints

- mypy strict(`disallow_untyped_defs`)——所有公开函数全注解;`uv run ruff check .` + `uv run ruff format .` 保持绿。
- 测试永不打网络(mock `requests.get`,fixture 是真实录制报文)。
- L0 路径只许 `quant.data` 层触碰(`tests/data/test_layer_discipline.py` AST 扫描)。
- bars 契约:`[ts, open, high, low, close, volume]`,tz-aware UTC,升序去重;Polymarket close ∈ [0,1](YES 概率),volume=0.0(端点无逐日量,docstring 声明)。
- 费率是数据不是代码:全部进 `config/markets/polymarket_binary.yaml`。
- 每个任务:失败测试 → 亲眼看红 → 最小实现 → 看绿 → commit。

**取数契约(2026-07-09 一手实测,勿凭记忆改)**:resolved 市场 `prices-history` 只认 `interval=max`(`startTs/endTs` 返回空);active 市场 `startTs/endTs` + 任意 fidelity 可用。fixture:`markets_resolved.json`(4 行,含 Trump 2024,`outcomePrices=["1","0"]`)、`markets_active.json`(4 行世界杯,`feeType="sports_fees_v2"`)、`prices_history_resolved_12h.json`(614 点)、`prices_history_active_1h.json`(169 点)。

---

### Task 1: Gamma/CLOB API 客户端 `quant.data.polymarket.api`

**Files:**
- Create: `src/quant/data/polymarket/__init__.py`
- Create: `src/quant/data/polymarket/api.py`
- Test: `tests/data/test_polymarket_api.py`

**Interfaces:**
- Produces: `parse_markets(rows: list[dict]) -> pd.DataFrame`(列 = `MARKET_COLS`)、`fetch_markets(*, closed: bool | None, limit: int = 500, max_pages: int = 400, timeout: float = 30.0) -> pd.DataFrame`、`fetch_price_history(token_id: str, *, resolved: bool, fidelity_minutes: int = 720, start: datetime | None = None, end: datetime | None = None, timeout: float = 30.0) -> pd.DataFrame`(列 `[ts, price]`)、`fetch_market_by_slug(slug: str, timeout: float = 30.0) -> pd.Series | None`
- `MARKET_COLS = ["slug", "condition_id", "token_id_yes", "token_id_no", "question", "fee_type", "end_date", "closed", "outcome_yes", "volume", "liquidity", "description"]`

- [ ] **Step 1: 写失败测试**

```python
"""Polymarket Gamma/CLOB api 解析契约。fixture 是 2026-07-09 录制的真实报文,零网络。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd

from quant.data.polymarket.api import (
    MARKET_COLS,
    fetch_markets,
    fetch_price_history,
    parse_markets,
)

FIXTURES = Path(__file__).parent / "fixtures" / "polymarket"


def _recorded(name: str) -> list | dict:  # type: ignore[type-arg]
    return json.loads((FIXTURES / f"{name}.json").read_text())


def test_parse_markets_resolved_fixture() -> None:
    df = parse_markets(_recorded("markets_resolved"))
    assert list(df.columns) == MARKET_COLS
    assert len(df) == 4
    trump = df[df["slug"] == "will-donald-trump-win-the-2024-us-presidential-election"].iloc[0]
    assert trump["closed"]
    assert trump["outcome_yes"] == 1.0
    assert trump["token_id_yes"].startswith("21742633143463906290569")
    assert str(trump["end_date"].tz) == "UTC"


def test_parse_markets_active_fixture_has_fee_type_and_nan_outcome() -> None:
    df = parse_markets(_recorded("markets_active"))
    assert (df["fee_type"] == "sports_fees_v2").all()
    assert df["outcome_yes"].isna().all()  # 未结算,outcome 未知
    assert not df["closed"].any()


def test_parse_markets_skips_rows_without_tokens() -> None:
    rows = _recorded("markets_resolved")
    rows[0] = {**rows[0], "clobTokenIds": None}
    assert len(parse_markets(rows)) == 3


def _resp(payload: object) -> Mock:
    m = Mock()
    m.status_code = 200
    m.json.return_value = payload
    return m


def test_fetch_markets_paginates_until_short_page() -> None:
    page1 = _recorded("markets_resolved")  # 4 行
    page2 = _recorded("markets_resolved")[:1]  # 短页 → 停
    with patch(
        "quant.data.polymarket.api.requests.get", side_effect=[_resp(page1), _resp(page2)]
    ) as g:
        df = fetch_markets(closed=True, limit=4)
    assert len(df) == 5
    assert g.call_count == 2
    assert g.call_args_list[1].kwargs["params"]["offset"] == 4


def test_fetch_price_history_resolved_uses_interval_max() -> None:
    with patch(
        "quant.data.polymarket.api.requests.get",
        return_value=_resp(_recorded("prices_history_resolved_12h")),
    ) as g:
        df = fetch_price_history("tok", resolved=True, fidelity_minutes=720)
    assert g.call_args.kwargs["params"]["interval"] == "max"
    assert "startTs" not in g.call_args.kwargs["params"]  # resolved+startTs 返回空,实测契约
    assert list(df.columns) == ["ts", "price"]
    assert len(df) == 614
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing
    assert df["price"].between(0, 1).all()
```

- [ ] **Step 2: 跑测试确认红**

Run: `uv run pytest tests/data/test_polymarket_api.py -v`
Expected: FAIL — `ModuleNotFoundError: quant.data.polymarket`

- [ ] **Step 3: 最小实现**

`src/quant/data/polymarket/__init__.py`:

```python
"""Polymarket 事件市场数据族 — Gamma/CLOB api、DataSource、fees、L0 lake、事件面板。

Spec: docs/superpowers/specs/2026-07-09-polymarket-event-market-design.md"""
```

`src/quant/data/polymarket/api.py`:

```python
"""Gamma / CLOB HTTP 客户端 — 本包唯一直接访问 Polymarket 端点的模块。

取数契约(2026-07-09 一手实测): resolved 市场 /prices-history 只认 interval=max
(startTs/endTs 对 resolved 返回空 history); active 市场 startTs/endTs + 细 fidelity 可用。
细粒度历史不可回填 → 前向归档归 scripts/polymarket_archive.py。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"

MARKET_COLS = [
    "slug",
    "condition_id",
    "token_id_yes",
    "token_id_no",
    "question",
    "fee_type",
    "end_date",
    "closed",
    "outcome_yes",
    "volume",
    "liquidity",
    "description",
]


def parse_markets(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Gamma /markets 报文 → 一行一个二元市场;缺 token 的行跳过(未上 CLOB)。"""
    out: list[dict[str, Any]] = []
    for m in rows:
        raw_tokens = m.get("clobTokenIds")
        if not raw_tokens:
            continue
        tokens = json.loads(raw_tokens) if isinstance(raw_tokens, str) else raw_tokens
        if not tokens or len(tokens) < 2:
            continue
        closed = bool(m.get("closed"))
        outcome = float("nan")
        raw_prices = m.get("outcomePrices")
        if closed and raw_prices:
            prices = json.loads(raw_prices) if isinstance(raw_prices, str) else raw_prices
            outcome = float(prices[0])
        out.append(
            {
                "slug": m.get("slug", ""),
                "condition_id": m.get("conditionId", ""),
                "token_id_yes": str(tokens[0]),
                "token_id_no": str(tokens[1]),
                "question": m.get("question", ""),
                "fee_type": m.get("feeType") or "",
                "end_date": pd.to_datetime(m.get("endDate"), utc=True),
                "closed": closed,
                "outcome_yes": outcome,
                "volume": pd.to_numeric(m.get("volumeNum"), errors="coerce"),
                "liquidity": pd.to_numeric(m.get("liquidityNum"), errors="coerce"),
                "description": m.get("description", ""),
            }
        )
    return pd.DataFrame(out, columns=MARKET_COLS)


def fetch_markets(
    *,
    closed: bool | None = None,
    limit: int = 500,
    max_pages: int = 400,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """分页拉 Gamma /markets;短页即停。closed=None 拉全部。"""
    frames: list[pd.DataFrame] = []
    for page in range(max_pages):
        params: dict[str, Any] = {"limit": limit, "offset": page * limit}
        if closed is not None:
            params["closed"] = str(closed).lower()
        resp = requests.get(f"{GAMMA_BASE}/markets", params=params, timeout=timeout)
        resp.raise_for_status()
        rows: list[dict[str, Any]] = resp.json()
        frames.append(parse_markets(rows))
        if len(rows) < limit:
            break
    else:
        logger.warning("fetch_markets hit max_pages={} — universe truncated", max_pages)
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=MARKET_COLS)
    return df.drop_duplicates(subset=["condition_id"]).reset_index(drop=True)


def fetch_market_by_slug(slug: str, timeout: float = 30.0) -> pd.Series | None:
    resp = requests.get(f"{GAMMA_BASE}/markets", params={"slug": slug}, timeout=timeout)
    resp.raise_for_status()
    df = parse_markets(resp.json())
    return None if df.empty else df.iloc[0]


def fetch_price_history(
    token_id: str,
    *,
    resolved: bool,
    fidelity_minutes: int = 720,
    start: datetime | None = None,
    end: datetime | None = None,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """CLOB /prices-history → [ts, price]。resolved 走 interval=max(实测唯一可用形态)。"""
    params: dict[str, Any] = {"market": token_id, "fidelity": fidelity_minutes}
    if resolved:
        params["interval"] = "max"
    else:
        if start is not None:
            params["startTs"] = int(start.timestamp())
        if end is not None:
            params["endTs"] = int(end.timestamp())
        if "startTs" not in params:
            params["interval"] = "max"
    resp = requests.get(f"{CLOB_BASE}/prices-history", params=params, timeout=timeout)
    resp.raise_for_status()
    hist: list[dict[str, float]] = resp.json().get("history", [])
    if not hist:
        return pd.DataFrame(columns=["ts", "price"])
    df = pd.DataFrame(hist).rename(columns={"t": "ts", "p": "price"})
    df["ts"] = pd.to_datetime(df["ts"], unit="s", utc=True)
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    return (
        df.dropna(subset=["price"])
        .drop_duplicates(subset=["ts"])
        .sort_values("ts")
        .reset_index(drop=True)[["ts", "price"]]
    )
```

- [ ] **Step 4: 跑测试确认绿**

Run: `uv run pytest tests/data/test_polymarket_api.py -v`
Expected: 6 PASS

- [ ] **Step 5: 关卡 + commit**

```bash
uv run ruff format src/quant/data/polymarket tests/data/test_polymarket_api.py && uv run ruff check . && uv run mypy src
git add src/quant/data/polymarket tests/data/test_polymarket_api.py tests/fixtures/polymarket
git commit -m "feat(data): polymarket gamma/clob api 客户端(录制报文契约,resolved=interval-max 实测取数形态)"
```

---

### Task 2: 事件评估模块 `quant.experiment.events`

**Files:**
- Create: `src/quant/experiment/events.py`
- Test: `tests/experiment/test_experiment_events.py`

**Interfaces:**
- Produces: `brier_score(price: pd.Series, outcome: pd.Series) -> float`、`calibration_table(price: pd.Series, outcome: pd.Series, bins: int = 10) -> pd.DataFrame`(列 `[bin_left, bin_right, n, implied_mean, realized_rate]`)、`event_pnl(entry_price: pd.Series, outcome: pd.Series, fee_bps: float | pd.Series = 0.0) -> pd.Series`(每 $1 本金买 YES 持有到结算的费后收益)、`kelly_fraction(prob: float, price: float) -> float`
- Consumes: 无(纯函数,合成数据可测)

- [ ] **Step 1: 写失败测试**

```python
"""事件市场评估纯函数 — 校准/Brier/单事件费后 P&L/Kelly。全合成数据,零网络。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.events import brier_score, calibration_table, event_pnl, kelly_fraction


def test_brier_perfect_forecast_is_zero_coin_flip_quarter() -> None:
    outcome = pd.Series([1.0, 0.0, 1.0, 0.0])
    assert brier_score(outcome, outcome) == 0.0
    assert brier_score(pd.Series([0.5] * 4), outcome) == pytest.approx(0.25)


def test_calibration_table_recovers_synthetic_bias() -> None:
    # 构造:价格 0.1 的事件实际发生率 0.2(longshot 被低估的合成世界),价格 0.9 → 0.8
    rng = np.random.default_rng(7)
    price = pd.Series([0.1] * 500 + [0.9] * 500)
    outcome = pd.Series(
        np.concatenate([rng.binomial(1, 0.2, 500), rng.binomial(1, 0.8, 500)]).astype(float)
    )
    tab = calibration_table(price, outcome, bins=10)
    assert list(tab.columns) == ["bin_left", "bin_right", "n", "implied_mean", "realized_rate"]
    low = tab[tab["bin_left"] == 0.1].iloc[0]
    assert low["n"] == 500
    assert low["realized_rate"] == pytest.approx(0.2, abs=0.05)


def test_event_pnl_win_lose_and_fee() -> None:
    entry = pd.Series([0.5, 0.5, 0.25])
    outcome = pd.Series([1.0, 0.0, 1.0])
    gross = event_pnl(entry, outcome)
    assert gross.tolist() == pytest.approx([1.0, -1.0, 3.0])  # (1-c)/c 或 -1
    net = event_pnl(entry, outcome, fee_bps=75.0)
    assert net.tolist() == pytest.approx([0.9925, -1.0075, 2.9925])


def test_kelly_fraction_edges() -> None:
    assert kelly_fraction(0.5, 0.5) == 0.0  # 无 edge 不下注
    assert kelly_fraction(1.0, 0.5) == 1.0  # 确定事件全仓
    assert kelly_fraction(0.6, 0.5) == pytest.approx(0.2)
    with pytest.raises(ValueError):
        kelly_fraction(0.5, 1.0)
```

- [ ] **Step 2: 跑测试确认红**

Run: `uv run pytest tests/experiment/test_experiment_events.py -v`
Expected: FAIL — `ModuleNotFoundError` / `ImportError: events`

- [ ] **Step 3: 最小实现**

```python
"""事件(终端结算)策略的评估原语 — 博彩数学,不是资产定价数学。

价格=隐含概率的市场里,评估单位是"事件"而非"资产时序":校准曲线/Brier 衡量市场
定价质量(与我们模型的分歧=edge 候选),event_pnl 是持有到结算的费后单事件收益,
kelly_fraction 给二元 payoff 下的仓位。路径类策略照走 run_experiment,不进这里。"""

from __future__ import annotations

import numpy as np
import pandas as pd


def brier_score(price: pd.Series, outcome: pd.Series) -> float:
    """均方概率误差;完美预报=0,50/50 盲猜=0.25。"""
    return float(((price - outcome) ** 2).mean())


def calibration_table(price: pd.Series, outcome: pd.Series, bins: int = 10) -> pd.DataFrame:
    """按价格分桶的 隐含概率 vs 实际发生率;favorite-longshot bias 直接读表。"""
    edges = np.linspace(0.0, 1.0, bins + 1)
    idx = pd.cut(price, edges, include_lowest=True, right=False)
    grouped = pd.DataFrame({"price": price, "outcome": outcome, "bin": idx}).groupby(
        "bin", observed=True
    )
    tab = grouped.agg(n=("outcome", "size"), implied_mean=("price", "mean"),
                      realized_rate=("outcome", "mean")).reset_index()
    tab["bin_left"] = tab["bin"].map(lambda iv: float(iv.left)).astype(float)
    tab["bin_right"] = tab["bin"].map(lambda iv: float(iv.right)).astype(float)
    return tab[["bin_left", "bin_right", "n", "implied_mean", "realized_rate"]]


def event_pnl(
    entry_price: pd.Series, outcome: pd.Series, fee_bps: float | pd.Series = 0.0
) -> pd.Series:
    """每 $1 本金买 YES 持有到结算:赢 (1-c)/c,输 -1;taker 费按本金一次性近似扣除。

    Polymarket 真实费率是 shares×价格对称公式(50¢ 峰值);bps-on-stake 是保守近似,
    品类费率经 quant.data.polymarket.fees 查表传入。"""
    gross = np.where(outcome > 0.5, (1.0 - entry_price) / entry_price, -1.0)
    return pd.Series(gross, index=entry_price.index) - pd.Series(
        fee_bps, index=entry_price.index, dtype=float
    ).fillna(0.0) / 1e4


def kelly_fraction(prob: float, price: float) -> float:
    """买 YES @price、自信概率 prob 的 Kelly 仓位 (prob-price)/(1-price);无 edge → 0。"""
    if not 0.0 < price < 1.0:
        raise ValueError(f"price must be in (0,1), got {price}")
    return max(0.0, (prob - price) / (1.0 - price))
```

- [ ] **Step 4: 跑测试确认绿**

Run: `uv run pytest tests/experiment/test_experiment_events.py -v`
Expected: 4 PASS

- [ ] **Step 5: 关卡 + commit**

```bash
uv run ruff format src/quant/experiment/events.py tests/experiment/test_experiment_events.py && uv run ruff check . && uv run mypy src
git add src/quant/experiment/events.py tests/experiment/test_experiment_events.py
git commit -m "feat(experiment): 事件评估原语(calibration/Brier/event_pnl/Kelly)——终端结算策略的博彩数学轨"
```

---

### Task 3: Phase 0 研究脚本 + 判决 note 【CHECKPOINT:跑完出判决再进 Phase 1】

**Files:**
- Create: `research/polymarket_phase0.py`(联网,手动跑,不进 CI)
- Create: `research/polymarket_phase0.md`(判决 note,跑完填)

**Interfaces:**
- Consumes: Task 1 `fetch_markets/fetch_price_history` + Task 2 全部。
- Produces: 判决数字(回写 BACKLOG 模块小节)。

- [ ] **Step 1: 写脚本**(研究脚本无 TDD,纯逻辑已在 Task 1/2 被测)

```python
"""Polymarket Phase 0 — 三个预注册问题的离线判决(spec §4)。

联网脚本(Gamma/CLOB 公开端点,无 key),缓存到 research/data_cache/polymarket/,
幂等可重跑。判决写 research/polymarket_phase0.md + BACKLOG 模块小节。
Q1 预注册 n_trials=2(favorite 侧/longshot 侧);Q2/Q3 是诊断/核算不进 ledger。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.polymarket.api import fetch_markets, fetch_price_history
from quant.experiment.events import brier_score, calibration_table, event_pnl

CACHE = Path("research/data_cache/polymarket")
MIN_VOLUME = 10_000.0  # 无量市场的价格是噪声
ENTRY_DAYS = 30  # 结算前 30 天的价格作为 entry(避开结算日已收敛的 0.99 区)
FEE_BPS_2026 = 100.0  # 保守:2024-25 样本零费时代,用 2026 费率问"今天还活着吗"


def resolved_universe() -> pd.DataFrame:
    f = CACHE / "resolved_markets.parquet"
    if f.exists():
        return pd.read_parquet(f)
    df = fetch_markets(closed=True)
    df = df[(df["volume"] >= MIN_VOLUME) & df["outcome_yes"].isin([0.0, 1.0])]
    CACHE.mkdir(parents=True, exist_ok=True)
    df.to_parquet(f)
    return df


def entry_prices(markets: pd.DataFrame) -> pd.DataFrame:
    """每个市场结算前 ENTRY_DAYS 的 YES 价格(12h 网格),逐 token 缓存。"""
    rows = []
    for _, m in markets.iterrows():
        f = CACHE / "prices" / f"{m['token_id_yes']}.parquet"
        if f.exists():
            px = pd.read_parquet(f)
        else:
            px = fetch_price_history(m["token_id_yes"], resolved=True, fidelity_minutes=720)
            f.parent.mkdir(parents=True, exist_ok=True)
            px.to_parquet(f)
        if px.empty or pd.isna(m["end_date"]):
            continue
        cutoff = m["end_date"] - pd.Timedelta(days=ENTRY_DAYS)
        before = px[px["ts"] <= cutoff]
        if before.empty:
            continue
        rows.append(
            {"slug": m["slug"], "fee_type": m["fee_type"], "entry": before["price"].iloc[-1],
             "outcome": m["outcome_yes"], "end_date": m["end_date"], "path": px}
        )
    return pd.DataFrame(rows)


def q1_calibration_and_harvest(ev: pd.DataFrame) -> None:
    print("=== Q1 校准表(全品类) ===")
    print(calibration_table(ev["entry"], ev["outcome"], bins=10).to_string(index=False))
    print("Brier:", round(brier_score(ev["entry"], ev["outcome"]), 4))
    for side, mask in [("favorite(entry>=0.7)", ev["entry"] >= 0.7),
                       ("longshot(entry<=0.3)", ev["entry"] <= 0.3)]:
        sub = ev[mask]
        net = event_pnl(sub["entry"], sub["outcome"], fee_bps=FEE_BPS_2026)
        boot = [net.sample(frac=1, replace=True).mean() for _ in range(2000)]
        lo, hi = np.percentile(boot, [2.5, 97.5])
        print(f"{side}: n={len(sub)} 费后均值={net.mean():+.4f} CI95=[{lo:+.4f},{hi:+.4f}]")


def q2_path_structure(ev: pd.DataFrame) -> None:
    print("=== Q2 概率路径 12h 自相关(诊断) ===")
    acs = {k: [] for k in (1, 2, 4, 14)}
    for path in ev["path"]:
        d = path.set_index("ts")["price"].diff().dropna()
        if len(d) < 60:
            continue
        for k in acs:
            acs[k].append(d.autocorr(lag=k))
    for k, v in acs.items():
        arr = pd.Series(v).dropna()
        t = arr.mean() / (arr.std() / np.sqrt(len(arr)))
        print(f"lag={k}(×12h): mean_ac={arr.mean():+.4f} t={t:+.2f} n={len(arr)}")


def q3_insurance_costing(markets: pd.DataFrame) -> None:
    print("=== Q3 尾部保险篮子(核算,geopolitics 免 taker 费) ===")
    tail = markets[markets["question"].str.contains("Taiwan|invade|military", case=False)]
    if tail.empty:
        print("样本内无已结算台海类市场——保费核算只能前向积累,记入 note")
        return
    ev = entry_prices(tail)
    net = event_pnl(ev["entry"], ev["outcome"], fee_bps=0.0)
    print(f"n={len(ev)} 买保险侧年均损耗(=卖方收益)样本统计: mean={net.mean():+.4f}")


if __name__ == "__main__":
    mkts = resolved_universe()
    print(f"resolved universe: {len(mkts)} markets (volume>={MIN_VOLUME:,.0f})")
    ev = entry_prices(mkts)
    print(f"with usable entry prices: {len(ev)}")
    q1_calibration_and_harvest(ev)
    q2_path_structure(ev)
    q3_insurance_costing(mkts)
```

- [ ] **Step 2: 本地跑通**(联网;fornax 亦可)

Run: `uv run python research/polymarket_phase0.py 2>&1 | tee research/data_cache/polymarket/phase0_run.log`
Expected: 三节输出各有数字;首跑慢(逐 token 拉价),重跑走缓存秒级。

- [ ] **Step 3: 写判决 note `research/polymarket_phase0.md`**,按 spec §4 判决规则给 Q1/Q2/Q3 各一段(数字+判决+下一步);Q1 两侧各一行进 ledger(family=`pm_longshot`,`stack=alpha`,n_trials=2——按 `run_experiment` 无法直接吃事件收益的现状,ledger 行手记或经 `quant.experiment.ledger` 的低层 API 写入,注明方法)。

- [ ] **Step 4: Commit + 回写判决位**(`research/backlog/strategy-research.md`「预测市场」小节的 Q1/Q2/Q3 `= __` 占位)

```bash
git add research/polymarket_phase0.py research/polymarket_phase0.md research/backlog/strategy-research.md
git commit -m "research: polymarket phase0 判决(Q1 longshot 费后/Q2 路径结构/Q3 保险定价)"
```

**⚠️ CHECKPOINT:Q1 全灭 ⇒ Phase 1 只做 archiver+lake(数据期权,砍 source/panel 优先级);Q1 有存活品类 ⇒ 全量 Phase 1。以下任务按存活面裁剪。**

---

### Task 4: 市场配置 + 费率表 `polymarket_binary.yaml` / `quant.data.polymarket.fees`

**Files:**
- Create: `config/markets/polymarket_binary.yaml`
- Create: `src/quant/data/polymarket/fees.py`
- Test: `tests/data/test_polymarket_fees.py`

**Interfaces:**
- Produces: `taker_fee_bps(fee_type: str | None) -> float`(查 yaml `fees.category_taker_bps`,缺省 `fees.taker_bps`)
- Consumes: `quant.config.market_config("polymarket.binary")`(dot→underscore 读 `polymarket_binary.yaml`)

- [ ] **Step 1: 写失败测试**

```python
"""费率是数据:feeType(vendor 费率表 id)→ 单边 taker bps,全部从 yaml 读。"""

from __future__ import annotations

from quant.data.polymarket.fees import taker_fee_bps


def test_known_fee_type_reads_table() -> None:
    assert taker_fee_bps("sports_fees_v2") == 75.0


def test_geopolitics_is_free() -> None:
    assert taker_fee_bps("geopolitics_fees_v2") == 0.0


def test_unknown_or_missing_falls_back_to_default() -> None:
    assert taker_fee_bps("mystery_fees_v9") == 100.0
    assert taker_fee_bps(None) == 100.0
    assert taker_fee_bps("") == 100.0
```

- [ ] **Step 2: 跑测试确认红**

Run: `uv run pytest tests/data/test_polymarket_fees.py -v`
Expected: FAIL — no module / no yaml

- [ ] **Step 3: 最小实现**

`config/markets/polymarket_binary.yaml`:

```yaml
market: polymarket.binary
calendar: 24x7                     # 365 年化(run_experiment market= 自动)
session:
  timezone: UTC
trading:
  settlement: T+0
  same_day_resell: true
  allow_short: true                # 买 NO ≡ 空 YES,无需融券
  price_limit_pct: null
  lot_size: 5.0                    # CLOB 最小挂单 ~5 shares
  tick_size: 0.01                  # 部分市场 0.001;保守默认
fees:                              # 2026-03 费率 V2;年内已两改 → 改表不改码
  taker_bps: 100                   # feeType 未知时的缺省(finance/politics 档)
  maker_bps: 0                     # maker 永远免费(+返佣,返佣不建模)
  slippage_bps: 20                 # 薄簿保守 haircut,Phase 0 先验值
  category_taker_bps:              # vendor feeType id → 单边 taker bps
    sports_fees_v2: 75             # 实测观察到的 id;其余 id 待 archiver markets 层
    crypto_fees_v2: 180            #   收全 id 集后校正(费率=数据,直接改本表)
    mentions_fees_v2: 156
    economics_fees_v2: 150
    culture_fees_v2: 125
    weather_fees_v2: 125
    finance_fees_v2: 100
    politics_fees_v2: 100
    tech_fees_v2: 100
    geopolitics_fees_v2: 0         # 唯一全免品类 = 尾部保险腿恰在免费档
cost:
  default_scenario: central
```

`src/quant/data/polymarket/fees.py`:

```python
"""feeType(vendor 费率表 id,Gamma market payload 自带)→ 单边 taker bps。

费率是数据不是代码:2026 年内已两改,全部进 polymarket_binary.yaml 的
fees.category_taker_bps 表;未知 id 落到 fees.taker_bps 缺省档。"""

from __future__ import annotations

from quant.config import market_config


def taker_fee_bps(fee_type: str | None) -> float:
    fees = market_config("polymarket.binary").get("fees", {})
    table: dict[str, float] = fees.get("category_taker_bps") or {}
    if fee_type and fee_type in table:
        return float(table[fee_type])
    return float(fees.get("taker_bps", 100.0))
```

（若 `market_config` 返回的是 pydantic/dataclass 而非 dict,按其实际访问方式改写——以 `src/quant/config.py` 现行实现为准,测试不变。）

- [ ] **Step 4: 跑测试确认绿**

Run: `uv run pytest tests/data/test_polymarket_fees.py -v`
Expected: 3 PASS

- [ ] **Step 5: 关卡 + commit**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy src
git add config/markets/polymarket_binary.yaml src/quant/data/polymarket/fees.py tests/data/test_polymarket_fees.py
git commit -m "feat(config): polymarket.binary 市场 yaml(24x7/T+0/费率 V2 表)+ feeType 查表 helper"
```

---

### Task 5: `PolymarketSource(DataSource)` + registry 接线

**Files:**
- Create: `src/quant/data/polymarket/source.py`
- Modify: `src/quant/data/ingest.py`(defaults dict 加一行)
- Test: `tests/data/test_polymarket_source.py`

**Interfaces:**
- Produces: `PolymarketSource(DataSource)`,`name="polymarket"`,`supported_markets=("polymarket.binary",)`,`fetch_bars` 日频 only,close=YES 概率,volume=0.0
- Consumes: Task 1 `fetch_market_by_slug/fetch_price_history`

- [ ] **Step 1: 写失败测试**

```python
"""PolymarketSource:slug → Gamma 元数据 → CLOB 价格 → 日频概率 bars。零网络。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from quant.core.symbols import Symbol
from quant.data.polymarket.source import PolymarketSource

FIXTURES = Path(__file__).parent / "fixtures" / "polymarket"
_COLS = ["ts", "open", "high", "low", "close", "volume"]


def _resp(payload: object) -> Mock:
    m = Mock()
    m.status_code = 200
    m.json.return_value = payload
    return m


def _fetch() -> "pd.DataFrame":  # noqa: F821 - 注解仅示意
    markets = json.loads((FIXTURES / "markets_resolved.json").read_text())
    prices = json.loads((FIXTURES / "prices_history_resolved_12h.json").read_text())
    with patch(
        "quant.data.polymarket.api.requests.get", side_effect=[_resp(markets[:1]), _resp(prices)]
    ):
        return PolymarketSource().fetch_bars(
            Symbol.parse("polymarket.binary.will-donald-trump-win-the-2024-us-presidential-election"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 11, 30, tzinfo=UTC),
        )


def test_symbol_parses_hyphenated_slug() -> None:
    s = Symbol.parse("polymarket.binary.fed-decision-in-july-825")
    assert s.market_full == "polymarket.binary"
    assert s.code == "fed-decision-in-july-825"


def test_bars_contract_probability_close() -> None:
    df = _fetch()
    assert list(df.columns) == _COLS
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing
    assert df["close"].between(0.0, 1.0).all()
    assert (df["volume"] == 0.0).all()  # 端点无逐日量,docstring 契约
    assert (df["high"] >= df["low"]).all()


def test_unsupported_market_and_timeframe_rejected() -> None:
    src = PolymarketSource()
    with pytest.raises(ValueError, match="polymarket"):
        src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
        )
    with pytest.raises(ValueError, match="1d"):
        src.fetch_bars(
            Symbol.parse("polymarket.binary.x"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
            timeframe="1m",
        )


def test_registry_default_source() -> None:
    from quant.data.ingest import default_source_for

    src = default_source_for(Symbol.parse("polymarket.binary.anything"))
    assert isinstance(src, PolymarketSource)
```

- [ ] **Step 2: 跑测试确认红**

Run: `uv run pytest tests/data/test_polymarket_source.py -v`
Expected: FAIL — no module `source`

- [ ] **Step 3: 最小实现**

`src/quant/data/polymarket/source.py`:

```python
"""Polymarket 日频 bars source — close = YES token 概率 ∈ [0,1]。

语义与其它 DataSource 的差异(调用方必读):
* close 是概率不是价格;NO 腿 = 1 - close,不设独立 symbol;
* volume 恒 0.0 —— /prices-history 无逐日量(逐笔量在 data-api,归 L0 archiver);
* resolved 市场走 interval=max(12h/日粒度全史),active 市场按窗取数;
* symbol 生命周期短(结算即死),audit_bars 的 staleness/量检查对本市场语义不适用。"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.polymarket.api import fetch_market_by_slug, fetch_price_history

_COLS = ["ts", "open", "high", "low", "close", "volume"]


class PolymarketSource(DataSource):
    name = "polymarket"
    supported_markets = ("polymarket.binary",)

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if symbol.market_full not in self.supported_markets:
            raise ValueError(f"PolymarketSource only serves polymarket.binary, got {symbol}")
        if timeframe != "1d":
            raise ValueError(f"PolymarketSource is daily-only (1d), got {timeframe!r}")
        meta = fetch_market_by_slug(symbol.code, timeout=self.timeout)
        if meta is None:
            return _empty()
        px = fetch_price_history(
            str(meta["token_id_yes"]),
            resolved=bool(meta["closed"]),
            fidelity_minutes=1440,
            start=start,
            end=end,
            timeout=self.timeout,
        )
        if px.empty:
            return _empty()
        daily = px.set_index("ts")["price"].resample("1D")
        out = pd.DataFrame(
            {
                "open": daily.first(),
                "high": daily.max(),
                "low": daily.min(),
                "close": daily.last(),
            }
        ).dropna()
        out["volume"] = 0.0
        out = out.reset_index().rename(columns={"index": "ts"})
        lo, hi = pd.Timestamp(start), pd.Timestamp(end)
        out = out[(out["ts"] >= lo) & (out["ts"] <= hi)]
        return out.sort_values("ts").reset_index(drop=True)[_COLS]


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=_COLS)
```

`src/quant/data/ingest.py` 的 `register_default_sources` defaults dict 加:

```python
        "polymarket.binary": PolymarketSource,  # 事件市场,日频概率 bars
```

(顶部 `from quant.data.polymarket.source import PolymarketSource`。)

- [ ] **Step 4: 跑测试确认绿**

Run: `uv run pytest tests/data/test_polymarket_source.py -v`
Expected: 4 PASS(若 `Symbol.parse` 对连字符 slug 报错,先修 `test_symbol_parses_hyphenated_slug` 暴露的解析约束——那是真发现,单独 commit)

- [ ] **Step 5: 关卡 + commit**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy src && uv run pytest tests/cli/test_cli.py -q
git add src/quant/data/polymarket/source.py src/quant/data/ingest.py tests/data/test_polymarket_source.py
git commit -m "feat(data): PolymarketSource 日频概率 bars + registry 接线(quant ingest 可用)"
```

---

### Task 6: L0 归档器 `scripts/polymarket_archive.py`

**Files:**
- Create: `scripts/polymarket_archive.py`
- Test: `tests/data/test_polymarket_archive.py`(只测纯 planner,网络循环不测)

**Interfaces:**
- Produces: `plan_price_pulls(markets: pd.DataFrame, archived: set[str]) -> list[PullTask]`;`PullTask(token_id, slug, resolved)`;CLI `python -m scripts.polymarket_archive --root ... --tiers markets,prices --min-volume 10000`
- 存储布局:`<root>/raw/polymarket/markets.parquet`(全量快照,刷新覆盖)+ `<root>/raw/polymarket/prices/<token_id>.parquet`(vendor-verbatim [ts,price];**resolved 落盘后永久冻结**,active 每轮重拉窗口合并去重)
- **Follow-up(本任务不做,Q2 出结构后单开票)**:①`--loop` 长驻模式 + WS market channel/REST `/book` 录制 tier(book 历史唯一免费来源,fornax tmux 常驻);②HyperSync `OrderFilled` trades 回填(poly_data spike);③PMData 对账 feed(`PMDATA_API_KEY`)。见 spec D4 双组件架构。

- [ ] **Step 1: 写失败测试**

```python
"""归档 planner:resolved 已归档=冻结跳过;active 永远重拉;resolved 缺失=拉一次。"""

from __future__ import annotations

import pandas as pd

from scripts.polymarket_archive import PullTask, plan_price_pulls


def _markets() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "slug": ["dead-archived", "dead-new", "alive"],
            "token_id_yes": ["t1", "t2", "t3"],
            "closed": [True, True, False],
            "volume": [50_000.0, 50_000.0, 50_000.0],
        }
    )


def test_planner_freeze_resolved_always_refresh_active() -> None:
    tasks = plan_price_pulls(_markets(), archived={"t1"})
    assert PullTask("t1", "dead-archived", True) not in tasks  # 冻结
    assert PullTask("t2", "dead-new", True) in tasks
    assert PullTask("t3", "alive", False) in tasks
    assert len(tasks) == 2
```

- [ ] **Step 2: 跑红** `uv run pytest tests/data/test_polymarket_archive.py -v` → FAIL

- [ ] **Step 3: 实现**(镜像 `scripts/eodhd_archive.py` 的骨架;planner 纯函数 + main 网络循环)

```python
"""Polymarket L0 归档器 — Gamma 元数据 + CLOB 价格进 data lake(fornax)。

细粒度历史不可回填(resolved 只给 interval=max 的 12h/日粒度)→ active 市场的
细数据只能前向攒:markets 层每轮全量刷新,prices 层 active 每轮拉、resolved 首拉
后永久冻结。用法(fornax):
  python -m scripts.polymarket_archive --tiers markets,prices --min-volume 10000
root 解析:--root > $QUANT_LAKE_ROOT > ~/workspace/zc/data_lake(同 quant.data.lake)。"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from loguru import logger

from quant.data.lake import lake_root
from quant.data.polymarket.api import fetch_markets, fetch_price_history


@dataclass(frozen=True)
class PullTask:
    token_id: str
    slug: str
    resolved: bool


def plan_price_pulls(markets: pd.DataFrame, archived: set[str]) -> list[PullTask]:
    tasks: list[PullTask] = []
    for _, m in markets.iterrows():
        tok, closed = str(m["token_id_yes"]), bool(m["closed"])
        if closed and tok in archived:
            continue  # resolved 落盘即冻结
        tasks.append(PullTask(tok, str(m["slug"]), closed))
    return tasks


def archive_markets(root: Path) -> pd.DataFrame:
    df = fetch_markets(closed=None)
    out = root / "raw" / "polymarket" / "markets.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out)
    logger.info("markets tier: {} rows -> {}", len(df), out)
    return df


def archive_prices(root: Path, markets: pd.DataFrame, min_volume: float) -> None:
    pdir = root / "raw" / "polymarket" / "prices"
    pdir.mkdir(parents=True, exist_ok=True)
    archived = {p.stem for p in pdir.glob("*.parquet")}
    liquid = markets[markets["volume"].fillna(0) >= min_volume]
    tasks = plan_price_pulls(liquid, archived)
    logger.info("prices tier: {} pulls ({} frozen skipped)", len(tasks), len(liquid) - len(tasks))
    for t in tasks:
        px = fetch_price_history(t.token_id, resolved=t.resolved, fidelity_minutes=60 if not t.resolved else 720)
        f = pdir / f"{t.token_id}.parquet"
        if f.exists() and not t.resolved:  # active:窗口合并去重,前向累积
            px = (
                pd.concat([pd.read_parquet(f), px])
                .drop_duplicates(subset=["ts"])
                .sort_values("ts")
                .reset_index(drop=True)
            )
        if not px.empty:
            px.to_parquet(f)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None)
    ap.add_argument("--tiers", default="markets,prices")
    ap.add_argument("--min-volume", type=float, default=10_000.0)
    args = ap.parse_args()
    root = lake_root(args.root)
    markets = archive_markets(root) if "markets" in args.tiers else pd.read_parquet(
        root / "raw" / "polymarket" / "markets.parquet"
    )
    if "prices" in args.tiers:
        archive_prices(root, markets, args.min_volume)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 跑绿** `uv run pytest tests/data/test_polymarket_archive.py -v` → 1 PASS

- [ ] **Step 5: 关卡 + commit;fornax 空跑验收**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy src && uv run pytest -q tests/data/test_layer_discipline.py
git add scripts/polymarket_archive.py tests/data/test_polymarket_archive.py
git commit -m "feat(scripts): polymarket L0 归档器(markets 全量快照 + prices 前向累积/resolved 冻结)"
# 验收(联网,本地或 fornax): python -m scripts.polymarket_archive --root /tmp/pm_lake --min-volume 1000000
```

---

### Task 7: L0 reader + 事件面板 `quant.data.polymarket.{lake,panel}`

**Files:**
- Create: `src/quant/data/polymarket/lake.py`
- Create: `src/quant/data/polymarket/panel.py`
- Test: `tests/data/test_polymarket_panel.py`

**Interfaces:**
- Produces: `lake_markets(root=None) -> pd.DataFrame`;`lake_prices(token_id, root=None) -> pd.DataFrame`;`event_close_panel(*, min_volume: float = 0.0, start=None, end=None, root=None) -> tuple[pd.DataFrame, pd.DataFrame]`——`(close, members)`,close = 日期×slug 概率宽表,members = 同形 bool(市场存活窗内 ∧ volume 达标),与 `UniversePanel` 消费方式对齐
- Consumes: Task 6 的存储布局;`quant.data.lake.lake_root`

- [ ] **Step 1: 写失败测试**(tmp 目录造两个合成市场:一个 2024 全年存活、一个年中结算;断言 members 在结算后为 False、close 面板对齐日期并 ffill 不跨死亡日)

```python
"""事件面板:短命 symbol 的 close/members 宽表,成员资格=存活窗 ∧ 流动性。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.polymarket.panel import event_close_panel


def _seed(root: Path) -> None:
    base = root / "raw" / "polymarket"
    (base / "prices").mkdir(parents=True)
    pd.DataFrame(
        {
            "slug": ["full-year", "dies-june"],
            "token_id_yes": ["tA", "tB"],
            "closed": [False, True],
            "outcome_yes": [float("nan"), 1.0],
            "volume": [1e6, 5e5],
            "end_date": [pd.Timestamp("2025-01-01", tz="UTC"), pd.Timestamp("2024-06-30", tz="UTC")],
        }
    ).to_parquet(base / "markets.parquet")
    idx_a = pd.date_range("2024-01-01", "2024-12-31", freq="D", tz="UTC")
    pd.DataFrame({"ts": idx_a, "price": 0.5}).to_parquet(base / "prices" / "tA.parquet")
    idx_b = pd.date_range("2024-01-01", "2024-06-30", freq="D", tz="UTC")
    pd.DataFrame({"ts": idx_b, "price": 0.2}).to_parquet(base / "prices" / "tB.parquet")


def test_members_die_at_resolution(tmp_path: Path) -> None:
    _seed(tmp_path)
    close, members = event_close_panel(root=tmp_path)
    assert set(close.columns) == {"full-year", "dies-june"}
    assert members.loc["2024-06-01", "dies-june"]
    assert not members.loc["2024-07-01", "dies-june"]
    assert close.loc["2024-07-01", :].isna()["dies-june"]  # 死亡后不 ffill
    assert close["full-year"].between(0, 1).all()


def test_volume_filter(tmp_path: Path) -> None:
    _seed(tmp_path)
    close, _ = event_close_panel(min_volume=6e5, root=tmp_path)
    assert list(close.columns) == ["full-year"]
```

- [ ] **Step 2: 跑红** → FAIL(no module)

- [ ] **Step 3: 实现**

`lake.py`:

```python
"""Polymarket L0 lake 的唯一 reader(层纪律:L0 路径只在 quant.data 层)。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.lake import lake_root


def _base(root: Path | str | None) -> Path:
    return lake_root(root) / "raw" / "polymarket"


def lake_markets(root: Path | str | None = None) -> pd.DataFrame:
    f = _base(root) / "markets.parquet"
    if not f.exists():
        raise FileNotFoundError(f"{f} missing — run scripts/polymarket_archive.py markets tier")
    return pd.read_parquet(f)


def lake_prices(token_id: str, root: Path | str | None = None) -> pd.DataFrame:
    f = _base(root) / "prices" / f"{token_id}.parquet"
    if not f.exists():
        return pd.DataFrame(columns=["ts", "price"])
    return pd.read_parquet(f)
```

`panel.py`:

```python
"""L2 事件面板 — (close, members) 宽表,横截面单位是事件不是资产。

members 语义:该日市场已有价格且未结算(存活窗)∧ 累计 volume ≥ 阈值。
死亡(结算)后 close 为 NaN——绝不 ffill 穿过结算日,策略必须在死亡日平仓,
与 SP500Universe 的"跌出指数清仓"同一纪律。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.data.polymarket.lake import lake_markets, lake_prices


def event_close_panel(
    *,
    min_volume: float = 0.0,
    start: datetime | None = None,
    end: datetime | None = None,
    root: Path | str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    markets = lake_markets(root)
    markets = markets[markets["volume"].fillna(0) >= min_volume]
    closes: dict[str, pd.Series] = {}
    for _, m in markets.iterrows():
        px = lake_prices(str(m["token_id_yes"]), root)
        if px.empty:
            continue
        s = px.set_index("ts")["price"].resample("1D").last()
        if bool(m["closed"]) and pd.notna(m["end_date"]):
            s = s[s.index <= m["end_date"]]
        closes[str(m["slug"])] = s
    close = pd.DataFrame(closes).sort_index()
    if start is not None:
        close = close[close.index >= pd.Timestamp(start)]
    if end is not None:
        close = close[close.index <= pd.Timestamp(end)]
    members = close.notna()
    return close, members
```

- [ ] **Step 4: 跑绿** `uv run pytest tests/data/test_polymarket_panel.py -v` → 2 PASS

- [ ] **Step 5: 关卡 + commit**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy src && uv run pytest -q tests/data/test_layer_discipline.py
git add src/quant/data/polymarket/lake.py src/quant/data/polymarket/panel.py tests/data/test_polymarket_panel.py
git commit -m "feat(data): polymarket L0 reader + L2 事件面板(存活窗 members,死亡不 ffill)"
```

---

### Task 8: 全量验证 + BACKLOG 回写

- [ ] **Step 1: 全套关卡**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy src && uv run --extra docs mkdocs build --strict 2>/dev/null || true`
Expected: 全绿(mkdocs 仅当本轮动了 docs nav 才需要;spec/plan 不进 nav)。

- [ ] **Step 2: 联网冒烟**(不进 CI)

Run: `uv run quant ingest -s "polymarket.binary.fed-decision-in-july-825" --start 2026-01-01`
Expected: 写入 DuckDB 若干行日频概率 bars。

- [ ] **Step 3: backlog 回写完成态(`research/backlog/data.md` 工程票 `[~]`→`[x]` + `strategy-research.md` 判决位),commit**

```bash
git add research/backlog/data.md research/backlog/strategy-research.md
git commit -m "backlog: polymarket 模块 Phase 0/1 完成态回写"
```

## Self-Review 记录

- Spec 覆盖:D1(Task 1 requests-only)/D2(Task 1+5)/D3(Task 6+7)/D4(Task 1 契约测试)/D5(Task 2;路径轨复用现有 run_experiment 无需新码)/D6(Task 4)/D7(Task 6 布局+fixture 进 git)。Phase 0 三问=Task 3。✓
- 无占位符;类型/签名跨任务一致(`MARKET_COLS`/`PullTask`/`event_close_panel` 消费方与生产方逐字对齐)。✓
- 已知不确定点(实现时按现场事实处理,测试先行暴露):`Symbol.parse` 对连字符 slug 的解析约束(Task 5 Step 1 第一个测试专门钉它)、`market_config` 返回类型(Task 4 注明)、feeType id 全集(表数据化,archiver 收集后校正)。
