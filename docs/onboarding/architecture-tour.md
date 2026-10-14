# 架构导览:跟着 overnight_etf 走完整条链路

**读者**:第一天入职的量化实习生。**方法**:不抽象地讲四个 ABC 缝,而是拿仓库里唯一一本走过
**全部**阶段(研究→certify→golden→dry-run→book_e2e→papertrack→shadow→实盘只读)的真实 book——
`overnight_etf`(`src/quant/papertrack/books.py:96-142`)——当主线,每一步给文件:行号和一条你自己
能跑的命令。术语对齐 `CONTEXT.md`,不重复定义,首次出现给一句注解。

---

## 0. 一句话论纲

**一份 `BookSpec` 声明,多种执行——研究(`VectorEngine`)/ 整书回测(`BookNautilusEngine`)/ dry-run /
paper(`TradingNode` sandbox)/ 实盘(`TradingNode` live)读的是同一份定义,不重写。**

```python
# src/quant/papertrack/books.py:96-142(节选)
def overnight_etf_book(market: str = "us.stock", universe=...) -> BookSpec:
    return BookSpec(
        universe=universe,
        schedule=...,
        target_weights=...,          # 因果:(panel, asof, field) -> dict
        moments=(
            session_moment(market, SessionAnchor.OPEN, inset=EXIT_INSET),
            session_moment(market, SessionAnchor.CLOSE, inset=ENTRY_INSET),
        ),
        max_position_pct=..., max_gross_exposure=...,   # 风控旋钮
    )
```

这份 `BookSpec` 会被 `certify_book`(`src/quant/papertrack/books.py:183`)铸成 `TradableToken`,
之后**同一个 token** 分别喂给 `VectorEngine`、`BookNautilusEngine`、`BookStrategy`(Nautilus
`TradingNode` 的通用策略类,`src/quant/strategy/book_strategy.py:165`)——这就是「一份定义多种执行」
在代码里的样子,不是口号。

---

## 1. 数据面:raw → bars → panel

### 1.1 三段契约(ADR-0002)

| 段 | 是什么 | 物化状态 |
|---|---|---|
| **raw** | vendor 原始应答(逐 vendor 目录 `raw/<vendor>/`) | 唯一被物化的段 |
| **bars** | `[ts,o,h,l,c,v]`,UTC 排序,`DataSource.fetch_bars` 的返回形状(`src/quant/data/base.py:129`) | schema-on-read |
| **panel** | `Symbol -> DataFrame` 或 `field -> (day x code)` 的横截面视图(`ohlcv_panels`,`src/quant/data/panel.py:66`) | schema-on-read |

**永远不要说 lake/L0/L1/L2**——ADR-0002 已弃用这套叫法,`CONTEXT.md` 是唯一 SoT。

**你自己动手**:
```bash
uv run quant ingest -s us.stock.AAPL --start 2020-01-01
uv run quant show -s us.stock.AAPL -n 20
```

### 1.2 vendor 时间戳约定:收盘,(start, end]

**约定**(`tests/data/test_bar_timestamp_convention.py`,`CONTEXT.md`「bar 时刻」词条):bar 的
时间戳 = **这根 bar 的收盘时刻**,区间 **(start, end]**——对齐 NautilusTrader 的 `ts_init` 语义。
**Nautilus 不兜底**:核实过它自己的 `BarDataWrangler` 对我们给的索引不做任何验证/位移,
`ts_event=ts_init=`原样——这个约定完全靠我们自己的 adapter/panel 维护。

**逐 vendor 实证表**(qs-3jxz,均为活探针实测,非猜测,细节见
`docs/onboarding/v05-to-v07-evolution.md` §三.④):

