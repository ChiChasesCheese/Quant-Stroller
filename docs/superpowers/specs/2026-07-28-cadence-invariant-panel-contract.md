# Cadence 不变性契约:panel_view + 复权缝 + as-of 语义(设计)

**日期** 2026-07-28 · **状态** 提议 · **来源** qs-jcra · **前置** qs-r03j(ADR-0011,moment
原语)、qs-6gv8(bar 时刻约定)、qs-x8s7(决策序列 replay + 比对器,验收工具)

## 0. 这张设计票要解决什么

用户诉求的可测翻译(qs-jcra 原文):策略只声明**何时决策**(moments)与**需要什么视图**
(panel 契约);数据以什么节奏到达(日 bar / 1m bar / tick)是**执行环境的属性,不是策略的
属性**。对任一注册 book:若粗节奏数据可由细节奏数据精确聚合,则该 book 在两种节奏的源数据上
重放,在相同 moments 处产出的**决策序列逐条相同**——验收工具是 qs-x8s7 的
`replay_decisions`/`diff_sequences`。

本票只交付设计,不写实现代码(零 `src/` 改动),正面回答 5 个问题(§1–§5)+ 一张差异对照表
(§6)+ 派生实现票清单(§7)。

## 1. panel_view 构造契约

### 1.1 签名与两个消费者

```python
def panel_view(
    bars: Mapping[Symbol, pd.DataFrame],       # native-cadence per-symbol bars: [ts,o,h,l,c,v]
    moments: tuple[DecisionMoment, ...],        # WHEN — from moments_of(spec), ADR-0011
    fields: tuple[str, ...],                    # WHAT a book needs materialized (mark_fields
                                                 # when SessionMoment-only; else a field allowlist)
    *,
    adjustment_scale: Mapping[Symbol, pd.Series] | None,  # §2.2 — (code -> date-indexed scale)
                                                 # BORROWED from the same raw.py/panel.py factor
                                                 # the daily path already computed; None for
                                                 # crypto/fx (no split/div concept, §2.3)
) -> Mapping[str, pd.DataFrame]:                # field -> (moment x code) aligned panel
    ...
```

**纯函数**:给定相同的 `bars`/`moments`/`fields`/`adjustment`,两次调用输出逐位相同——同一个
纪律,`replay_decisions`(qs-x8s7)、`panel_fingerprint` 已经在决策序列层面践行,这里把它推到
panel 构造层面。

**两个消费者,同一个函数,不是两套实现**:

- **VectorEngine(批量)**:一次调用,`bars` = 整个历史窗口,`moments` = `moments_of(spec)` 算出
  的完整序列,一次拿到全部 field-panels。这是 `ohlcv_panels`/`us_ohlcv_panels`
  (`data/panel.py`)今天已经在做的事——`panel_view` 是它的推广:今天的 `ohlcv_panels` 可以
  理解成 `panel_view` 在 `bars` 已经是日频、`moments` 恒为一天一个 `SessionMoment(CLOSE)`
  这个特化下的实现。
- **BookStrategy/papertrack(增量)**:每根新 bar/tick 到达时,用**同一个函数**、同一份静态
  `moments` 声明,传入截至当下的 `bars` 缓冲区(`bars[:now]`),取回的"当下"那一行,必须与
  批量调用在同一行产出的值**逐位相同**——这不是需要新造一套证明的性质,是 `WeightFn` 已经
  强制的 `asof` 因果纪律(`papertrack/spec.py:22-25`,`assert_causal`)的直接推论:`panel_view`
  的任何一行只依赖 `bars` 中 `ts <= moment` 的行,批量和增量传入的前缀完全一样,输出就没有
  分岔的自由度。**因此这里不需要「两个实现 + 逐位相等守卫」——一个纯函数、不同窗口大小的调用,
  批量与增量自动一致**;需要的只是一条轻量回归测试(§4)钉住这个论证没有被后续改动破坏,而
  不是一整套 diff-table 闸门。

这与 ADR-0011 的判据一致但走向相反的结论:ADR-0011 发现 `SessionMoment`/`PeriodicMoment` 与
`EventMoment` 因为**触发机制不同**必须分叉实现;这里批量与增量只是**同一计算的两种窗口大小**,
判据要求的合并条件天然满足,不是需要被怀疑的假设。

### 1.2 真正需要「两个实现 + 一致性守卫」的地方:细→粗聚合子步骤

`panel_view` 的输入 `bars` 本身如果不是原生就在书需要的节奏上(书要日频决策,但源数据是
1m/tick),中间有一次**聚合**:细节奏 bars/ticks → 书需要的粗节奏 bars。**这一步,且只有这一步,
才是 ADR-0011 意义上「两个候选实现」的位置**:

- **实现 R(参照,批量路径用)**:`quant.data.tick.aggregate.time_bars`(现状,`qs-lve.11`)—— 
  纯 pandas,`VectorEngine`(研究闸)用它把细节奏数据聚合成书声明的节奏,便宜、可向量化。
