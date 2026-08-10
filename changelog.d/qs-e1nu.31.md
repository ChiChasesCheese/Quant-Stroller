## 2026-08-09 · 宏观仓的相对根让每个 Sharpe 跟着 cwd 走(qs-e1nu.31,#666)

- **修复**:`short_rate_series` 建的是 `MacroStore(root="market_data/macro")` —— **相对路径**,
  按进程 cwd 解析,而 `MacroStore.__init__` 会把它 mkdir 出来,`load_macro` 随后发现是空仓就
  **从 vendor 取**。它是 `run_experiment`(`harness.py:640`)的融资费率来源,所以**从仓根以外
  的任何目录跑批 = 静默联网 + 判决数字漂移 + 在别人目录里建树**。qs-e1nu.14(#660)用真 vendor
  实测:从 `/tmp` 跑创建了 `/tmp/market_data/macro/UST3M.csv`(114KB),融资费均值
  `0.005739 → 0.000555`,每条 Sharpe 跟着动。修后实测:baseline golden 三个 case
  (`low_vol_long` / `momentum_12_1_ls` / `high_52w_long`)从仓根与从临时目录跑,verdict /
  Sharpe / financing_rate **逐位相同**且与 #660 的 GOLDEN 钉一致,vendor 调用数 0/0。
- **变更**:`MacroStore` 的相对 `root` 现在锚在 `PROJECT_ROOT`(仓内 18 个调用点都写着
  `"market_data/macro"`,它们说的都是「committed 那个仓」);绝对路径照旧。建仓对象**不再
  mkdir** —— 目录推迟到写路径(`write` / `record_fetch`)才建,只读调用方(web dataset 列表、
  offline 的短端利率)不会因为「问一句有没有」就在别人的树里留下空目录。
- **新增**:`load_macro` / `macro_panel` 的 `offline=` —— 只服务仓里已有的,不建 source、
  不取 gap、也**不记 fetch envelope**(记了会把没取过的窗口标成已覆盖)。判决路径要的就是
  这个模式:一个「可能被 vendor 应答、也可能没有」的数字不可复现。同时给
  `short_rate_series` 加 `store=` / `allow_network=`,默认 offline。
- **变更**:`source` 标签现在能区分缓存与网络。此前无论缓存命中还是联网重取都返回
  `"ust3m"`(它标的是哪条**序列**应答,不是从哪个**仓**读),`assert source == "ust3m"`
  这类守卫在重取时照样绿 —— #660 只能靠「数字动了而标签没动」反推。vendor 应答现在标
  `"ust3m:network"`,且只有显式 `allow_network=True` 才可能发生。
- **新增**:`tests/probes/test_qs_e1nu_31.py`(ADR-0012)—— 五条主张 + 四条阳性对照,零联网
  (vendor 缝换计数桩 + socket 守卫,「零联网」是数出来的不是承诺的)。红态证据留在提交
  `dbb3a9cb`。另有 `tests/macro/` 的契约测试(相对根锚定 / 建仓不碰盘 / offline 三态)。
- **已知未修**:`run_experiment` 把这个标签**丢掉**(`_rate, _ = short_rate_series(...)`),
  ledger 的 `financing_source` 一律记 `"explicit"`,分不出「真曲线」与「4% 兜底」——
  另立 qs-e1nu.33,因为接通它要动 baseline golden 的钉,该独立 regold。