| adapter | 实测结论 | 处理 |
|---|---|---|
| `ib_source` | IB 原始日期是**起点**,应读 `ts_init` 不是 `ts_event` | 已修 |
| `ccxt`(okx) | **开盘**标注(20s 间隔连续拉取抓到当根 bar 打在自己桶起点) | 已位移到收盘 |
| `eodhd_intraday` | **开盘**标注(开盘集合竞价成交量尖峰落在哪根 bar 里实测) | 已位移到收盘 |
| `yahoo_chart` | 开盘标注,自认矛盾 | **禁入**,从未是任何市场默认 |
| `eodhd_eod`/`raw_src`/`cn.stock`/`akshare_cn`(原 `yfinance` 适配器已随 qs-6yyk.1 删除) | 纯日期字段(UTC 午夜),有意的自洽惯例 | 不算违规 |
| tick 聚合 | 曾用桶起点(**left-labelled**) | 已修为桶终点/闭桶时刻 |

**危险**(canary 测试钉死的类别):一旦面板索引与 bar 时间戳错位,`BookNautilusEngine`
(`src/quant/backtest/book_engine.py:498` 键在 `bar.ts_event` 上的目标查找)会**静默把整本 book
归零重仓为「从未成交」**,不报错不告警——见下方「事故博物馆」。

### 1.3 复权:因子只活在 raw/panel 两层

`raw_adjustment_scale(exchange, code, ...)`(`src/quant/data/raw.py`)按 `(code, 交易日)` 查表返回
乘子;`panel_view(adjustment_scale=...)` 在**聚合后**做后处理,不写第三套复权代码。
`ex_date_free_window(codes, start, end)` 显式判定某个窗口是否含已知除权除息日,供 CI 矩阵/研究
显式排除,**不是运行时静默跳过**。

### 1.4 audit 闸:basis 一致性

`audit_bars`(`src/quant/data/quality.py:144`)/ `audit_panels`(`:917`)是回测前的强制闸,
`raise_if_failed()`(`:102`)FAIL 级即抛异常。其中 `ohlc_basis_consistency`
(`_check_basis_consistency`,`:633`)是本轮新增的、**不可豁免**的一条:median close→open
偏移 > 50bps/天即 FAIL——这条闸是被一次真实事故(见下「幽灵股息」)倒逼出来的,**它出现的
原因就是它曾经没被抓到**。

**你自己动手**:
```python
from quant.data.quality import audit_bars
report = audit_bars(bars_df, symbol=..., timeframe="1d")
report.raise_if_failed()
```

### 1.5 baseline_cache 与 golden

`ensure_remote_baseline()`(`src/quant/data/provision.py:78`)/ `load_bars(..., store=CsvBarStore())`
(`src/quant/data/storage/csv_store.py`)是 CI/离线的确定性来源——`.baseline_cache/` 目录**从不提交**
(gitignored),CI 每次 checkout 后重建。`research/golden/decisions/{overnight_etf,us_diversified}.jsonl`
是**已提交**的 committed golden 决策基线(qs-x8s7),二者不是一回事:baseline_cache 是「数据长什么样」
的可复现来源,golden 是「同一份数据上 book 应该做出什么决策」的冻结基线。

**你自己动手**:
```bash
uv run pytest -m baseline_data
uv run quant replay-decisions --book overnight_etf --against golden
```

### 1.6 panel_view 与 cadence 不变性

`panel_view(bars, moments, fields, *, adjustment_scale)`(`src/quant/data/panel_view.py:227`)是一个
**纯函数**,同时服务批量 `VectorEngine` 窗口(传入全历史)和增量 `BookStrategy`/papertrack replay
调用(传入「目前为止的全部」)——因为每个 cell 只依赖 `ts <= 自己的 moment 时刻` 的行,更长的
`bars` 前缀只会在末尾**追加**行,不会改写已算出的行,批量与增量自动一致,不需要「两套实现 + 相等
性守卫」。**唯一需要两套实现 + parity 测试的是「细粒度聚合到 moment 自己的粒度」这一步**(fine-to-
coarse aggregation,如 1 分钟聚合到日频),因为聚合发生在 moment 粒度**之前**。

