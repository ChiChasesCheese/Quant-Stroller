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
| `core.types.Order` + 状态映射 | **待审,疑似退** | `to_nautilus_order_status` 这张映射表的存在本身,就是「同一件事有两套模型」的证据 |
| `BaseBroker` + Nautilus 桥 | **留,且是一等公民** | 见下节——不是过渡物 |
| `LiveEngine` | **待审,疑似重叠** | 与 Nautilus 执行引擎职责重叠;但它承载了 `rejected`/可支付性裁剪等本仓特有闸,不能直接丢 |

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
**Deribit 无原生适配器,而 crypto 期权 sell-vol pod(qs-y1na)必须走它**。

所以 `BaseBroker` 是**扩展点**,和四个 ABC 缝同性质;桥是它接入 Nautilus 的适配器,不是债。

真正该退的仍然是**状态映射表**那一类:同一个概念两套模型。桥不同——它是**两个层之间的翻译**,
而两个层各自都必须存在。**「重复」和「翻译」不是一回事**,初判把它们混了。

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
