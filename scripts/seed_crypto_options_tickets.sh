#!/usr/bin/env bash
# Seed the crypto options sell-vol book tickets into beads (bd).
#
# WHY THIS SCRIPT EXISTS: the cloud session that scoped this work (PRs #474/#477)
# has NO bd database (bd binary present, DB not synced — the mirror
# research/backlog/tickets.jsonl is a read-only bd projection, so rows written
# straight to it get clobbered by the next `bd export`). So the remaining,
# fornax-gated phases are handed off as this batch seeder: run it once ON A bd
# HOST and the whole dependency graph is created, ready for another session to
# work through end to end.
#
# USAGE (on a bd host / fornax):
#     bash scripts/seed_crypto_options_tickets.sh            # create the graph
#     bash scripts/seed_crypto_options_tickets.sh --dry-run  # preview, create nothing
#     bd dolt push                                           # publish (durable)
#
# After seeding, `bd ready` surfaces the startable tickets (qs-cob0 market-yaml,
# qs-cob1 chain-data, qs-cob-eth); the rest gate open until their blockers close.
# Design + acceptance live in docs/superpowers/specs/2026-07-22-crypto-options-book-design.md.
#
# IDEMPOTENCY: bd assigns fresh IDs each run, so re-running creates DUPLICATES.
# Run once. If you must re-seed, close/delete the prior qs-cob* set first.
set -euo pipefail

SPEC="docs/superpowers/specs/2026-07-22-crypto-options-book-design.md"
DRY=""
[[ "${1:-}" == "--dry-run" ]] && DRY="--dry-run"

if ! command -v bd >/dev/null 2>&1; then
  echo "error: bd not on PATH — run this on a bd host (fornax)." >&2
  exit 1
fi
if ! bd ready >/dev/null 2>&1; then
  echo "error: no beads database resolved here (bd ready failed)." >&2
  echo "       this host is not a bd host; run on fornax. See CLAUDE.md §beads." >&2
  exit 1
fi

# --silent prints only the new ID; on --dry-run bd prints a preview and no ID, so
# guard the capture so the script still previews every create without chaining.
mk() {  # mk "<title>" <flags...>  -> echoes new id (empty on dry-run)
  if [[ -n "$DRY" ]]; then bd create "$@" $DRY >&2; echo ""; else bd create "$@" --silent; fi
}
# children pass --no-inherit-labels so each carries exactly its own label set
# (module:options is set explicitly on every child), not a doubled type: from the epic.
child() {  # child "<title>" <flags...> -> new id
  mk "$@" --no-inherit-labels
}

echo "seeding crypto options book tickets (${DRY:-live})..." >&2

# ── epic ───────────────────────────────────────────────────────────────────
EPIC=$(mk "crypto 期权卖方 book:VRP 诊断 → 过双闸的 sell-vol pod (epic)" \
  --type epic -p 1 --labels "module:options,type:eng" --spec-id "$SPEC" \
  -d "用户诉求:小资金搏 crypto 期权。诚实结论=不复现『百倍』(买尾巴=负 EV 彩票+幸存者偏差),做反向=卖方 harvest VRP。已落地证据(main):research/crypto_vrp_e2e.py(可交易 VRP 择时 overlay,全 REJECT,~0.9 BTC beta 相关)+ research/crypto_vrp_harvest_e2e.py(卖方裸短方差 carry 诊断:裸 Sharpe~2.6/80% 正日,但那是去摩擦上界,负偏尾)。保费真实存在→值得建全链。定价/greeks 核(black_scholes)+ Deribit 合约名解析(instrument)已在 #477 落地。剩余全链需 fornax raw 期权链。" \
  --context "PR #474(诊断+spec+short_variance_carry)、PR #477(BS 定价核+合约名解析纯半)均已 merge main。本 epic 统辖剩余 6 phase。铁律:双闸(research+execution)才 confirmed;成本/手数不因小资金放宽;凡卡数据的 phase 标 DATA-BLOCKED 不伪造回测。")
echo "  epic: $EPIC" >&2

