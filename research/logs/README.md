# research/logs — 本地运行产物,不提交(白名单除外)

`research/README.md` 的分区表把本目录定为**本地运行产物**:tmux 日志、临时 ledger 根
(`--ledger-root research/logs/...`)、探针 dump。`.gitignore` 现在把 `research/logs/*`
整体忽略;CI runner 的 `git clean` 会清空这里(ADR-0009 的教训:判决要进 canonical ledger,
不能落在这里)。

**代码不住这里。** 出处脚本(cost_profiles 的实测、qs-3jxz 时间戳探针、baseline 重建)
2026-08-16 起上提到 `research/probes/`(qs-6yyk.11)。

## 白名单(唯一允许 git 跟踪的文件)

被 `docs/research-log.md` / tests 点名的**收据**,`.gitignore` 里逐个 `!` 放行,
`tests/probes/test_qs_6yyk_11.py` 钉住清理掉的 13 个代码/日志路径不再被跟踪(否定集;新收据只需加 `.gitignore` `!` 行 + 本表):

| 文件 | 引用方 |
|---|---|
| `bond_recon_v2_20260809T074559Z.{json,txt}` | `docs/research-log.md` / `docs/ideas/global-bond-term-carry.md` 2026-08-09(qs-sq7x 第二轮收据;虽被 v3 取代,但被讲解页点名 → ADR-0012 引用存在即不删) |
| `bond_recon_v3_20260809T124418Z.{json,txt}` | `docs/research-log.md` 2026-08-09(qs-sq7x 第三轮收据) |
| `bond_term_carry_prep_20260809T162754Z.{json,txt}` | `docs/research-log.md` 2026-08-09 |
| `crypto_sellvol_sample_size_20260830.{json,txt}` | `docs/research-log.md` 2026-08-30(卖波 pod 的最小记录长度反解;39 天窗口只增不减,重跑不可复现该窗,故钉住收据) — 生成器 `research/crypto_sellvol_sample_size.py` |
| `qs_e1nu7_fornax_equivalence.json` | `tests/probes/test_qs_e1nu_7.py`、`src/quant/data/cn_ashare.py`(生成器 `research/qs_e1nu7_fornax_equivalence.py`) |

新增白名单项 = 同时改 `.gitignore`(`!` 行)与本表;否则默认不提交。

2026-08-16 后由别的在途票直推的收据(`charge_sweep_analytic.json`、`synthesis_arm_us.json`、`zz1000_tail_width.json`)已加 `!` 放行,请票主补本表引用方。
