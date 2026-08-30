## 2026-08-30 · ccxt 的 Session 不读 HTTPS_PROXY:代理后的 crypto 数据面与下单面整体失明(未立票,#712)

- **修复**:`quant.data.sources.ccxt_src.CCXTSource` 与 `quant.broker.ccxt_broker.CCXTBroker`
  构造 ccxt exchange 时传 `requests_trust_env=True`。ccxt 的 `Exchange.trust_env` 默认 `False`
  (`ccxt/base/exchange.py:183`),`:476` 用 `requests_trust_env` 去种 `session.trust_env`,
  于是它自建的 `requests.Session` **不读** `HTTPS_PROXY`/`NO_PROXY`。在任何靠出口代理上网的
  环境(本仓云容器、CI runner、公司网)里,每次调用都以 `NetworkError` 失败 —— 而那条错误
  **读起来像交易所挂了**,归因方向是错的。`config/markets/crypto_perp.yaml` 写明 ccxt 是
  `crypto.perp` **唯一**的数据面,所以这一断就是整个市场没数。
- **值得单独记的一点**:必须是 `requests_trust_env` 而**不是** `trust_env`。`:413-414` 在配置
  字典被应用**之前**就算好了前者,所以 `{"trust_env": True}` 会让 `ex.trust_env` 变 True、
  `ex.session.trust_env` 留在 False —— 一个看起来修好了、实际没修的写法。实测三臂
  (2026-08-30,okx `fetch_ohlcv('BTC/USDT','1d',limit=3)`):裸构造 → NetworkError;
  `trust_env=True` → **仍** NetworkError;`requests_trust_env=True` → OK 3 bars。
  最初的 recon 记录只说「`trust_env=True` → 200」,方向对而机制不对,按它改并不能修好。
- **新增**:探针 `tests/probes/test_ccxt_proxy_blind.py` —— 判据钉在真正决定行为的
  `session.trust_env` 上,零网络(仓规:测试不联网),含阳性对照:裸 ccxt 与「看起来对」的
  `trust_env=True` 写法都必须**仍然**是代理盲的,否则上游改了默认值,这道闸就不再守任何东西。
- **诚实边界**:本容器只能证明「走代理时不再 NetworkError、能取回 3 根 bar」,**不能**证明
  取回的 bar 内容正确 —— okx 的时间戳约定由既有的 `_OPEN_STAMPED_VERIFIED_EXCHANGES` 与
  `audit_bars` 负责,与本次改动无关。