- **实现 N(候选,执行路径用)**:Nautilus **BarType INTERNAL aggregation**(`architecture
  负责人 2026-07-28` notes 已用 nautilus-trader==1.221.0 核实:
  `BarType.from_str('X-5-MINUTE-LAST-INTERNAL').is_internally_aggregated() == True`)——
  `NautilusEngine`/`TradingNode` 已经拥有 `Clock` 与数据订阅,让 Nautilus 自己从 tick/quote 流
  现算粗节奏 bar,执行层不必再维护一份平行的聚合代码。**照单采用,不重实现**(qs-jcra notes)。

**两者必须证明聚合语义一致(扩展 `tests/data/test_bar_timestamp_convention.py` +
`tests/backtest/test_bar_timestamp_convention.py` 这两个 qs-6gv8 金丝雀测试文件到聚合路径,
不是另起新概念),核对维度**:

| 维度 | 实现 R(`time_bars`) | 实现 N(Nautilus BarType INTERNAL) | 状态 |
|---|---|---|---|
| bar 时间戳代表哪个时刻 | **bucket 起点**("left-labelled",见下方"发现") | `time_bars_timestamp_on_close=True`(收盘时刻) | **不一致 — 见下方发现,阻塞项** |
| 区间开闭 | 隐式 `[start, start+freq)`(`dt.floor(freq)` 分桶) | `time_bars_interval_type="left-open"` 即 `(start, end]` | **不一致 — 同一处根因** |
| 未完成桶处理 | `drop_partial=True` 默认丢弃未走完的最后一桶("no synthetic bars"、"a forming bar is not a bar" —— 模块 docstring 原话) | Nautilus 聚合器同样只在桶完整后才发出 bar(`DataEngineConfig` 默认行为) | 一致(两者都不发半根 bar) |
| 无成交区间 | 不产生行(`time_bars` docstring:"An interval with no trades produces no row") | 同样不产生行(Nautilus 聚合器不发送空 bar) | 一致 |
| OHLC 计算 | `open`=首笔价、`high`/`low`=极值、`close`=末笔价、`volume`=求和 | 同一套标准 OHLCV 定义 | 一致(标准定义,无自由裁量) |

**发现(本票核查中发现,不在原始取证里,但直接影响 panel_view 能否把 Nautilus 聚合当候选实现
接入)**:`src/quant/data/tick/aggregate.py` 的模块 docstring 第 18 行明文写着 "Bars are
**left-labelled** (``ts`` = start of the bucket)",`time_bars`/`tick_bars`/`volume_bars` 三个
函数一致地用桶的**第一笔成交时刻**作为 `ts`(`_ohlcv(group, ts)` 里 `ts` 来自
`t.groupby(buckets, sort=True)` 的桶键或 `g["ts"].iloc[0]`);`tests/data/test_tick_aggregate.py:62`
与 `:121` 的断言把这个约定钉死为测试合同的一部分("left-labelled (bar start)")。

