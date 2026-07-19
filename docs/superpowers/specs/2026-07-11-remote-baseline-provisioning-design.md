# 远端唯一源基线供给(remote baseline provisioning)设计

日期:2026-07-11 · 状态:**前置已落地,等 key 激活** · 模块:`quant.data.provision`

## 背景与目标

用户裁定(2026-07-11):不再希望测试依赖 git-committed 的 `market_data/` 快照,研究基线应
**完全以远端源为唯一事实来源**。动机:committed 快照会漂移与污染(MO spinoff 事故是实证),
且数据不属于代码仓库。约束:vendor key(`EODHD_API_KEY`)当时不在环境中——本轮交付"key 一到
即插即用"的全部前置,不做任何破坏性切换。

## 已落地的前置(全部 TDD,`tests/data/test_provision.py` 7 例)

1. **单开关全栈切换**:`Settings.quant_data_mode`(env `QUANT_DATA_MODE`,默认 `committed`
   = 行为逐字节不变)。`load_us_stock_panels(root=None)` 经 `resolve_baseline_root()` 解析
   默认根,CLI / web / dashboard / 标记测试一起迁移。
2. **universe 定义与数据解耦**:`config/baseline_universe.yaml`(90 名 + 真实上市起始日,
   由 committed 基线一次性冻结生成)。删除 `market_data/` 前的必要条件——篮子定义活在
   config,不活在数据文件里。
3. **增量供给**:`ensure_remote_baseline(root)` 走 cache-first `load_bars`(只补头尾缺口;
   已覆盖窗口零请求),源默认 `EODHDEODSource(adjusted=True)`(研究契约 = 复权全收益 close),
   写入与 committed 基线**完全相同的 CsvBarStore 布局**——所有现有 reader 零改动可读缓存。
   缓存根 `QUANT_DATA_CACHE`(默认 `<repo>/.baseline_cache`,已 gitignore)。
4. **测试分类**:pytest marker `baseline_data`(`--strict-markers` 已注册)标记真正读基线的
   测试(现为 `test_cli.py` 两个 e2e;golden e2e 的冻结 fixture 是**故意的** digest 钉死
   数据,不迁移)。`tests/conftest.py`:remote 模式下首个标记测试触发一次性供给;无 key →
   skip 并说明原因(不误报 fail)。
5. **CI 前置**:`baseline-remote` job——secret `EODHD_API_KEY` 存在才跑
   `QUANT_DATA_MODE=remote pytest -m baseline_data`;secret 未配置时整 job 干跳(不红)。
   仓库 secret 由用户配置后自动激活。
6. **流量/时长 bypass(2026-07-11 用户关切:CI 不要频繁打 vendor API)双层**:
   ① `ensure_remote_baseline` 默认 `end` 钉到**最近周一 UTC**(`weekly_snap`)而非 `now`
   ——同一周内重跑是纯 envelope 命中,**零 vendor 请求**;② CI 用 `actions/cache` 缓存
   `.baseline_cache/`(key 挂 universe 清单哈希,restore 最近缓存)——跨 run 也不重拉。
   合计:每周至多 90 个小请求(每名一个 /eod 调用拿增量),冷启动全史 ~90 请求 ≈2 分钟,
   之后近零。**e2e 不牺牲**:数据仍来自远端唯一源,只是新鲜度粒度是"周"而非"分钟"
   (对日频基线绰绰有余)。90 名嫌少 → 扩篮子只改 `config/baseline_universe.yaml`,
   代码零改动(容量上限主要是首拉时长,线性)。

## key 到手后的激活清单(按序)

1. 本地 `.env` 放 `EODHD_API_KEY`;跑 `QUANT_DATA_MODE=remote uv run pytest -m baseline_data`
   —— 首跑供给 ~90 名 2004→今(EODHD /eod,~90 请求),之后增量。
2. **对账闸**:remote 缓存 vs committed 基线逐名 corr/尾差(复用
   `scripts/reconcile_eodhd_yahoo.py` 的拆股基准折算逻辑)——确认 adjusted 口径一致后才可信。
3. GitHub repo secret 配 `EODHD_API_KEY` → CI `baseline-remote` job 自动转实跑。
4. 用户决策点(本轮**不**预设):`QUANT_DATA_MODE` 默认值是否翻转为 `remote`;
   `market_data/` 是否从 git 删除(牵连:web console 离线故事、新 agent 冷启动无 key 时的
   降级路径、`scripts/seed_market_data.py` 的去留)。

## 明确不做的

- 不删 `market_data/`、不改默认模式——零 key 环境(含当前 CI)行为不变。
- 不迁 golden e2e 冻结 fixture(其存在意义就是钉死数据以分离"数据变"与"逻辑变")。
- 合成数据的 hermetic 单元测试(占测试面 >95%)与网络永久绝缘,不在本设计范围内。

## 后记:激活与收官(2026-07-11 当日,key 到手后)

清单 1-3 已执行:首跑供给 90 名/32MB 全绿;对账闸(临时脚本,随迁移退役)判定
69/90 纯分红约定差(旧基线只复权拆股)+ 零星坏 tick,并抓到 committed 侧 RTX
2020-04-03 分拆日 ~6.2% 幻影污染——**remote 侧更正确**;repo secret 由用户配置。
决策点 4 用户裁定:**默认 remote、`market_data/` bars 删除**。随之「明确不做的」
第一条作废并反转执行:`QUANT_DATA_MODE` 开关整体删除(seam 完成使命,缓存成为唯一
bars 基线),`CsvBarStore()` 默认 root 改为缓存,`market_data/` 只余 macro/reference/
sentiment 非 bars 层。终态见 `docs/changelog.md` 2026-07-11「迁移收官」条。
