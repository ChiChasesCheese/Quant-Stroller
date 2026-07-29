# ADR-0010 · Nautilus 设为硬依赖,并逐个退役平行抽象

**状态** 已接受 · **日期** 2026-07-28 · **承接** ADR-0008(实盘走 Nautilus 而非 LEAN)

## 背景

ADR-0008 选定 Nautilus 作为实盘/事件驱动路线,但把它留在 `[nautilus]` extra 里,理由是
「核心安装保持轻量」。2026-07-27/28 接入 IBKR 的过程给了这条决定一次实测。

**「可选」的代价,三处实证:**

- `broker_exec_client._client_class()` —— 惰性类工厂,**只为了不在模块顶层 import**
  (取证更正,qs-jao4:本行原写 `ib_source._client_class()`,`ib_source.py` 里没有这个函数,
  真实位置是 `execution/broker_exec_client.py:129`);
- `overnight_etf.build_strategy_class()` —— 同样的花招,第二次;
- `ib_node.py` 通篇 `-> Any` —— 签名里不能出现 Nautilus 类型,**mypy 因此在执行层基本失明**,
  而那恰是最该被检查的一层。

三处都不是设计,是**规避**。

**「可选」买到的:** CI 本来就装 `--extra nautilus`;实际使用者只有 fornax 和一台 mac。
轻量核心安装**没有消费者**。

## 决定

1. **`nautilus_trader` 从 extra 提为硬依赖。** 惰性工厂改回正常的类与签名,mypy 重新覆盖执行层。
2. **逐个审平行抽象**,判据是「**删掉它,Nautilus 能否原生做到,代价是什么**」——
   不是「它看起来重复」。

## 平行抽象清单与初判

| 抽象 | 判断 | 依据 |
|---|---|---|
| `VectorEngine` | **留** | 实测 5.6ms(20 标的 × 5 折 purged-CV)vs NautilusEngine 417ms(**1** 标的)= **74x**。研究闸必须便宜到能诚实跑几千次,否则 `n_trials` 开始撒谎——**那比慢严重得多** |
| `BookSpec` | **留** | 声明式,驱动全部三个引擎;是「一份定义多种执行」的载体 |
| `Symbol` | **留** | Nautilus 不建模 `cn.stock` 一类市场分类 |
| `core.types.Order` + 状态映射 | **留**(qs-df69 裁决,2026-07-28) | 映射表是**单向窄化翻译**(1 个生产调用点 + 完全性测试兜底),不是「同一件事两套模型」——下方 2026-07-28 补节更正了本行原判断的依据 |
| `BaseBroker` + Nautilus 桥 | **留,且是一等公民** | 见下节——不是过渡物 |
| `LiveEngine` | **收窄(不退役),长期与 `BookStrategy` 并存**(qs-df69 裁决,2026-07-28) | 与 Nautilus 执行引擎职责部分重叠(`rejected` 可见性有原生对应),但可支付性裁剪/Protections/fail-closed boot reconcile 是 Nautilus 原生真空;瘦身为「`BaseBroker` venue 专用执行壳」,按 venue 能力与走 Nautilus 原生适配器的 `BookStrategy` 路径分岔,不收敛成一条。详见 `docs/superpowers/specs/2026-07-28-parallel-abstraction-audit.md` |
| `order_state.py` 状态转移机 | **保留其机制,不并入 Nautilus 的状态机**(qs-df69 裁决,2026-07-28) | 域内规则闸(判「我们 7 态内这个转移合法吗」)与 Nautilus 的跨系统聚合状态机语义不同构;`InFlightBarrierError` 的拒绝式并发控制是有意保留的本仓特性,不是历史遗留。同一份 spec 里的 `EXPIRED` 缺员(qs-2c17)已裁「补」,`PENDING_CANCEL`/`PENDING_REPLACE` 因零生产者暂不扩 |

## `BaseBroker` 的定论(2026-07-28 补)

初判把它列为「疑似退」,理由是那座桥看起来和状态映射表是同一症状。**这个判断错了**,
正确的结构是:

```
              Strategy(只认 BookSpec)
                      │
              Nautilus 执行层
            ┌─────────┴─────────┐
   原生适配器                BaseBroker + 桥(#550)
  IB / OKX / Binance        Deribit / Alpaca / 未来的
```