**这与 qs-6gv8(PR #574,刚合入本 worktree 的父提交)钉死的仓库级约定直接矛盾**:CONTEXT.md
「bar 时刻」词条(见本文件 §6 引用)与 `book_engine`/`nautilus_engine` 的键约定都是**收盘时刻 +
左开右闭 `(start, end]`**,理由是对齐 `NautilusEngine` 的 `ts_init` 语义(防前视)。
`quant.data.tick.aggregate` 是 qs-6gv8 收尾时点名"未核实透传"的适配器之一(qs-6gv8 关闭记录:
"10 适配器未核实透传→后续票"),这次设计核查把它坐实为一个**具体的、已确认的不一致实例**——
不是理论风险。

**这不是本票要修的 bug**(零 `src/` 改动),但**必须在这里显式记录并派生成实现票**(§7 T1),
理由与 qs-6gv8 自己的纪律一致:「若发现现存不一致——那是一个发现,不是一个要顺手改掉的 bug」。
在 T1 修复(或显式声明一层归一适配)之前,**实现 R 不能被 panel_view 的批量聚合路径直接使用**
——用左标签的 bar 去和收盘时刻标签的 moment 网格对齐,是错位一根 bar 的具体发生场景,`qs-6gv8`
一直在警惕的正是这个类别。

**结论(呼应 ADR-0011 的判据结构)**:聚合子步骤的**声明**(把细节奏聚合成某个粗节奏,产出
`[ts,o,h,l,c,v]`)是一个概念,`R`/`N` 是它的两个**实现**,不假装合并成一份代码——这与
`SessionMoment`/`EventMoment` 「声明层统一、实现层分叉」的既有模式一致。**合并成立的前提是
先修 T1**,之后两者的一致性由一条扩展 qs-6gv8 canary 测试的 parity 测试钉死(§4)。

## 2. 复权缝(最硬的一块)

### 2.1 事实取证(不重测,引用已确证的结论;line 号已对照本 worktree 实际文件核实)

本仓复权其实是**两层叠加**,不是一层,取证要把两层都点名,否则 panel_view 会漏接一层:

1. **raw→bars 层,vendor 复权(主层)**——`src/quant/data/raw.py`:`basis="adjusted"`(默认)
   时,`scale = adjusted_close / close`(vendor 原始收盘价的比值,`:113-114`),`open/high/low`
   按同一个 `scale` 重标(`:17` 模块 docstring:"open/high/low rescaled by the same"),`close`
   直接取 `adjusted_close`(`:119`)。这是拆股/分红/spinoff 折算的**主发生地**,因子来自 vendor
   自己报的 `adjusted_close`,不是我们推断出来的。
2. **bars→panel 层,artifact 修复(qs-yhs1,第二层、独立于第一层)**——`src/quant/data/panel.py`:
   `repair_adjustment_artifacts`(`data/artifacts.py:83-`)用 close+volume 证据,把**未被第一层
   捕捉到的残留调整泄漏**(MO 类 spinoff 幻影跳空)按日修复,产出 `(date x code)` 的浮点乘子
   `price_scale`(`repaired_close == close * price_scale`);`_rescale_prices`
   (`data/panel.py:119-127`)把**同一个** `scale` 应用到 `open/high/low`(`volume` 除外——它是
   股数不是价格,`:125`)。`us_ohlcv_panels`(`data/panel.py:167-226`)、`_raw_basket_panels`
   (`:130-164`)都严格按「先按 PIT 成员掩码/清洗、再套用 `_rescale_prices(panels[f], scale, f)`
   逐字段」这个顺序组装,四个价格字段**共享同一个 `scale` 变量**,不是分别计算。
3. `data/sources/ib_source.py` 全文 `grep -c -i "adjust"` = **0**——IB 日内数据是 as-traded
   原始打印,上述两层机制**都没有对应的输入**(没有 vendor `adjusted_close` 列、也没有可复用
   现成的按日修复証据除非借用 EODHD 同名代码同日期的量能)。tick 数据(无论来源)同理,天然
   是原始价。
4. Nautilus **零复权机制**(qs-jcra notes:全包 grep,仅 IB 期权定价的 dividend 输入透传,与 bar
   调整无关)——复权缝**不存在借用 Nautilus 的选项**,必须自建。

**推论**:对股票,任何跨越除权除息日的「日 bar vs 细节奏聚合」比对,如果细节奏一侧不经过
**两层复权**(vendor 折算 + qs-yhs1 残留修复),必然产生虚假分歧——这不是聚合实现的 bug,是
两侧站在不同的复权基准上比较,属于比较方法错误,不是 panel_view 的缺陷。qs-3qyx 记录的
`.baseline_cache` 幽灵股息正是一个具体实例:该缓存由 `ensure_remote_baseline()`/`load_bars(...,
store=CsvBarStore())`(CLAUDE.md「Offline baseline」节)灌入,**绕过了 `data/panel.py` 的第 2
层**——这不是巧合,是「有多条读路径、只有一条走了完整两层」这个具体机制问题的直接证据。

### 2.2 复权因子的位置与应用层

**决定**:复权因子**只在 `data/raw.py`(第 1 层,vendor 折算)与 `data/panel.py`(第 2 层,
qs-yhs1 残留修复)这两处**持有和应用,`panel_view` 的细节奏聚合子步骤(§1.2 的 R/N)**永远
产出 as-traded 原始价的粗节奏 bar**——聚合本身(把 1m 的 OHLCV 累计成日 OHLCV)是一个**价格
无关的算术操作**,不应该、也不需要知道复权。复权在**聚合之后**、`panel_view` 返回给调用方
**之前**,复用已有的两层机制作为显式后处理步骤,而不是为细节奏路径另写第三套复权代码:

```
raw_fine_bars(IB/tick, no vendor factor available)
  → [聚合:实现 R 或 N,§1.2]
  → raw_coarse_bars(as-traded,book 声明的节奏)
  → [借用第 1 层:按 (code, 该 coarse bar 的交易日) 查 raw.py 同一条 vendor 折算流水算出的 scale_1]
  → [复用第 2 层:_rescale_prices(field, scale_1, name) 逐字段应用,再视需要过一遍
     repair_adjustment_artifacts 的残留检测(它本来就是设计成对已经过第 1 层的 close 序列生效)]
  → adjusted_coarse_bars
```

**因子来源,说清楚"借用"两个字的准确含义**:IB/tick 侧没有自己的 vendor `adjusted_close`,
所以第 1 层的 `scale` **不是从 IB 数据反推的**,而是从同一个 `(code, date)` 上、EODHD/raw
管线已经算出来的那条 `scale` 序列**原样查表借用**——这与 §2.1 的推论直接呼应:两条路径本来
就该描述同一段历史,借用同一因子源不是作弊,是"这就是同一份历史的同一个复权事件"这句话的
字面意思。**必须应用到 open/high/low/close 全部四个价格字段,volume 不动**——这正是
`_rescale_prices` 已经在做的事(`name == "volume": return field`,`:125`),`panel_view`
直接复用这一个函数,不重新实现"哪些字段该乘、哪些不该乘"这条规则,理由见 §2.4。

**为什么这个顺序是对的,而不是反过来(先复权 tick,再聚合)**:复权因子是**逐日**粒度的公司
行动事件(拆股/分红/spinoff 生效在两个交易日之间的边界,不是日内任意时刻);对 tick 逐笔复权
在数学上等价于对聚合后的日 bar 复权(同一个乘子对同一天的所有 tick/bar 是常数),但工程上更
昂贵(要在最细粒度上做浮点乘法)且没有必要——先聚合、后复权,复权只需要在粗节奏的行数上做一次。

### 2.3 除权日当天的 moment:诚实豁免

**结论(采纳票据允许的诚实边界)**:**股票日内暂不支持跨越除权除息日当天的 cadence 不变性
比对,显式豁免并写明理由**,不假装无缝。具体表述:

- 复权乘子按**交易日**分段(ex-date 前一个值、ex-date 起另一个值),这本身不是问题——只要
  比对窗口不包含 ex-date 当天,两侧(日频面板路径、细节奏聚合路径)用同一个按日索引的乘子表,
  结果逐位一致。
- **豁免的具体范围是 ex-date 当天本身**:如果一本书的某个 `moment` 落在 ex-date 当天的盘中
  (例如 `PeriodicMoment` 每 15 分钟一个决策点,而这一天有拆股生效),粗节奏聚合路径需要知道
  "这一天的乘子对盘中不同时段是否统一"——工程上我们的乘子表**没有日内分辨率**(EODHD 只给
  每日一个 `adjusted_close`),所以无法诚实地回答"这一天 10:30 的价格应该乘哪个因子"。**不
  编造盘中乘子插值,直接豁免**:cadence 不变性测试的 book×窗口选择必须避开已知 ex-date(§4
  的 fixture 构造纪律),含有 ex-date 的窗口标记为 `xfail`(理由:不支持日内跨除权日比对,
  参考本节)。
- 这个豁免**只影响股票/等价市场**(有拆股分红的资产);crypto/fx 没有这类公司行动,`adjustment
  = None` 时上面这条豁免不适用——这些市场理应拿到**无豁免、全绿**的不变性测试(见 §4)。

### 2.4 同面板字段间基准一致性(qs-3qyx 的发现,吸收进本设计)

qs-3qyx 记录了一个更硬的事实:即使不跨节奏比较,**同一份日频面板内部** `open` 与 `close`
两列都可能隐含不同的复权基准(`.baseline_cache` 里 SPY/QQQ/IWM/DIA 的幽灵股息,隔夜收益
+1.2%~+3.3%/天的 artifact)。这不是"跨源"问题,是"同源但不同列走了不同调整路径"的问题——
qs-jcra 设计复权缝时必须把这一条也钉进契约,否则细节奏聚合路径即使做对了,也可能被一个本身
就有内部矛盾的日频面板基准比下去,而错误会被错误地归因到聚合实现头上。

**契约要求(架构负责人已裁决为不可豁免的一档)**:`panel_view` 返回的 field-panels,**任何
两个价格字段(open/high/low/close)对任意 code、任意日期,隐含的复权乘子必须相等**(定义:
`implied_factor(field, code, date) = raw_field(code, date) / adjusted_field(code, date)`,四个
字段在同一天的值应相等到浮点精度)。这条一致性断言**本身不允许豁免**——唯一允许存在的豁免
档是 §2.3 的「股票日内跨除权除息日」;"同面板内 OHLC 基准互不一致"任何时候都是 FAIL,不因
市场、不因窗口而软化。这条契约的**执行位置**是 `audit_panels`(`data/quality.py:459`)新增
一条 `panel_field_basis_consistency` 检查(FAIL 级)——qs-3qyx 已经把这条列为它自己的验收项
之一("加 audit 断言…让这类问题下次在入口被抓");本设计确认这条检查的位置(`audit_panels`,
不是 `audit_bars`——后者审计单标的单一 df,前者审计跨字段的 `Mapping[str, pd.DataFrame]`,
基准一致性天然是跨字段性质),以及它在两条机制上的复用点:凡是走过 `_rescale_prices`(§2.2)
的路径,四字段本该天然一致——这条 audit 断言存在的意义正是**独立验证**这一点在真实数据上
成立(qs-3qyx 抓到的 `.baseline_cache` 案例证明"理论上该一致"与"实际一致"之间是可以出现
裂缝的,原因是有旁路完全没走 `_rescale_prices`)。它在 cadence 不变性测试里的角色:**任何
cadence 不变性比对开始之前,先跑 `audit_panels`,FAIL 则拒绝比对**(与 panel_fingerprint
拒绝跨面板比较是同一层次的"先决条件检查",不是比对逻辑本身的一部分)。这条不是本票交付
(qs-3qyx 已经开着,见 §7——本票不重复开票,只在此确认它是本契约的前置依赖)。

## 3. as-of 语义

**决定:已完成 bar,不是部分 bar——两侧(VectorEngine 批量、Nautilus/papertrack 增量)同一种。**

**理由**:

1. **与 qs-6gv8 的 bar 时刻约定直接对齐**:bar 的 `ts` 代表**收盘**时刻,区间左开右闭
   `(start, end]`。一个 moment 落在 15:55、而细节奏源里 15:55 那根 1m bar 覆盖 `(15:54,
   15:55]` 还没有收盘价可言(bar 在 15:55 整才闭合并产生 `ts=15:55` 这一行)——"部分 bar"要
   回答的是"这根还没闭合的 bar,现在的 OHLC 是什么",这需要凭空构造一个尚未存在的收盘价,
   等价于用未来信息的一个近似值冒充已实现值。
2. **`quant.data.tick.aggregate` 已经把这条纪律写成代码,不是本票新发明**:模块 docstring
   明文「A forming bar is not a bar」,`drop_partial=True` 是默认值——细节奏聚合器本来就拒绝
   发出未走完的桶。`panel_view` 的 as-of 规则只是把这条已经存在于聚合层的纪律,原样推广到
   "moment 能看见哪一行"这个更上层的问题,两处应该是同一个答案,不是两个概念。
3. **与 `ts_init` 语义、ADR-0011 §6 一致**:`TimerMoment` 的触发时刻由 `Clock` 按墙钟推进,
   `EventMoment` 记录的触发时刻是数据被 `ts_init` 排序后派发给策略回调的那一刻——两种情况下,
   "此刻能看见的最新数据"都是"已经被系统认定可用(`ts_init <= moment`)的最后一条",不是
   "正在形成、`ts_init` 还没打上的那一条"。
4. **与 `WeightFn` 既有的 `asof` 因果纪律天然一致**:`spec.target_weights(panel, asof, field)`
   的既有契约是"只读 index <= asof 的行"(`papertrack/spec.py:22-25`);"已完成 bar"规则只是
   把这条约束**再往前推一步**——不仅"不能读 `asof` 之后的行",连"`asof` 当行本身,如果那根
   bar 尚未真正闭合,也不能读"。今天 `SessionMoment` 的 `ENTRY_INSET`/`EXIT_INSET`(收盘前
   5 分钟决策、开盘后 1 分钟决策)已经是这条规则的一个具体实例:决策时刻本来就被有意设在
   bar 真正闭合**之前**一小段,用途正是"避免用一根还没走完的 bar 的收盘价做决策"这个物理
   现实——本设计只是把这个已经存在的直觉,写成 `panel_view` 层面统一的、显式的规则,而不是
   继续让它只隐含在两个 inset 常量里。

