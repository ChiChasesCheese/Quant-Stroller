# EODHD 与 jqdata:实测清单

和 [IBKR 数据能力(实测)](ibkr-data-capabilities.md) 同一套纪律 —— 每个结论都来自一次实际请求或一次
实际读盘,而不是文档或计划档位。可复现:

```bash
uv run python research/eodhd_capability_probe.py                     # EODHD 23 条路由
ssh chi-chenheng '~/miniconda3/envs/zc/bin/python -' < research/jqdata_inventory_probe.py
```

## EODHD:**key 已失效**

23 条路由**全部返回 401**,其中包括 `/api/eod` —— 而那正是本仓基线缓存的构建者,也是这次探测的
**控制臂**。控制臂失败就意味着结论不是「这些路由没订阅」,而是 **key 本身不再有效**。仓内自己的
`EODHDEODSource` 复现同样的 401,排除了「探测写法不对」。

⚠️ **该 key 在一次异常消息里连同完整 URL 被打印出来,应当轮换。** `requests.HTTPError` 会把请求
URL 原样带进消息,而 EODHD 用 query string 传 `api_token` —— 任何以 URL 传密钥的 vendor 都有这个
问题,`raise_for_status()` 的调用方需要自己截断消息,不能假设异常是安全的。
(本仓之后已在 qs-wm55 #637 / qs-e1nu.18 #661 统一脱敏:`quant.config.redact_secrets` /
`redact_exception_chain` 覆盖整条异常链;key 是否已轮换在本机无法验证 —— 2026-08-30 的
`research/data_recon/REPORT.md` 普查仍是 EODHD 23 条路由全 401。)

**还剩什么**:本地基线缓存 `.baseline_cache/us/stock` —— **90 只美股 × 2004-01-02→2026-07-27
(22.5 年,每只 5676 根)**,全部新鲜。所以既有研究不受影响,失去的是三件事:

- 扩 universe(拿不到新标的);
- 继续向前刷新(`ensure_remote_baseline()` 现在会失败);
- 退市全集(survivorship-free universe 的取数路径断了)。

记忆条目「付费 key 在 .env($29.99 档)」已过时。

## jqdata(fornax `~/dataset`):比记录的多得多

每层的跨度是**读文件量出来的**,「能确认的最高 Sharpe」= `breakeven_sharpe(跨度 × 243, 1 trial)` ——
和这层有什么字段无关,只和它有多长有关。

| 层 | 文件 | 跨度 | 闸@1 | 闸@10 | 状态 |
|---|---|---|---|---|---|
| `cn_stock/daily` | 5533 | 21.5y | 0.355 | 0.695 | adapter 主力 |
| `cn_futures/daily` | 10579 | 21.5y | 0.355 | 0.695 | 逐合约 |
| `cn_futures/continuous` | 190 | 21.5y | 0.355 | 0.695 | **只用过 55 条** |
| **`cn_futures/member_rank`** | 22 | **21.5y** | **0.355** | 0.695 | **本轮首次使用** |
| `cn_stock/billboard`(龙虎榜) | 22 | 21.5y | 0.355 | 0.695 | **从未过闸** |
| `cn_stock/index_daily` | 729 | 21.5y | 0.355 | 0.694 | 729 条指数 |
| `cn_stock/is_st` | 22 | 22.0y | 0.351 | 0.687 | universe 卫生 |
| `cn_stock/locked_shares`(解禁) | 18 | 18.0y | 0.388 | 0.759 | **从未使用** |
| `cn_stock/mtss`(融资融券) | 17 | 16.3y | 0.408 | 0.799 | **从未过闸** |
| `cn_stock/index_weights` | 4 | 16.4y | 0.406 | 0.795 | PIT 成分 |
| `cn_options/daily` + `greeks` | 12+12 | 11.4y | 0.487 | 0.954 | pod H 跑过,**未入 ledger** |
| `cn_stock/call_auction`(集合竞价) | 11 | 10.5y | 0.508 | 0.995 | **从未使用** |

对照:IB 期货只有 2.85 年、闸 1.285。**这批 CN 数据的闸低一个量级**,瓶颈在这里不是长度。

> 「状态」列是 2026-07-31 的快照。此后 pod 舰队已用上其中几层(`research/pods/`):
> billboard → podE / podM(ledger `cn_billboard_screen`,REJECT)、mtss → podD、locked_shares →
> podI / podI2(`cn_lockup_supply`,REJECT)、call_auction → podJ;`cn_futures/daily` 逐合约层经
> `cn_futures_contracts` 成为期限结构入口(podT/podU)。

### 卖波:不是「没数据」,是**测过而且是负的**

`cn_option_var_harvest`(`research/pods/podH_cn_option_varharvest`)已经在 11.4 年 CN 指数期权上
跑完五臂,用了诚实的**保证金分母**和逐档期权成本:

- headline `short_strangle_dh`(delta 对冲短宽跨 —— 真正的纯方差收割):**5 折 OOS −0.22,
  最差折 −0.70,悲观成本档 −1.25 ⇒ REJECT**;
- `long_vol` 反向检查也是负的 ⇒ 吃掉边际的是**成本**,不是方向;
- 看起来最好的 `putwrite_covered`(1.05)与买入持有**相关 0.818**,超额只有 +0.152 —— 又是 beta;
- 50ETF 上 **mean VRP 实测 −0.013**(沪深300 才是 +0.018)。

⚠️ 这**不能**外推到美股 SPX(CN 期权是散户主导市场,定价结构不同)。但「卖波是唯一效应量够大的
溢价,只是我们没数据」这个说法**不准确**:在唯一测得到的地方,可交易的纯粹形态在真实成本下是负的。

⚠️ 而且 pod H 的 **45 次搜索一行都没进 canonical ledger** —— 结果只活在 pod 的 JSON 里,家族累计
试验数因此是 0,后来者会继承一个过低的闸(票 qs-4hvf 的同类问题)。
**已补记**:`research/ledger_snapshot.parquet` 现有 `cn_option_var_harvest` 45 行(`n_trials=45`,全 REJECT)
+ `cn_option_var_harvest_bench` 1 行。

## 会员持仓:本轮首次使用 `member_rank`,预注册方向被证否

`cn_futures/member_rank` 是每日、逐合约、逐会员的持仓排名(每年 200 万行,三种排名表),
21.5 年,此前 387 条判决无一触及。经济主张很窄:**交易所每日公布哪些会员持有最大多空持仓,
而这些会员的账簿以机构和自营为主** —— 如果这股流是有信息的,其净倾斜应该领先价格。

预注册(跑之前定死):universe 沿用既有流动性过滤不再挑选;信号 = (多头排名持仓 − 空头排名持仓)/
总持仓,横截面排序滞后一日;三分位多空、美元中性、**权重持有 21 根**;成本 5bps;
方向 = **跟随会员**;镜像是**符号检查不是第二候选**。

```
预注册臂(跟随会员) : REJECT   净 Sharpe −0.790   评分 2611 根(10.7y) 闸 0.661
符号检查(反向)      :          Sharpe +0.253   —— 未过闸,故意的
```

**预注册方向被证否:会员持仓的聚合倾斜在这个样本上是反向指标。** 但反向那条是我事先声明的符号
检查,在预注册了相反方向之后拿它当发现就是未计费的第二次搜索;而且 **+0.253 本来就低于这层
0.661 的实际闸**,即使不守纪律也过不了。所以它记为「一个待预注册的假设」,不是结果。