```mermaid
flowchart TB
  subgraph src["逐 vendor bars(细粒度,任意 cadence)"]
    IB["ib_source"] & OKX["ccxt(okx)"] & EOD["eodhd_intraday"]
  end
  subgraph agg["聚合子步骤(qs-l8e2,两实现 + 5 维度 parity)"]
    R["time_bars(R 实现)"]
    N["nautilus_time_bars(N 实现,复用 TimeBarAggregator)"]
  end
  subgraph pv["panel_view(qs-v1nr,一个纯函数,批量/增量共用)"]
    PV["as-of 语义:已完成 bar,ts&lt;=moment"]
  end
  subgraph adj["复权缝(qs-spuj)"]
    ADJ["adjustment_scale 后处理 + ex-date 窗口豁免"]
  end
  subgraph gate["audit 闸(不可豁免)"]
    G["ohlc_basis_consistency / panel_field_basis_consistency"]
  end
  src --> agg
  agg -->|"五维度 parity: 时间戳/区间开闭/未完成桶/无成交区间/OHLC"| pv
  pv --> adj --> G --> OUT["field-panel: (day x code) DataFrame"]
  OUT --> VE["VectorEngine(批量窗口)"]
  OUT --> BS["BookStrategy(增量 replay)"]
```

**你自己动手**(CI 矩阵在做的事情,手动复现一遍):
```bash
uv run pytest tests/experiment/test_cadence_invariance.py -q
```

---

## 2. 时间:moments

### 2.1 三种形状

`DecisionMoment`(`src/quant/strategy/contract.py`)是唯一的时间原语声明层,两层结构:

| 形状 | 类 | 编译到 | `next_utc()` 有意义 | `VectorEngine` 能求值 |
|---|---|---|---|---|
| 定时器型 | `SessionMoment(anchor, inset)`(`contract.py:109`) | `Clock.set_timer`/`set_time_alert` | 是 | 是 |
| 定时器型 | `PeriodicMoment(every, within)`(`contract.py:152`) | 同上,`within="session"` 用 `Clock.set_timer(stop_time=)` 原生裁剪 RTH,不自建遮罩 | 是 | 是 |
| 反应型 | `EventMoment(on, throttle)`(设计已定,ADR-0011,尚待实现票落地) | 订阅(`on_quote_tick`/`on_trade_tick`)+ 节流回调 | 否 | 否(只能当 `PeriodicMoment(every=throttle)` 重采样近似;`throttle=None` 无法定价,故**必填**) |

`Cadence`(`src/quant/core/cadence.py:72`)降为构造器,不是平行概念:
`moments_from_cadence(cadence, market)`(`contract.py:308`)把 `daily`→`SessionMoment(CLOSE)`,
`minute`/`second`→`PeriodicMoment(every=Δ)`,`tick` 显式拒绝(irregular arrivals 是 `EventMoment`
的形状)。

**为什么 `EventMoment` 走不进研究闸**:实测 `VectorEngine` vs `NautilusEngine` 的比值随数据量
从 9.6x 单调恶化到 56.9x(500k 行/标的),详细数字见
`docs/onboarding/v05-to-v07-evolution.md` §三.③——tick 原生支持只到执行层,永不到研究闸。

### 2.2 as-of = 已完成 bar

`panel_view` 与 `BookSpec.target_weights`(`quant.papertrack.spec.WeightFn`)共享同一条 as-of
规则:一个 moment M 处可见的值,是**最后一根 `ts <= M` 的行**;一根 `(start, end]` 区间尚未收盘的
bar **不存在**——不是「存在但标记为部分」。`quant.data.tick.aggregate` 的 `drop_partial=True` 是
同一条纪律在细粒度聚合层的对应物(「正在形成的 bar 不是 bar」)。

### 2.3 `ts_init` 语义

Nautilus 的 `Bar.ts_init` = 这条数据**进入我们系统**(可被使用)的时刻,与 `ts_event`(事件本身
发生的时刻)分离。本仓的收盘约定要求两者在 daily/常规 cadence 上重合于收盘——`ib_source` 曾把
两者搞反(读 `ts_event` 而非 `ts_init`),见 §1.2。

---

## 3. 策略生命周期全程