**具体规则**:给定 moment `M`(UTC),`panel_view` 在 `bars` 里对每个 code 找到满足 `ts <= M`
的**最后一行**(该行的 `(start, end]` 区间已经把 `M` 包含在内或早于 `M`)作为该 moment 的可见
数据;严格早于 `M` 的所有历史行同样可见(供 lookback 窗口用);晚于 `M` 的行不可见。这与
`mark_dates`(`experiment/replay_decisions.py:145-155`)今天已经在做的"每个 mark field 都必须
有该日期"的交集逻辑是同一个精神在细节奏上的推广,不是新规则。

## 4. 不变性测试的形状

### 4.1 CI 进哪些 book × 节奏对 × 样本(hermetic)

复用 `BOOK_REGISTRY`(`papertrack/books.py:161`)与 qs-x8s7 的比对器(`replay_decisions`/
`diff_sequences`),**新增维度是节奏对**:

| book | 市场 | 复权豁免适用? | 节奏对 | CI 状态 |
|---|---|---|---|---|
| `us_diversified` | us.stock | 是(§2.3) | 日频面板 vs (1m 聚合→日频,避开已知 ex-date 窗口) | **绿**(窗口选取纪律见下) |
| `overnight_etf` | us.stock | 是(§2.3) | 同上 | **绿**(同上;若样本窗恰好含 ex-date,`xfail`,理由引用 §2.3) |
| 一本 crypto book(需新增最小 fixture,不在 `BOOK_REGISTRY` 今日成员里,派生实现票产出) | crypto.spot | 否(§2.3 结论:crypto 无复权豁免) | 日频面板 vs (1m 聚合→日频) | **绿,零豁免**——这是本契约唯一一条"完全无例外"的行,专门防止"cadence 不变性从来没有真正无条件通过过"这种情况被复权豁免长期掩盖 |