# ── qs-cob0 remainder: crypto.option market yaml (parser landed #477) ────────
COB0=$(child "qs-cob0: crypto.option 市场 yaml 注册 + MarketStructure option 模式" \
  --type feature -p 2 --parent "$EPIC" --labels "module:options,type:eng" --spec-id "$SPEC" \
  -d "解析器纯半已在 #477 落地(quant.data.options.instrument)。本票是剩余半:加 config/markets/crypto_option.yaml(镜像 crypto_spot),合约乘数 Deribit BTC 期权 1 张=1 BTC、BTC 计价、min tick 0.0005 BTC(结构约束,小资金不放宽);MarketStructure 加 option trade-mode 带 right/strike/expiry(到期门、PIT 上市门)。穿 market_ids()→config/registry,须过 tests/data/test_registry.py + tests/core/test_config.py,改 resolved/ 后跑 scripts.resolve_market_configs 重生成。" \
  --acceptance "① crypto_option.yaml 结构约束被 MarketStructure enforce;② market_ids()/registry/resolve_market_configs --check 全绿;③ 镜像 test_symbols.py 的 tests-as-spec;④ 无数据源可先指 raw(off-host RawUnavailableError,同 crypto.spot)。" \
  --context "spec Phase 0。刻意从 #477 拆出,因它碰市场注册+多个市场测试(破坏面),该和数据源一起小心落。")
echo "  qs-cob0: $COB0" >&2

# ── qs-cob1: Deribit chain raw + adapter (critical path, DATA-BLOCKED) ───────
COB1=$(child "qs-cob1: Deribit 期权链 raw zone + DeribitOptionChainSource(RawSource)" \
  --type feature -p 1 --parent "$EPIC" --labels "module:options,type:data,DATA-BLOCKED" --spec-id "$SPEC" \
  -d "全链关键路径。raw/deribit_options/<ccy>/<date>/*.parquet 每日链快照(instrument,strike,expiry,right,bid,ask,mark_price,mark_iv,greeks,OI,vol),遵 raw→bars→panel(ADR-0002)只物化 raw。ingest=Deribit public get_book_summary_by_currency+get_instruments(免密,云端可拉 live 快照——这部分现在就能起)。DeribitOptionChainSource(RawSource):.available() off-host 返回空不 raise(镜像 OptionVolProvider)。加链 audit(stale/crossed/zero-OI)。" \
  --acceptance "① off-fornax .available() 空;② on-fornax 读回真链过 audit;③ 只物化 raw;④ 历史深度到位前显式 DATA-BLOCKED,不拿 6 月自采快照冒充回测。" \
  --context "DATA-BLOCKED 点:Deribit public 历史链很薄,回测深度需付费 vendor(Tardis/Amberdata/Laevitas)回填——照 qs-tp3(Trends)的 DATA-BLOCKED 办。live 快照累积可先起(不阻塞),历史回填是外部采购,故 P1 但标 DATA-BLOCKED。")
echo "  qs-cob1: $COB1" >&2

# ── qs-cob2 remainder: greeks-vs-mark_iv reconciliation (core landed #477) ───
COB2=$(child "qs-cob2: 定价/greeks 与 Deribit mark_iv + DVOL 对账(核已落 #477)" \
  --type task -p 2 --parent "$EPIC" --deps "blocked-by:$COB1" --labels "module:options,type:eng" --spec-id "$SPEC" \
  -d "BS 定价+greeks+IV 反演纯核已在 #477 落地(quant.data.options.black_scholes)。本票剩余半:把该模块的 ATM IV 与 Deribit mark_iv、DVOL 指数对账(镜像 deribit.py::reconcile_funding),>X vol 点分歧=数据或模型 bug 要报不要抹平;并补 variance-swap fair-strike 复制(carry 诊断近似的那条)。" \
  --acceptance "① 模块 ATM IV 与 mark_iv/DVOL 容差内对上;② 分歧超阈值产结构化 finding;③ variance-swap fair strike 有纯函数+单测。" \
  --context "blocked-by qs-cob1:对账需要链上 mark_iv(逐 strike),没有链无法对。")
echo "  qs-cob2: $COB2" >&2

# ── qs-cob3: options order model in BaseBroker (paper-first) ─────────────────
COB3=$(child "qs-cob3: BaseBroker 期权订单路径 + Deribit 期权 broker(paper-first)" \
  --type feature -p 2 --parent "$EPIC" --deps "blocked-by:$COB0" --labels "module:options,type:eng" --spec-id "$SPEC" \
  -d "扩 BaseBroker(不另起 ABC)加期权下单:submit crypto.option.* symbol,建模保证金(Deribit portfolio margin)、到期/行权结算,以及诊断忽略的真实卖方摩擦(期权点差、perp 对冲 funding、穿仓 gap-through)。BrokerRouter.for_symbol 已按前缀派发→wire crypto.option→Deribit 期权 broker;paper 优先(镜像 broker/paper.py)可无场馆测。delta 对冲(→BTC-PERPETUAL)是 Strategy 不进 broker。" \
  --acceptance "① paper 期权 broker submit/cancel/positions + 保证金/到期结算;② 真实点差/funding/gap 摩擦入模;③ 镜像 broker adapter 测试。" \
  --context "blocked-by qs-cob0:下单需要 crypto.option 市场注册就位。用 #477 的 instrument 解析器定位合约。")