```mermaid
flowchart TD
  IDEA["想法"] --> SIG["SignalFn 研究(VectorEngine)<br/>purged-CV / DSR / PBO,成本档 daily/minute"]
  SIG -->|"as_weight_fn + assert_causal"| SPEC["BookSpec<br/>moments/universe/target_weights/风控旋钮"]
  SPEC -->|"certify_book"| TOKEN["TradableToken"]
  TOKEN -->|"replay_decisions vs golden"| GOLD["golden 决策序列<br/>characterization test,atol=0"]
  GOLD --> DRY["dry-run 套件<br/>BOOK_REGISTRY + certify_book"]
  DRY --> E2E["book_e2e<br/>gap_bps,可选 RiskGate"]
  E2E --> PT["papertrack run_track<br/>LiveEngine,reconcile,四桶漂移归因"]
  PT --> SH["shadow<br/>ShadowRecorder,分歧率,只记录不下单"]
  SH --> LIVE["TradingNode 实盘<br/>BookStrategy,RiskEngine 帽,fail-closed"]
  LIVE --> KILL["quant kill<br/>跨 broker 撤单/清仓"]
```

| 阶段 | 这道闸抓什么 | 判据 | 绕过它会发生什么 |
|---|---|---|---|
| **SignalFn 研究**(`run_experiment`) | 多重检验自欺、前视 | purged-CV OOS、DSR(用诚实 `n_trials`)、PBO | 挑窗口/参数调出假 Sharpe,`n_trials` 静默少记(见 v0.5→v0.7 ADR-0009 那次事故) |
| **BookSpec**(`as_weight_fn`+`assert_causal`) | 信号被非因果地用在执行上 | `target_weights(panel, asof, field)` 只能读 `index <= asof` | 一本用了「今天收盘价」算「今天开盘」权重的 book 静默前视 |
| **certify_book → TradableToken**(`contract.py:386` `certify_tradable`) | 一本没过 book/live 契约的 spec 被接入 live 节点 | 在 `BOOK_REGISTRY` 里 + 收真实成本 + moment 能被安上一只钟 | 不构成运行时身份检查失败,但也拿不到调度资格——不是编译期强制,是身份检查 + import-linter `protected` 契约 |
| **replay-decisions vs golden**(qs-x8s7) | 重构悄悄改变了行为 | 决策序列(时点,目标权重)**逐条相同**;`weight_atol=0.0` | 「测试全绿」掩盖真实行为变化——见 v0.5→v0.7 文档 set()/跨架构 float 两个战例 |
| **dry-run 套件** | book 没走认证路径就被跑 | 遍历 `BOOK_REGISTRY` 经 `certify_book` 拿 token 再跑 | 绕过契约的合成探针可能给出误导性的「跑得动」假象 |
| **book_e2e**(`gap_bps`,`experiment/book_e2e.py:116` `book_e2e_check`) | 向量化研究闸的收益与真实撮合(`BookNautilusEngine`)的差距 | `abs(gap_bps) <= warn_gap_bps`(默认 200bps/年) | 研究闸过了,但真实成本/滑点吃掉全部超额 |
| **papertrack run_track**(`papertrack/track.py:347`) | live 与 paper 的系统性漂移 | `reconcile()` 的 tracking error/mean drift/Sharpe decay + `drift_attribution`(delay/trading/fees/unfilled + residual 四桶,`execution/drift_attribution.py`) | 一本已经死掉(alpha decay)的策略靠着「还没被观测到」继续跑 |
| **shadow**(qs-x7u0) | 实时流上的分歧,而不是等月末对账 | `diff_shadow_replay`(按 `(moment_utc, mark_field)` 键比对,默认 `weight_atol=1e-9`),报**分歧率**,从不当场判真假 | 分歧累积到月末才被发现,损失已经发生 |
| **TradingNode 实盘**(`BookStrategy`) | 风控帽缺失、fat-finger | `RiskManager`/Nautilus `RiskEngine` 的 `max_position_pct`/`max_gross_exposure`/`max_notional_per_order`;`fail-closed` boot reconcile | 见「事故博物馆」SELL 绕帽 / fat-finger 帽形同虚设两条 |
| **quant kill** | 事故响应时手忙脚乱、找不全挂单 | `BrokerRouter.cancel_all()`/`flatten_all()` 遍历全部已配置 broker,不依赖进程内字典 | 只能手动挨个 broker 处理,拖慢应急响应 |