**fixture 构造纪律**:hermetic、`.baseline_cache` 量级(参考现有 `-m baseline_data` 标记的
惯例)、样本窗**显式选择不跨越已知 ex-date**(us 两本书);细节奏源用确定性合成数据或
`.baseline_cache` 现有的 1m 数据窗口截取,不联网。

### 4.2 豁免如何显式表达

原样复用 `tests/papertrack/test_dryrun_book_suite.py:58-64` 已经落地的 `_KNOWN_FINDINGS`
模式——一个 `dict[str, str]`,键是 `BOOK_REGISTRY` 的 book 名(该文件的键只按 book 名,因为
一本 book 只在一条固定路径上跑;本契约的 CI 矩阵多了"节奏对"这一维,键需要推广成
`tuple[book_name, cadence_pair]`),值是**必须**指向一次已完成诊断的理由字符串,不是临时占位:

```python
#: 已诊断、写死理由的豁免——不是阈值放宽,不是静默 skip。任何一条 xfail 意外转绿都是信号:
#: 说明复权缝/聚合实现已经进步到能处理这个案例,该删除对应条目并在 PR 里说明(同
#: tests/papertrack/test_dryrun_book_suite.py 模块 docstring 定的规矩)。
_KNOWN_CADENCE_EXEMPTIONS: dict[tuple[str, str], str] = {
    ("us_diversified", "1m_to_daily"): (
        "股票日内 cadence 不变性暂不支持跨除权除息日窗口 — 见 "
        "docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md §2.3; "
        "转绿 = 复权缝已支持日内跨 ex-date,删除本条并核实"
    ),
}
```