**对策略完全一样。** Nautilus 有原生适配器就用它;没有的用 `BaseBroker` 实现,经桥变成一个
Nautilus venue。这不是权宜——**Nautilus 永远不会覆盖所有场所**,而我们需要的恰好包括它没覆盖的:
~~Deribit 无原生适配器,而 crypto 期权 sell-vol pod(qs-y1na)必须走它~~ **这行判词已被证伪,
见下面 qs-lwdv 补节——Deribit 原生适配器 1.222.0 起就存在,而且期权覆盖不是零。**

所以 `BaseBroker` 是**扩展点**,和四个 ABC 缝同性质;桥是它接入 Nautilus 的适配器,不是债——
但 Deribit 这一格具体走桥还是走原生适配器,现在是一个需要权衡的选择,不是别无选择。

~~真正该退的仍然是状态映射表那一类:同一个概念两套模型。~~ **这句话本身也被证否了
(qs-df69,2026-07-28 补,见下节)**——桥和映射表**都**是翻译,不是重复;初判把「翻译」和
「重复」混了不止一次。

## `core.types.Order` + 状态映射的定论(2026-07-28 补,qs-df69)

上面这行原判断——"映射表的存在本身,就是「同一件事有两套模型」的证据"——**已被证否**。
`docs/superpowers/specs/2026-07-28-parallel-abstraction-audit.md` §1b/§4 的复核:

1. `to_nautilus_order_status` 只有 **1 个生产调用点**(`broker_exec_client.py`),是**单向
   窄化翻译**(我们 7 态 → Nautilus 14 态子集),不是「同一件事」被两套模型各自维护。
2. 它是**全量显式表 + `NotImplementedError` 兜底**(`test_every_broker_order_status_maps_
   to_nautilus_with_no_silent_default` 遍历枚举做完全性测试),不是 `dict.get` 静默默认——
   新增状态忘了扩表会当场炸,而不是悄悄错误对账一个 live book。这个设计在同一份 spec 裁决的
   `EXPIRED` 缺员修复(qs-2c17)上正好被验证:表不加行,测试立刻失败。
3. Nautilus 官方文档从未声明其 `OrderStatus` 派生自 FIX `OrdStatus`(tag 39)——只声明
   `OrderType` 映射 FIX `OrdType<40>`。三层(FIX 线上协议 / Nautilus 内部聚合状态机 / 我们的
   内部聚合)天然不同构,不同构不等于错,不构成"应统一"的依据。

**结论:`core.types.Order` 本体 + 状态映射表 = 留。** `order_state.py` 的转移机制同样保留——
它是**域内规则闸**(判"我们 7 态内这个转移合法吗"),和 Nautilus 的跨系统聚合状态机语义不
同构,`InFlightBarrierError` 的拒绝式并发控制是有意保留的本仓特性。唯一的实质缺陷是
`EXPIRED` 成员缺失(三处 adapter 把"过期"和"我们主动撤单"塌成同一个值,信息损失是实证的,
非平行抽象问题)——裁决为补,执行票 qs-2c17。`PENDING_CANCEL`/`PENDING_REPLACE` 扩态因
**零生产者**(全部 cancel 路径同步,无异步 ack 窗口)暂不做,触发条件写在 spec 里。

`LiveEngine` 的裁决(收窄,长期与 qs-wnok 的 `BookStrategy` 并存,按 venue 能力分岔)同样详见
该 spec §5,不在此重复。

## Deribit 判词更正 + 升级评估(2026-07-29 补,qs-lwdv,as-of nautilus_trader==1.230.0)

上面「`Deribit 无原生适配器`」这行判词写下当天就已过期——`nautilus_trader` 1.222.0
(2026 年内发布)起就带原生 Deribit adapter。隔离 py3.12 venv 装 1.230.0(2026-06-29,PyPI
latest)做了源码 + 运行时实测,而不是转述 changelog:

**期权覆盖不是零。** `nautilus_trader.core.nautilus_pyo3.DeribitProductType` 有
`FUTURE`/`FUTURE_COMBO`/`OPTION`/`OPTION_COMBO`/`SPOT` 五个变体;
`DeribitInstrumentProvider.load_all_async` 按 `product_type` 请求 instrument,
`model/instruments/base.pyx` 里显式 `elif isinstance(pyo3_instrument, nautilus_pyo3.
CryptoOption): CryptoOption.from_pyo3_c(...)`(还有 `CryptoOptionSpread` 分支)——期权
instrument 能被原生 load。`adapters/deribit/data.py` 有期权专属的
`_subscribe_option_greeks`/`_unsubscribe_option_greeks`(streaming Greeks);订单簿/quote/
trade 订阅与 `execution.py` 的 `_submit_order`/`_submit_order_list` 都是通用路径,不按品类
过滤。模块 docstring 原话:"Instrument definitions for futures, options, spot, and combo
instruments."