**诚实划界**(不是无限安全网):replay 只用历史面板,不含实时数据的乱序/延迟/重发;shadow 只能证明
「跑过的那段行情上一致」,不能证明所有情形。「同一二进制」在本仓是**同一份 BookSpec**,不是同一个
进程——更弱但可达。

**你自己动手**(串一遍研究到 golden 这一段):
```bash
uv run quant replay-decisions --book overnight_etf --against golden
uv run quant replay-decisions --book us_diversified --against golden
uv run quant shadow-diff --shadow <jsonl> --replay <jsonl>       # 分歧率报告,从不非零退出
uv run quant kill --help   # 只看帮助:kill 没有干跑开关,真跑即撤销全部已配置 broker 的挂单
```

---

## 4. 两壳三表:LiveEngine/BrokerRouter 壳 vs TradingNode 壳

`qs-wnok`(通用 `BookStrategy`)落地后,仓库里**长期存在两条结构不同的执行路径**,按 venue 能力
分岔,不收敛成一条(`docs/superpowers/specs/2026-07-28-parallel-abstraction-audit.md` §5):

```
                    BookSpec(声明:universe/moments/成本/风控)
                              │
              ┌───────────────┴───────────────┐
              │                                │
     BookStrategy(qs-wnok)              LiveEngine.tick(现状)
     Nautilus TradingNode 事件驱动        cron/Prefect 节奏驱动
     Strategy.submit_order → RiskEngine  BrokerRouter.submit → RiskManager
     原生适配器 venue(IB/OKX/Binance)     BaseBroker + 桥 venue(Deribit/Alpaca)
     Nautilus 原生 reconciliation         boot_reconcile fail-closed(手动)
     (需 generate_missing_orders=False)  ProtectionManager 止血锁
```

| 维度 | `BookStrategy` 壳(TradingNode) | `LiveEngine` 壳(BrokerRouter) |
|---|---|---|
| **谁对账** | Nautilus 原生 reconciliation,默认 `generate_missing_orders=True`(乐观自动补单) | `boot_reconcile.require_aligned_boot()`,fail-closed:漂移即 HALT,人工 `allow_drift=True` 才放行 |
| **谁上帽** | Nautilus `RiskEngine`(fat-finger/自毁检查),`ib_node.py` 的 `max_notional_per_order` | `RiskManager`(可支付性裁剪 `_affordable_qty`、`max_position_pct`/`max_gross_exposure`) + `ProtectionManager`(cooldown/stoploss-guard/max-drawdown 止血锁,Nautilus 原生真空,不是复刻) |
| **kill 覆盖谁** | 需要 Nautilus 节点自己的机制(TradingNode 单进程单例) | `quant kill` / `BrokerRouter.cancel_all()`/`flatten_all()` 直接覆盖 |
| **哪些 venue** | 有 Nautilus 原生适配器的场所:IB / OKX / Binance | 无原生适配器的场所:Deribit / Alpaca(经 `BaseBroker` + 桥) |

**对账权威冲突的裁决(不允许默默叠两层)**:`boot_reconcile.require_aligned_boot()`(fail-closed)
是唯一权威,Nautilus 原生的 `generate_missing_orders` 在任何桥接场景下**必须显式关闭**——理由是
ADR-0008 的 SEC 15c3-5「市场准入」出发点本来就是「漂移即停,人工确认」,这是本仓明确选择的更保守
策略,不是尚未对齐的历史遗留。

引用:`src/quant/execution/ib_node.py`(`build_ib_node_config`,IB 壳的 fat-finger 帽装配点)、
`src/quant/execution/engine.py`(`LiveEngine`)、`src/quant/strategy/book_strategy.py`。

---

## 5. 仓库导航

### 5.1 四个 ABC 缝