echo "  qs-cob3: $COB3" >&2

# ── qs-cob4: sell-vol Strategy + research gate ──────────────────────────────
COB4=$(child "qs-cob4: sell-vol Strategy + research 闸(run_experiment)" \
  --type feature -p 2 --parent "$EPIC" --deps "blocked-by:$COB1,blocked-by:$COB3" --labels "module:options,type:research" --spec-id "$SPEC" \
  -d "Strategy(engine-agnostic)卖~30-delta strangle/ATM straddle,perp delta 对冲,VrpRegimeOverlay 定 sizing(DVOL/skew 应激降险)+10% vol-target。VRP 择时用在 entry sizing(把已 REJECT 的 overlay 诚实回收成 sizing,不当 alpha 主张)。过 run_experiment(market=crypto.option,cost=实测 Deribit 期权点差,不是现货 12bps;诚实 n_trials 每个 strike/delta/tenor 网格点;强制崩盘窗 2021-05/2022 LUNA+FTX)。" \
  --acceptance "① 端到端过 run_experiment,期权级成本+崩盘窗齐;② verdict 诚实,REJECT 允许;③ 裸 2.6 Sharpe 上界与成本后数并列报出。" \
  --context "blocked-by qs-cob1(链数据回测)+ qs-cob3(订单/成本模型)。REJECT 是预期可接受结果——诊断说保费在,但去摩擦上界,真成本后可能不过。")
echo "  qs-cob4: $COB4" >&2

# ── qs-cob5: book_e2e execution gate + promote ──────────────────────────────
COB5=$(child "qs-cob5: 执行闸 book_e2e + promote(双闸)" \
  --type feature -p 2 --parent "$EPIC" --deps "blocked-by:$COB4" --labels "module:options,type:execution" --spec-id "$SPEC" \
  -d "BookNautilusEngine 带期权订单模型跑 book_e2e:research 闸 Sharpe 能否扛住真 fill/保证金/CAGR gap(book_e2e_check)。confirmed 仅当 research+execution 双绿(promote)。之前只能是诊断/sizing/REJECT,绝不 confirmed、绝不上真钱。position cap + 长 wing 尾部对冲(family-6 #48)是结构必需,不是优化。" \
  --acceptance "① book_e2e 执行闸跑通;② promote 仅双闸绿;③ book CAGR gap 经 book_e2e_check 报出;④ 无尾部 wing 的光滑收租 book 不 shippable。" \
  --context "blocked-by qs-cob4。这是终点闸——只有它绿了才算 confirmed sell-vol pod。")
echo "  qs-cob5: $COB5" >&2

# ── qs-cob-eth: ETH VRP extension (independent, low priority) ────────────────
COBE=$(child "qs-cob-eth: ETH VRP 扩展 — seed ETH 现货价 + ETH harvest/timing 诊断" \
  --type task -p 3 --parent "$EPIC" --labels "module:options,type:research" --spec-id "$SPEC" \
  -d "DVOL_ETH 已 seed 但 ETH 现货价未 seed(macro catalog 无 ETH price series)。加 ETH price catalog 条目+源(Deribit ETH-PERPETUAL chart 或 EODHD ETH-USD.CC),把 crypto_vrp_e2e / crypto_vrp_harvest 扩到 ETH,给卖方 book 第二个低相关标的。" \
  --acceptance "① ETH 现货价进 macro store;② ETH VRP 诊断/择时跑出;③ 与 BTC 相关性报出(低相关才有分散价值)。" \
  --context "独立,不阻塞主链。云端可拉 ETH-PERPETUAL(Deribit chart 免密),这张是唯一云端也能起的 fornax-adjacent 票。")
echo "  qs-cob-eth: $COBE" >&2

echo "" >&2
if [[ -n "$DRY" ]]; then
  echo "dry-run complete — nothing created. Re-run without --dry-run to seed, then 'bd dolt push'." >&2
else
  echo "seeded. Next: 'bd ready' to see startable tickets, then 'bd dolt push' to publish." >&2
fi