**但升级本身现在不做——不是"能不能"的问题,是三个独立门槛,任一不满足都不该动:**

1. **Python 下限**:`nautilus_trader==1.222.0`(Deribit adapter 首次出现的版本)起
   `requires-python` 变成 `>=3.12,<3.15`(逐版本 `uv pip install --dry-run` 核实
   1.222/1.223/1.224/1.230 全部拒绝 py3.11)。升级到 1.222 以上 = 项目
   `requires-python` 被迫从 `>=3.11` 提到 `>=3.12`,牵连本地 pyenv 3.11.5 开发机 + CI
   矩阵(`.github/workflows/ci.yml` 硬编码 `"3.11"`)——这是项目级决定,不该是"顺手升级
   nautilus"的副作用。
2. **真实回归**:同一个隔离 py3.12 venv 里对照 1.221→1.224→1.230(只换 nautilus 一个包,
   pandas/numpy 版本与 `uv.lock` 完全一致),`nautilus_time_bars()`
   (`src/quant/data/tick/nautilus_bars.py`,包 Nautilus `BarAggregator`/`TestClock`)与
   `panel_view` 的 `aggregated_N` 路径在 1.221 下全绿、1.224 与 1.230 下逐字节相同地失败
   ——`TestClock.advance_time_c` 抛 `ValueError: to_time_ns was < time_ns (not
   monotonic)`,drop_partial 场景产出 0 根 bar(参照 2 根)。这是 Nautilus 自己的 bar
   聚合器/时钟内部行为在 1.221→1.224 之间变了,是需要先排查修复的真实工作量,不是"跑一遍
   测试就好"。
3. **没有紧迫性**:覆盖存在只是"以后可以考虑迁移"的输入——qs-y1na 的 `BaseBroker` 桥
   已经建好、已经在用、没有被卡住。

`nautilus_trader.model.enums.OrderStatus` 与 `nautilus_pyo3.OrderStatus` 在 1.230.0 里
核实仍是 14 个成员(wheel 内容扫描无 "voided" 字样)——jao4 记录的 `VOIDED` 枚举分歧风险
窗口还没打开,不需要现在扩 `broker_exec_client.to_nautilus_order_status` 的映射表。

**裁决:不升(等 X)**——X = qs-eiy0(团队单独决定是否把项目 python 下限提到 3.12,收拢
prefect/anyio、replay golden cp312 ULP、CI 矩阵等 py3.12-only 阻塞项)+ qs-bwsq(排查清楚
1.221→1.224 之间的 bar 聚合器/`TestClock` 回归根因,判断上游 bug 还是我们驱动方式依赖了
未承诺行为)。两票都过前,继续钉在 1.221.0。详细的三档对照数据、失败分类、Deribit 源码
取证见 `bd show qs-lwdv` notes。

## 后果

**正面**
- 执行层重获类型检查;三处惰性工厂消失。
- 每退役一个平行抽象,就少一处「加 venue / 升 Nautilus 版本时要同步改两遍」的负担。

**负面 / 风险**
- Nautilus 是重依赖(含 Rust 扩展),核心安装变大、CI 装机变慢。**已接受**:没有轻量安装的消费者。
- 升级 Nautilus 的爆炸半径变大——以前只影响 `[nautilus]` 用户,现在影响全仓。
  缓解:版本下限钉在 pyproject,升级走单独 PR 并跑决策序列 replay。
- **退役平行抽象会改动通往真钱的路径。** 每一步都必须先用**决策序列逐条比对**证明行为不变
  (见 `docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md` §4)。

## 明确不做

- **不引第三个引擎**(vectorbt / backtrader 已在引擎收敛时退役)。多一个引擎 = 多一份要维持
  一致性的实现,与本 ADR 的方向相反。
- **不把研究闸并进 Nautilus。** 74x 的实测差距说明这不是「慢一点」,而是**没人会再跑全量**,
  于是诚实的 `n_trials` 失守。双闸(研究/执行)的独立性是特性,不是冗余。

## 参考
- ADR-0008 · `docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`
- 行业对照:一线做法是**同一个交易二进制换 venue**,仿真接假交易所回放原始数据——
  差异在结构上不可能存在。本仓的可达版本是「同一份 BookSpec」,更弱但可行。