| ABC | 文件:行 | 角色 |
|---|---|---|
| `DataSource` | `src/quant/data/base.py:49`(`fetch_bars` 在 `:129`) | `fetch_bars` → `[ts,ohlcv]` UTC 排序 |
| `Factor` | `src/quant/alpha/base.py:10` | 从 bars 出一列 |
| `Strategy` | `src/quant/strategy/base.py:22` | entry/exit 信号(engine-agnostic) |
| `BaseBroker` | `src/quant/broker/base.py:15` | submit/cancel/positions/account |

**换实现不动上层**是这四个缝存在的唯一理由——改 adapter 先读它的测试,新增 adapter 用
`mirror-adapter-test` 技能抄一个同类实现。

### 5.2 Symbol

`Symbol`(`src/quant/core/symbols.py:19`)是全仓通用键(`us.stock.AAPL`、`crypto.spot.BTC/USDT`)——
brokers 经 `BrokerRouter.for_symbol()` 路由,sources 经 `ingest.default_source_for()` 路由。
Nautilus 不建模这套市场分类,这也是 ADR-0010 判 `Symbol` 该留的理由。

### 5.3 config yaml

`config/markets/<market>.yaml`(如 `us_stock.yaml`)驱动 `market_config()`:`data.source` 查
`_SOURCE_BUILDERS` 注册表决定用哪个 `DataSource`;`trading` 块被 `MarketStructure.from_market(...)
.as_construct()` 读,决定 T+1/涨跌停/做空规则;`cadence`/`session` 决定研究闸的年化因子与
`moments_from_cadence` 的默认 moment。新市场 = 一份 yaml + 一个 `Symbol` 前缀,不改代码。

### 5.4 import-linter 9 契约

`.importlinter`(9 个 `[importlinter:contract:...]` 段):模块图分层(shell > research > signal > data)、
tradable-seal 模块禁止被 `execution`/`alpha`/`experiment` 直接导入(`forbidden` 契约;意图是只经 `quant.strategy.contract` 的 `certify_tradable` 这扇门)、`alpha` 不能导入 `execution`、
`data` 不能导入 `experiment`、`alpha` 不能导入 `web`、battery-seal 模块只能被 `battery` 导入、
boot-seal 模块只能被 `boot_reconcile` 导入、`alpha`/`broker` 互不依赖、顶层子包无环。这是本仓阻止「平行抽象」偷偷长出反向依赖的机械闸门——
`replay_decisions` 用结构化 Protocol 而非具名类型正是为了不触犯其中一条(见
`src/quant/experiment/replay_decisions.py:37-41` 的 module-graph note)。

**你自己动手**:
```bash
uv run lint-imports
```

### 5.5 tests-as-spec

`tests/` 里的 adapter 契约测试(列顺序/tz/分页去重/`RiskManager` 的 reduce-only 敞口豁免)就是规格
本身,不是「验证已知行为」——改 adapter 先读它的测试。

### 5.6 beads / changelog 碎片

开放工作只认 beads(`bd ready --json` → `bd update <id> --claim` → 工作 → `bd close` +
`bd dolt push`)。任何触碰 `src/quant/**/*.py` 的 PR 都新增一个 `changelog.d/<ticket-or-#PR>.md`
碎片(模板 `changelog.d/_template.md`),而不是编辑 `docs/changelog.md`——2026-07-27 一天 7 次
rebase 换来的教训,细节见 `docs/onboarding/v05-to-v07-evolution.md` §三.⑨。聚合是手动的
`scripts/changelog_compile.sh`。

### 5.7 四段食谱

**加一个 vendor**:①`data/sources/<vendor>_src.py` 实现 `DataSource.fetch_bars`;
②核实该 vendor 的时间戳惯例(开盘/收盘?),写进 `tests/data/test_bar_timestamp_convention.py`
的参数化表(不确定就标 UNDOCUMENTED,不要猜);③`config/markets/<m>.yaml` 的 `data.source`
接进 `_SOURCE_BUILDERS`;④跑 `uv run pytest tests/data -q`。

