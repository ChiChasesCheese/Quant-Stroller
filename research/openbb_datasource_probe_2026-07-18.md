# OpenBB 数据源实探 · 2026-07-18

> 承 PR #330（OpenBB × warehouse 集成设计 + 契约骨架 + epic qs-p45，已 merged）。
> 本次：**真装 openbb + 实测哪些 provider 可用 + 对账验正确性 + 建 ticket 解锁受阻研究**。
> 定位不变（spec）：OpenBB = 采集 facade / 发现面，**不替代** fornax `raw→bars→panel` SoT。

## 环境

- 隔离 venv：`.venv-openbb`（`uv venv .venv-openbb --python 3.12 && uv pip install --python .venv-openbb openbb`）。**不进主树**（openbb metapackage 拉 websockets>=14，与 `[app]` 的 prefect pin 冲突——`pyproject` 的 `openbb=[]` 是占位，`quant.data.openbb` lazy-import）。
- Key：`~/.openbb_platform/user_settings.json` 已配 11 个 provider（fmp/polygon/fred/benzinga/intrinio/tiingo/tradier/nasdaq/alpha_vantage/tradingeconomics/biztoc）。
- 扩展注册表首次导入自建：benzinga/fmp/fred/intrinio/tiingo/news/economy/equity/derivatives/sec/oecd/imf/cftc/commodity/us_eia/yfinance… 全装入。

## 实测结果（哪些真能取数）

| 数据源 | provider | 状态 | 证据 |
| --- | --- | --- | --- |
| **宏观序列** | FRED | ✅ 可用（免费） | `economy.fred_series(CPIAUCSL)` 24 行；`DGS10` 与 yfinance `^TNX` **corr 0.9991** |
| **US 股票日线** | yfinance / FMP | ✅ 可用 | AAPL 日收盘 yfinance vs FMP **corr 1.00000，max\|Δ\|=\$0.00**（逐字一致） |
| **US 日内 5m** | yfinance | ✅ 可用（免费，零 key） | `equity.price.historical(SPY, 5m)` 3042 行；深度 ~60d 回溯 |
| **US 基本面比率** | FMP | ✅ 可用（基础档） | `equity.fundamental.ratios/metrics(AAPL)` 取到 ROA/EV/margin 等 |
| 财报日历 earnings | FMP | ❌ premium(402) | `calendar.earnings` 需付费档 |
| 新闻/情绪 | Benzinga / Tiingo | ❌ 401 未授权 | key 失效/无效 → 需刷新 |
| 基本面 metrics | Intrinio | ❌ Results not found | 覆盖/权限 |
| 宏观 | econdb/TradingEconomics | ❌ 403 | — |

## 对账全测（spec 验收标准："≥1 macro + ≥1 equity hist 可对账"）✅ 达成

- **Equity**：AAPL 日收盘 yfinance vs FMP → **corr 1.00000, max\|Δ\|=\$0.0000**（22 交易日）——两独立 provider 逐字一致。
- **Macro**：DGS10 FRED vs yfinance ^TNX → **corr 0.9991**（形状吻合；level 偏移是 ^TNX 单位缩放，非数据问题）。

→ OpenBB 取数**不只可达、而且正确**。可作生产轴（EODHD/jqdata）的**第二源对账** + 长尾发现。

## 解锁的受阻研究（建了 ticket）

| 新 ticket | 解锁 | 机制 |
| --- | --- | --- |
| **qs-6td** OpenBB FMP 基本面 live 源 | **qs-y58**（原需买 EODHD All-In-One \$99） | FMP ratios/metrics 免升档取 US 基本面，做质量/价值因子**探索**（non-PIT，生产 PIT 仍 EDGAR） |
| **qs-oie** OpenBB yfinance 5m 日内源 | **qs-16q**（原需 EODHD 5m） | 免费 5m bars 解锁 expiry-day 日内；注意 ~60d 深度，需前向归档 SLA |
| **qs-c3s** OpenBB FRED 宏观第二源对账 | macro catalog 扩展 | DGS10/VIXCLS/DTB3/DGS2/UNRATE 已有 `fred=` 映射，接 `OpenBBMacroSource`（#330 已 wired） |

- **qs-b4b**（情绪因子）**仍 blocked**：benzinga/tiingo news key 失效 → 待用户刷新 `benzinga_api_key`/`tiingo_token` 后可接 `obb.news.company`。

## 诚实的边界（"full test" 揭示的限制）

- **FMP 基本面 non-PIT**（年度重述值）→ 严格回测有前视，只能作**探索/交叉核对**，不能出 confirmed 判决。生产 PIT 仍走 EDGAR `filed_date`。
- **yfinance 5m 深度仅 ~60 天** → 不足以做样本充分的日内回测（撞日内"样本饥饿墙"），需自建前向归档才谈得上全测。
- 结论与 spec 一致：**OpenBB 强在发现 + 对账 + 免费宏观/日线，弱在 PIT 与历史深度**——不做主 SoT，做发现面与第二源。

## 复现

```bash
uv venv .venv-openbb --python 3.12 && uv pip install --python .venv-openbb openbb
.venv-openbb/bin/python research/openbb_probe.py   # 探测脚本(见本目录)
```
Key 走 `~/.openbb_platform/user_settings.json`；主树零 openbb 依赖。
