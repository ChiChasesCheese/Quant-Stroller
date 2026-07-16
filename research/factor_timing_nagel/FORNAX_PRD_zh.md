# PRD:fornax 真横截面因子择时实验(CN 个股 / US / FX / Crypto)

> **本文档是自包含交接书**:在 Mac(有 fornax SSH)上重启的 session 只需读本文档
> 即可继续工作,无需之前的对话上下文。状态基线:分支
> `claude/allweather-dimension-study-qccq0p`(PR #253,草稿),PR #252 已合并进 main。
> 维护人指令:像产品经理一样写全"背景/验收标准/实验计划/数据要求/格式/测试方向"。

---

## 0. 快速上手(新 session 读这一节就能开工)

```bash
# 1) 确认在最新分支上(PR #253 若已合并则从 main 重启同名分支,规则见 CLAUDE.md)
git fetch origin && git checkout claude/allweather-dimension-study-qccq0p && git pull

# 2) 环境
uv sync --extra dev

# 3) 冒烟(本地必须全绿再碰 fornax)
uv run python -m pytest tests/test_allweather.py tests/test_factor_timing_engine.py \
  tests/test_factor_returns_source.py tests/test_factor_jkp_source.py -q   # 应 45 passed
uv run ruff check src/quant/allweather src/quant/factortiming && uv run mypy src/quant/allweather src/quant/factortiming

# 4) fornax 主跑(逐条,CN 优先;命令详见 §7)
scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market cn.stock'
```

关键文件地图:

| 文件 | 是什么 |
|---|---|
| `src/quant/factortiming/` | 择时引擎(managed/三层收缩/扩展窗口 OOS;`TimingResult.implied_weights` 可算换手) |
| `src/quant/allweather/` | 风险平价 + 波动目标 + `lambda_flip_rate`(λ 单向哨兵) |
| `src/quant/data/factors/` | 因子收益数据源(KenFrench + JKP paved) |
| `research/factor_timing_nagel/fornax_cross_section.py` | **本 PRD 的执行入口**(fornax-only,离host fail-loud) |
| 同目录三份中文报告 | 已有结论:复现/跨市场/维度归因+全天候+Sortino |
| `cross_market_results.json` / `dimension_study.json` / `all_weather_results.json` | 全部已冻结数字 |

---

## 1. 背景(为什么要上 fornax)

**已证明的**(全部真实数据、经独立审查两轮循环,PASS):
- Lehnherr-Mehta-Nagel (2025) 三层收缩因子择时在 **US 高维**(20 因子×预测库,KJ=540–1600,
  39 年 OOS)成立:timed Sharpe 1.23 vs 静态 0.75,λ=0 崩塌;Sortino 2.06(但偏度 −0.72,左尾)。
- **择时溢价 = 维度 × 样本长度的联合产物**(42 回测受控实验):40 年窗口溢价随维度升;
  13 年窗口连高维都转负(−0.33)。

**已证伪的**:单一小市场用**代理因子**(CN 指数价差、FX/crypto 小篮子,K=4~6)做择时
——无增量(FX 0.04 vs 静态 0.66)。

**未回答的(本 PRD 的目标)**:小市场的失败里,"因子库太粗"占多大比重?
沙箱里 CN 只能用 6 个指数价差;fornax 上有 **jqdata survivorship-free PIT 全成分个股**
(hs300+zz500,2005+)和 **EODHD lake 的 US/FX/crypto**,能构造**真横截面十分位价差因子**
——这是唯一没测过的自由度。若 CN 真横截面 K=8+ 在 ~20 年样本上出现正溢价,
"因子质量"就是第三个被证实的必要条件,且 CN 择时书可作为与 US 书正交的 overlay 候选。

## 2. 目标与非目标

**目标**
- G1:CN 个股真横截面因子库(≥8 因子)+ 同一引擎/协议,得到 CN 择时的**可信判决**(正或负都算产出,REJECT 也是产出——仓库文化)。
- G2:US lake 横截面版对照(与 Ken French 教科书因子的择时结果互验)。
- G3:FX/crypto lake 篮子版(数据质量高于沙箱 Yahoo/OKX 版,主要作复核)。
- G4:把 fornax 产物 JSON 提交回 main(research 数据道),沙箱/Mac session 并入报告。

**非目标(本轮不做)**
- 不做部署/实盘接线;不做 JKP(除非 fornax 恰好有 WRDS 凭据,见 §8 可选项);
- 不改引擎(引擎已冻结、审查过——只允许 research 脚本层的修改);
- 不追求"把数字调好看"——协议预注册(§5),跑出来是什么就是什么。

## 3. 数据要求(跑之前必须逐项核对)

| 市场 | 来源 | 全集 | 最低要求 | 核对方法 |
|---|---|---|---|---|
| cn.stock | jqdata via `ohlcv_panels("cn.stock", cn_universe="hs300+zz500")` | hs300+zz500 PIT 成分(survivorship-free) | ≥2005-01 起、日频 OHLCV、PIT mask 生效 | `panels["close"].shape` 列数应 ~800+;抽查退市股(如 000024)在退市后为 NaN |
| us.stock | EODHD lake + SP500 PIT mask | S&P500 全历史成分 | ≥2004-01(lake 深度允许则 1998+) | 列数 ~500+;成分外日期 NaN |
| fx.spot | lake 篮子 | §入口脚本 `_DEFAULT_BASKETS` 9 对 | ≥2004-01 日频 | 如 lake 的 code 命名不同(EURUSD vs EURUSD=X 等),改 `_DEFAULT_BASKETS` 为 lake 实际 code——**这是最可能要现场适配的点** |
| crypto.spot | lake 篮子 | 10 币(见脚本) | ≥2018-01 日频 | 同上,code 命名按 lake 实际 |
| 质量闸 | `quant.data.quality.audit_bars` | — | 每市场抽 3 个标的跑 audit,FAIL 则停 | `audit_bars(df, symbol=...).raise_if_failed()` |

**数据红线**:任何 bars/parquet 不进 git(仓库政策);fornax 产物只提交**衍生 JSON + OOS 收益 CSV**。

## 4. 实验计划(预注册,禁止跑完再改口径)

统一协议(与已有全部实验一致,不得偏离):因子 = 月频十分位(大全集)/四分位(小篮子)
L/S、信号滞后一月;预测库 = 自身 mom(1/3/6/12)+vol(6/12)+交叉 mom12+const;
三层收缩 + 扩展窗口 OOS(min_train=120,oos=12,λ 网格同引擎默认);
基准四件套 = timed / static / equal_weight / naive(λ=0)。

| 编号 | 实验 | 命令(§7)| 主判据 |
|---|---|---|---|
| E1 | **CN 个股横截面**(主实验) | `--market cn.stock` | timed−static 溢价 + λ 翻转率 |
| E2 | US lake 横截面(对照) | `--market us.stock` | 与 KF 因子版方向一致性 |
| E3 | FX / crypto lake 篮子(复核) | `--market fx.spot` / `crypto.spot` | 与沙箱版方向一致性 |
| E4 | E1 稳健性:`--min-train 96` 和 `--start 2010-01-01` 各一次 | 同上加参数 | 溢价符号是否稳定 |
| E5(可选) | CN 因子库并入 global 池 v2 | Mac session 整合时做 | 池化增量假设复检 |

## 5. 验收标准(硬性,过不了就写负结果)

**过程验收(每个实验都要)**
- [ ] 因果性:脚本内信号全部 `shift(1)`(已实现);新增代码需通过"改写未来不改历史"探针
- [ ] 样本:OOS ≥ 96 个月(不足则如实标注低置信)
- [ ] 四基准齐全 + `lambda_flip_rate` 记录
- [ ] 输出 JSON 符合 §6 契约;数字与终端输出一致
- [ ] 不许因结果难看而改因子定义/参数重跑(改动必须先写进本文档的修订记录)

**结论验收(判决门槛,预注册)**
- CN 择时"值得进正式闸门"当且仅当:E1 溢价(timed−static)**> +0.15** 且 E4 两个稳健性
  变体溢价符号不翻 且 λ 翻转率 < 0.3。
- 满足 → 下一步走 `run_experiment` 正式闸(purged-CV/DSR/PBO,`market="cn.stock"` 带
  MarketStructure 约束)+ 成本(`cost_scenario` CN 档)。
- 不满足 → 负结果写进报告 + ledger 记 REJECT,方向归档。
- **静态 CN 因子书本身**(不择时)若 Sharpe > 0.5:单独立项(那是横截面 alpha,不归本 PRD)。

## 6. 输出格式契约

每次运行产出(脚本均已实现;`--tag` 变体带后缀):

```
research/factor_timing_nagel/fornax_cross_section_<market>.json   # 汇总
research/factor_timing_nagel/data/fornax_oos_<market>[_tag].csv   # OOS 四序列(timed/static/EW/naive)
```

JSON schema(已在脚本中):
```json
{"market": str, "n_factors": int, "factor_names": [str], "kj": int,
 "oos": [date, date], "sharpe": {"sharpe_timed": f, "sharpe_static": f,
 "sharpe_equal_weight": f, "sharpe_naive_lambda0": f, "n_oos_months": f},
 "lambda_flip_rate": f}
```
**提交路径**:fornax 上跑完 → `git add research/factor_timing_nagel/fornax_*.json data/fornax_*.csv`
→ commit(message 前缀 `research(fornax):`)→ 推到本分支(或 main 直推,research 数据道
2026-07-09 裁定允许幂等直推 main;二选一,别两边都推)。

## 7. 执行手册(在 Mac 上)

```bash
# 前置:确认 fornax 可达 + 代码同步(scripts/fornax 会推当前 committed 分支)
ssh chi-chenheng 'echo ok'

# E1 主实验(预计 10-30 min,jqdata 面板大)
scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market cn.stock'
# E2-E3
scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market us.stock'
scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market fx.spot'
scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market crypto.spot'
# E4 稳健性(--tag 防覆盖基线输出)
scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market cn.stock --min-train 96 --tag mt96'
scripts/fornax 'uv run python research/factor_timing_nagel/fornax_cross_section.py --market cn.stock --start 2010-01-01 --tag s2010'
```

**已知坑 & 现场适配预案**
1. `_DEFAULT_BASKETS` 的 fx/crypto code 命名可能与 lake 不符 → 用
   `python -c "from quant.data.raw import ...; 列举可用 code"` 或看 `data/raw.py` 的读接口,改 code 后重试。
2. jqdata 面板内存:hs300+zz500 全历史日频 ×6 面板可能 >10GB → 若 OOM,先 `--start 2008-01-01`。
3. A 股涨跌停/停牌:cn 面板由 `cn_ohlcv_panels` 处理 pre_close 复权;停牌期 NaN 会被
   `_decile_ls` 的 `n>=30` 门槛自然吸收——**不要**自行 ffill 价格。
4. E4 稳健性变体的 JSON 会覆盖同名文件 → 跑完先重命名
   ——已由 `--tag` 解决,直接 `--tag mt96` / `--tag s2010`。
5. ~~待办~~ **已完成**:脚本已带 `--tag`(稳健性变体不覆盖基线输出)并落盘 OOS 四序列
   CSV(`data/fornax_oos_<market>[_tag].csv`);E4 直接加 `--tag mt96` / `--tag s2010` 即可。

## 8. 测试方向(fornax 上的验证清单)

- **T1 冒烟**:E1 先用 `--start 2018-01-01` 跑小窗(几分钟),确认端到端不崩、JSON 落盘。
- **T2 因果探针**:随机抽一个因子,把面板最后 6 个月置 NaN 重算,断言此前因子值逐位不变。
- **T3 面板质检**:CN 抽 3 只(1 现役、1 退市、1 长停牌)对照 jqdata 客户端/行情软件的月收益。
- **T4 一致性**:E2 的 US lake 横截面 timed−static 符号应与 KF 版(+0.48@K=20)同向;
  若反向,先查 lake 的复权/成分 mask,再谈结论。
- **T5 λ 哨兵**:每个实验记录 flip rate;>0.5 的实验其结论自动降级为"不可判定"。
- **可选 E6**:若 fornax 有 WRDS/JKP 凭据(`JKPFactorSource().fetch` 不再 403),
  直接跑 JKP 131 因子版——那是论文原始尺度,优先级立即升到最高。

## 9. 决策树(跑完之后)

```
E1 溢价 > +0.15 且稳健且 flip<0.3 ?
├─ 是 → run_experiment 正式闸(market="cn.stock", cost_scenario, MarketStructure)
│        → 过闸 → promote 候选 + 并入 overlay 池(与 US 书、全天候壳组合)
│        → 不过闸 → ledger 记录,报告写"横截面成立但过不了统计闸"
└─ 否 → 负结果入报告+ledger(REJECT 是产出);
         检查静态 CN 因子书是否 Sharpe>0.5 → 是则另立横截面 alpha 项目
```

## 10. 修订记录

- 2026-07-16 v1(本版):初稿,预注册协议与验收门槛。任何口径改动必须在此登记并说明理由。