对应的 `xfail` 标记必须 `strict=True`(转绿即失败,提示"数据/实现已变,该删除这条豁免了"),
不是悄悄 `skip`。crypto 一行**不出现在这个字典里**——没有豁免可挂,这是故意的:一旦 CI 里
"全是 xfail、零真绿"的不变性测试,本身就是一个需要被看见的信号,不是可以接受的稳态。

### 4.3 与 qs-x8s7 比对器的关系

不新造比对器。两条节奏路径各自产出的 `field-panels` 先各自喂给同一个 `spec` 跑
`replay_decisions`,再用 `diff_sequences(seq_from_daily, seq_from_aggregated,
weight_atol=0.0)` 比较——`panel_fingerprint` 天然区分"这两份 panel 是不是同一份数据",
不需要新的比对原语,cadence 不变性就是"用两份不同构造来源、但理论上应描述同一段历史的面板,
各自 replay,决策序列必须逐条相同"这句话本身的直接落地。

## 5. 性能边界

**直接引用 ADR-0011 §"研究闸在 tick 尺度上的实测"(不重测,数据来源已在该 ADR 核实并存档)**:

| 数据量/标的 | VectorEngine(20 标的,5 折) | NautilusEngine(1 标的) | 比值 |
|---|---|---|---|
| 2,500(日频等价) | 11.08ms | 106.30ms | 9.6x |
| 25,000(分钟等价×10) | 39.59ms | 860.44ms | 21.7x |
| 100,000(秒等价×40) | 138.58ms | 3,938.12ms | 28.4x |
| 500,000(tick 等价×200) | 649.90ms | 36,991.19ms | 56.9x |

比值随数据量单调恶化(9.6x→56.9x),`NautilusEngine` 单次 `.run()` 超线性(200x 行数、348x
耗时)。换算成研究闸预算:2000 次诚实 trial × 20 标的,`VectorEngine` 在 500k 行/标的尺度
≈22 分钟;`NautilusEngine` 同样次数覆盖全部 20 标的≈114 小时——**研究闸在 tick 数据量上跑
不动,不是慢一点**。

**分工(本票的直接结论,不是重新推导)**:

- **研究闸(`VectorEngine`)永远跑聚合后的节奏**——`panel_view` 喂给 `VectorEngine` 的
  `bars` 必须已经是书声明的 `moments` 对应的粗节奏(通过 §1.2 的实现 R 预聚合),不允许把
  原生 tick/1m 数据直接摊给研究闸"反正向量化会很快"——上表证明即使是"日频等价"量级,
  `NautilusEngine` 已经比 `VectorEngine` 慢 9.6x,到 tick 等价量级差距只会更大,`VectorEngine`
  本身虽然快,但研究闸的"快"来自于它读的数据量本来就小(粗节奏),不是因为向量化本身能抵消
  tick 尺度的数据量。
- **执行闸(`NautilusEngine`/`TradingNode`)是唯一允许跑原生细节奏的地方**——这正是
  `EventMoment` 被设计为只能在执行层实例化(ADR-0011 §4 Q1 结论)的原因;`panel_view` 的
  细节奏聚合子步骤在执行侧用实现 N(Nautilus 原生聚合),因为执行侧的 tick/quote 流本来就要
  经过 Nautilus 的订阅机制,没有额外代价。
- **cadence 不变性 CI 测试本身必须只在聚合后的、小体量的 hermetic fixture 上跑**(§4.1)——
  不是在真实 tick 规模上验证"聚合数学是对的",那件事由更小的、针对聚合函数本身的单元测试
  (T3,见 §7)覆盖;CI 里的不变性测试验证的是"两条已经聚合好的路径,decision sequence 是否
  一致",而不是"聚合在 tick 规模下是否够快"——性能边界与正确性边界是两个不同的判据,不要
  用同一个测试回答两个问题。

## 6. 差异对照表闸门:「日频面板路径」vs「细节奏聚合路径」

沿用 ADR-0011 的判据(Sandi Metz《The Wrong Abstraction》——先证明"合并"成立,不预设它成立)。

