## 2026-07-29 · minimum_gate_length — 把闸门的「还差多少」反解成年数 (qs-jniu,#607)

- **新增**:`quant.experiment.stats.minimum_gate_length(n_trials, sr, …)` ——
  `deflated_sharpe_gate` 对**样本长度**的精确反解,补上三角形缺的一角(`max_trials` 解 N、
  `breakeven_sharpe` 解 SR、这个解 T)。已有的 `minimum_backtest_length` 是 2014 论文的经验闭式,
  假定 trial 离散度为 1 且从不计算 PSR,**把本仓闸门的真实要求低估 2.4 倍(386 trials)到 17 倍
  (1 trial)** —— 两个函数都留,并各自在 docstring 里指向对方;有测试钉住这个倍数,一旦收敛就该
  删掉一个。它求解的是一个**不动点**而非公式:expected-max benchmark 由 `√(ppy/n_obs)` 构成,
  所以加长记录同时降低门槛并锐化估计 —— **加长样本买两次证据**。契约是「最小的、够用的整数根数」
  (这么多根过闸,少一根不过),用整数二分求解,因为条件是阶梯函数,连续求根器会落在平台内部并朝
  错误一侧取整。

- **新增**:`research/dsr_frontier_scan.py` 把它扫过整本 ledger,把 REJECT 分成三类 ——
  **sample-bound**(窗口太短,信号从未被真正检验)/ **discipline-bound**(预注册能过,被自己的
  搜索淹没)/ **signal-bound**(需要换机制,不是再扫一遍)。137 个家族的结论是 5 / 22 / 97,
  而中位 REJECT 家族按实际搜索量需要 49.7 年、预注册只需 24.4 年(2.0×)。