**加一个 alpha**:①写一个 `AlphaDef`(`alpha/spec.py`)——它是**声明**不是实现:名字、
`formula`(`alpha/formulaic.py` 表达式,higher=more long)、`data_requirements`(需要哪些面板,
含书要用的 `"ohlcv"`)、`horizon`/`frac`/`n_trials`;②让某个 authoring source(`alpha/sources.py`)
返回它——generator / scouted / library / alpha-zoo 都只是返回 `list[AlphaDef]` 的函数;③交给
`experiment/alpha_queue.py::run_alpha`(或 `run_queue`),它按 provider registry 解析声明的数据、
编译 formula、跑标准 `run_experiment` 闸(IC/purged-CV/DSR/成本/市场结构)并记账本,按
`AlphaDef.content_id()` 幂等所以重复提交不会重复计 trial;④要**新数据轴**就在
`alpha/providers.py` 加一个 provider——**队列和闸不动**。

> **不要**为新研究实现 `Factor` ABC。那是旧的浅缝(src 里 6 个实现;第 7 个随 qs-6yyk.12(#698)迁到
> `research/pods/podF_preannounce_drift/`),
> 已在 `docs/architecture/index.md` 的 seam 健康地图上标为「可退役」。它不经过 alpha 队列,
> 因此不自动过闸、不自动记 `n_trials`——这正是它被让位的原因。既有实现保持原样。

**加一个 book**:①在 `papertrack/books.py` 写一个返回 `BookSpec` 的函数,声明 `moments`/
`universe`/`target_weights`(因果!)/风控旋钮;②注册进 `BOOK_REGISTRY`;③`certify_book` 生成
golden 决策序列(`research/golden/decisions/<name>.jsonl`);④过 dry-run 套件 → `book_e2e`
(`gap_bps` 在阈值内)→ 才谈 papertrack。

**加一个 venue**:①有 Nautilus 原生适配器 → 走 `BookStrategy` 直接驱动,配 `risk_engine=`
显式传帽(参考 `ib_node.py::build_ib_node_config`);②无原生适配器 → 实现 `BaseBroker`,经桥
(`broker_exec_client.py`)接成 Nautilus venue,走 `LiveEngine.tick`;③无论哪条路径,`quant kill`
的 `cancel_all()`/`flatten_all()` 都要能发现它的挂单(`open_orders()` 必须实现)。

---

## 6. 真实事故博物馆

每条 = 陷阱 + 它的守卫测试位置。全部来自本仓真实提交,不是假设的教学案例。

| 陷阱 | 是什么 | 守卫 |
|---|---|---|
| **幽灵股息** | `.baseline_cache` 里 SPY/QQQ/IWM/DIA 的 open 停在 vendor 原始价、close 已按 adjusted_close 重标,4y 窗口均值 +1.2%~+3.3%/天。三层根因:①vendor 侧 bug(已上游修好)②`ensure_remote_baseline`/`load_bars` 只增量补 head/tail,修复前写入的历史行从未重写③彼时没有任何 audit 断言能抓到这个漂移 | `audit_bars` 的 `ohlc_basis_consistency`(`data/quality.py:633`,median close→open > 50bps/天即 FAIL);`docs/onboarding/v05-to-v07-evolution.md` §三.①战例二(qs-3qyx,#582) |
| **left-labelled** | `quant.data.tick.aggregate` 的 `time_bars`/`tick_bars`/`volume_bars` 曾用**桶起点**打时间戳,与「收盘,(start,end]」约定矛盾 | `tests/data/test_tick_aggregate.py` 三条显式守卫锁死 `ts == 收盘`,永不 `== 开盘`(qs-uupk,#580) |
| **`set()` 迭代非确定性** | `us_diversified` 的 `_lowvol_momentum_blend` 迭代裸 `set`,浮点求和顺序随 `PYTHONHASHSEED` 漂移(~1e-17/权重),同进程内测试从未能看见(`PYTHONHASHSEED` 进程内恒定) | `quant replay-decisions` 的跨进程逐位比对(qs-x8s7,#572)当场抓到;修法 `sorted()` 遍历;`panel_view` 的 `_day_grid` 现在显式注明「day dedup 用 `set()` 但总在使用前排序」(`data/panel_view.py:68` `_day_grid`) |
| **跨架构 float 位差** | 同一段 CSV(sha256 验证逐字节相同),x86_64 Linux(fornax)与 ARM64 macOS 上 `pandas.read_csv` C 解析器对约 15% 的 open/high/low 解析出不同的最后一位 float64 比特 | `CsvBarStore._read_raw` 加 `float_precision="round_trip"`(委托给跨平台确定的 Python `float()`,qs-3qyx,#582) |
| **惰性 import** | `broker_exec_client._client_class()`/`overnight_etf.build_strategy_class()` 函数体内 import,只为绕开「不在模块顶层 import Nautilus」——代价是 mypy 在执行层基本失明(`-> Any` 一路) | `qs-jao4`(#575)把 `nautilus_trader` 提为硬依赖后系统性清除;当时记录的遗漏(`backtest/nautilus_engine.py` 7 处函数体内 Nautilus import)现已清零(2026-10 注:该文件剩余函数体内 import 均非 Nautilus),新代码不应再回潮 |
| **HALTED 冻出场** | 自动日内回撤断路器触发后 latch 到 `HALTED`——`HALTED` 拒绝一切,**连止损后的 reduce-only 平仓单都拒绝**,等于在最需要出场的时刻把仓位冻住了 | `TradingState` 改 latch 到 `REDUCING`(reduce-only 放行、加仓拒绝),`HALTED` 只保留给 `halt()` 的手动「停且冻」(qs-cyre,#591,核对 Nautilus `risk/engine.pyx` 实证) |
| **SELL 绕帽** | `max_position_pct`/`max_gross_exposure` 原被 `order.side == BUY` 包着,任何 `SELL`(含无持仓开空)完全绕过两个上限——默认配置下做空敞口事实无上限 | 改按 `_exposure_split()` 的 `opening_qty`(是否新增 `|net position|`)门控,`BUY`/`SELL` 对称受限(qs-243k,#592) |
| **决策匹配但从没成交** | v0.7 全流程验收 e2e(#594)的合成宇宙测试里,测试 book 声明的权重超过它自己声明的 `max_position_pct`,导致订单被**静默拒绝**、账本冻结——决策序列逐条看起来「对得上」,但从未真正成交 | 该测试新增显式断言防止「决策对得上但从没成交」的空转回归;这也是「比较决策序列而非收益」这条纪律本身的边界——决策相同不代表**执行**相同,还需要一层「决策是否真的落地成交」的断言 |
| **IBKR 10141 三次误诊** | 症状(连接反复被断)读起来像间歇性网络问题,先后被误诊为 pacing、data-farm 就绪问题,真根因是分页交易 API 免责声明未被接受(一个 headless 容器点不到的弹窗) | `VNC_PASSWORD=... scripts/ib_gateway.sh up paper` 暴露 VNC 一次性手动确认;完整误诊链见 `docs/onboarding/v05-to-v07-evolution.md` §二.2.3 |

---

## 参考索引

- 演进史(为什么长成这样):`docs/onboarding/v05-to-v07-evolution.md`
- ADR:`docs/adr/0002-*.md`(raw/bars/panel)、`0008-0011`(实盘路线/ledger/Nautilus 硬依赖/moments)
- 设计 spec:`docs/superpowers/specs/2026-07-28-{strategy-lifecycle-contract-design,
  parallel-abstraction-audit,moment-primitive-unification,cadence-invariant-panel-contract}.md`
- 术语 SoT:`CONTEXT.md`
- 关键源码:`src/quant/papertrack/books.py`、`src/quant/strategy/{contract,book_strategy}.py`、
  `src/quant/data/{panel,panel_view}.py`、`src/quant/experiment/{replay_decisions,book_e2e}.py`、
  `src/quant/execution/{engine,ib_node,risk,drift_attribution}.py`