| 维度 | 日频面板路径(`ohlcv_panels`/`us_ohlcv_panels`,`data/panel.py`) | 细节奏聚合路径(细节奏 bars/ticks → §1.2 聚合 → 粗节奏) | 能否吸收进「同一个 panel_view 契约」? |
|---|---|---|---|
| bar 时间戳代表哪个时刻 | 已由 qs-6gv8 钉死:收盘时刻,`(start,end]` | 实现 N(Nautilus)一致;实现 R(`quant.data.tick.aggregate`)**当前不一致**(§1.2 发现,T1 待修) | **能,修完 T1 后**——两条路径本质上要求同一个约定,不一致是 bug 不是设计分歧 |
| 复权基准 | 两层已复权:`raw.py`(vendor `adjusted_close/close` 折算)+ `panel.py`(qs-yhs1 `repair_adjustment_artifacts`/`_rescale_prices` 残留修复) | 原生 as-traded,两层都没有(IB/tick 全零复权,§2.1) | **能,通过 §2.2 的"借用同一 (code,date) 因子源 + 复用 `_rescale_prices`"这一步吸收**——不是两个概念,是同一复权因子在两条路径上的应用时机不同(面板路径在更上游就应用过;细节奏路径需要本设计新增的显式后处理步骤,但复用**同一个函数**而非重新实现) |
| PIT/成员掩码 | `SP500Universe` 逐日成员掩码,天然存在(`data/panel.py:203` `us_ohlcv_panels`) | 细节奏源(IB/tick)原生**没有**成员掩码概念——一个 code 今天在订阅,不代表它在历史某天是指数成员 | **能,但需要显式一步**:聚合出的粗节奏 panel 必须复用同一个 `SP500Universe.membership_matrix`(按日期索引)做 `.where(members)`,不能省略这一步就直接比较——省略会让细节奏路径"看起来" survivorship-biased(样本比日频面板宽),制造假分歧 |
| OHLC 计算口径 | 来自 vendor 自己的日线打印(EODHD 官方日 OHLCV,可能含开/收盘拍卖的官方撮合价) | 算术聚合(首笔价/极值/末笔价/求和) | **理论上不总能吸收,记录为已知的、可能的小幅偏差来源**:vendor 官方日线的 open/close 有时来自交易所的开盘/收盘拍卖机制(auction print),不是当天第一/最后一笔连续竞价成交,两者在流动性好的标的上通常一致到基点级别,但不保证逐笔位对齐。这条**不在本设计范围内消除**——cadence 不变性测试的 `weight_atol` 若因这个原因需要从 0 松动,必须在实现票里给出具体数字与理由(呼应 `diff_sequences` 的既有纪律:放宽容差从来不是默认值) |
| volume 语义 | vendor 日线 volume(可能含盘前盘后、暗池等其官方口径决定是否计入) | 聚合路径只对被喂入的 tick/1m 数据求和(取决于 IB 订阅的是否只是常规时段) | **能吸收,但要求订阅范围与 vendor 口径对齐这一前提**——volume 本身在大多数 book 里只用于成交量筛选/audit,不直接进决策权重(`WeightFn` today 不读 volume),所以这条差异对 cadence 不变性的决策序列比对没有一等影响,但对 `audit_panels` 的量能类检查(`panel_real_jump` 等)有,值得在实现票里显式核对一次 |

**表格结论**:5 个维度里,1 个是**当前的真实 bug**(bar 时间戳,T1 修复即消失),3 个能显式
吸收进 `panel_view` 契约的"聚合之后再复权/再掩码"这一步(不是回避,是本设计新增的具体后处理
子步骤),1 个(OHLC 逐笔口径的 auction-print 细节)是记录在案、可能需要极小容差但不预先假设
数值的理论差异——**结论:「日频面板路径」与「细节奏聚合路径」应该是同一个 `panel_view` 契约的
两个实现,不是两个概念**;唯一挡在"能不能合并"前面的不是设计分歧,是一个已确认、待修的实现
bug(T1)。

## 7. 派生实现票(依赖顺序)

```
T1 qs-uupk(阻塞 T2/T3/T5/T6)
 ├─▶ T2 qs-v1nr(阻塞 T7)
 ├─▶ T3 qs-l8e2(阻塞 T5/T7)
 └─▶ T6 qs-6vwx(阻塞 T7,可并行于 T2/T3)
      qs-3qyx(已开,独立并行,阻塞 T5)
T2,T3,qs-3qyx ─▶ T5 qs-spuj(阻塞 T7)
T2,T3,T5,T6,qs-x8s7(已交付)─▶ T7 qs-uou4(CI 主体,收口)
```

已按此依赖图 `bd create` 落地并用 `bd dep` 接线(见 `bd dep tree qs-uupk` / `bd dep tree
qs-uou4` 核实无环)。

- **T1(`qs-uupk`) · 修 `quant.data.tick.aggregate` 的 bar 时间戳基准**——当前 left-labelled(桶起点),
  与 qs-6gv8/CONTEXT.md 钉死的收盘时刻 `(start,end]` 约定矛盾(§1.2 发现)。验收:三个聚合
  函数(`time_bars`/`tick_bars`/`volume_bars`)的 `ts` 改为桶终点(闭合时刻);
  `tests/data/test_tick_aggregate.py` 的断言随之更新(**不静默改测试让它变绿** —— PR 描述里
  写明这是把实现改到符合已钉死的约定,不是反过来把约定改成迁就实现);影响范围排查:
  `grep -rn "time_bars\|tick_bars\|volume_bars" src/ tests/` 找出所有调用方,确认没有依赖
  旧的"起点标签"语义。P1,阻塞本清单几乎所有后续票。

- **T2(`qs-v1nr`) · `panel_view` 落地(批量路径)**——`data/panel.py` 新增 `panel_view` 函数(§1.1 签名),
  `ohlcv_panels`/`us_ohlcv_panels` 保持不变(它们是 `panel_view` 在"日频、`moments` 恒为
  `SessionMoment(CLOSE)`"下的既有特化,不强制重写);新函数服务未来需要非日频粒度的调用方。
  验收:一条回归测试证明"批量调用 `bars[:T]`"与"逐行增量调用累积到 T"在若干 T 上逐位相同
  (§1.1 的论证钉成代码)。依赖 T1(聚合子步骤的时间戳基准要先修对)。

- **T3(`qs-l8e2`) · 聚合子步骤双实现 + parity 测试**——把 `time_bars` 推广支持 `PeriodicMoment.every`
  任意值(不止 `"1min"`/`"1s"` 两档字面量);引入 Nautilus BarType INTERNAL 聚合作为实现 N
  的最小可运行原型;写一条 canary parity 测试,**直接扩展**已有的两个 qs-6gv8 金丝雀测试文件
  ——`tests/data/test_bar_timestamp_convention.py`(逐 adapter 时间戳归一化,加一个"聚合器"
  case)与 `tests/backtest/test_bar_timestamp_convention.py`(`BarDataWrangler`/`book_engine`
  键约定),而不是另起一份新文件——在同一份合成 tick fixture 上比较 R/N 的输出,§1.2 表格
  五个维度逐条断言。依赖 T1。

- **qs-3qyx(已开,不重复创建)· 复权基准修复 + 同面板字段一致性 audit**——本设计 §2.4 确认
  它是本契约的前置依赖,不新开票,只在此显式连线依赖关系。

- **T5(`qs-spuj`) · 复权缝落地**——`panel_view` 的聚合后处理步骤(§2.2):按 `(code, 交易日)` 查找 `raw.py`
  同一条 vendor 折算流水已经算出的 `scale`,复用 `data/panel.py:_rescale_prices` 对聚合出的
  粗节奏 OHLC 四字段应用同一乘子(不重新实现该函数);显式实现 §2.3 的 ex-date 豁免判定
  (fixture/窗口选择时排除已知 ex-date,而不是运行时静默跳过);`audit_panels` 接上 qs-3qyx
  交付的一致性检查(`panel_field_basis_consistency`,**不可豁免**,§2.4)作为 cadence 不变性
  测试的前置闸。依赖 T1、T2、T3、qs-3qyx。

- **T6(`qs-6vwx`) · as-of 语义断言测试**——把 §3 的"已完成 bar"规则写成一条参数化断言测试(风格同
  qs-6gv8 的金丝雀测试):给定一个 moment 和一份细节奏 bars,`panel_view` 返回的可见行必须
  是 `ts <= moment` 里的最后一行,且该行必须"已闭合"(不存在部分构造的 OHLC)。依赖 T1
  (as-of 的"已完成"定义本身依赖时间戳基准已经正确)。

- **T7(`qs-uou4`) · 不变性测试落地(CI 主体)**——§4 的完整测试矩阵:`us_diversified`/`overnight_etf`
  的日频 vs 1m-聚合-到-日频对比(带 §4.2 的 `_KNOWN_CADENCE_EXEMPTIONS` 豁免表)+ 至少一本
  crypto book 的零豁免全绿对比;复用 `replay_decisions`/`diff_sequences`(qs-x8s7,已交付,
  不重新实现)。依赖 T2、T3、T5、T6 全部落地。这是本设计不变量第一次真正跑红跑绿的落点。

## 参考

- `docs/adr/0011-decisionmoment-unifies-time-cadence-becomes-constructor.md`
- `docs/superpowers/specs/2026-07-28-moment-primitive-unification.md`
- `docs/adr/0002-data-stages-raw-bars-panel-not-lake-layers.md`
- `CONTEXT.md`「bar 时刻」「复权基准」「moment」「cadence」「decision sequence」词条
- `src/quant/papertrack/spec.py`(`WeightFn`/`BookSpec`/`Schedule`)
- `src/quant/data/panel.py`(`ohlcv_panels`/`us_ohlcv_panels`/`Panel`/`UniversePanel`)
- `src/quant/experiment/replay_decisions.py`(qs-x8s7,决策序列比对器)
- `src/quant/data/tick/aggregate.py`(`time_bars`/`tick_bars`/`volume_bars`,§1.2 发现的
  时间戳不一致所在)
- `src/quant/data/quality.py`(`audit_bars`/`audit_panels`,§2.4 一致性检查落点)
- `src/quant/strategy/contract.py`(`SessionAnchor`/`DecisionMoment`/`moments_of`)
- qs-jcra、qs-6gv8、qs-r03j、qs-x8s7、qs-3qyx、qs-uci7、qs-x7u0(相邻票,关系见 qs-jcra
  描述「与相邻票的关系」节)
