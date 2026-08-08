## 2026-08-08 · npz 全球面板不是 survivorship-free,而 docstring 把它写成了规格(qs-5kkj,#636)

- **修复**:`NpzMatrixSource` 的 `close_panel` / `ohlcv_panels` / `fetch_bars` 曾在四行里声明
  「survivorship-free by construction」。实测(2026-08-02,fornax `~/dataset/stock_data/us`,
  51 687 ticker × 16 778 日,1962→2026):在有 ≥250 观测的 46 657 只里,**末次观测年份只有 6 个
  不同取值且全部 ≥2021 —— 64 年零退市记录**;ENRN / LEH / WCOM / TWTR / ATVI / SIVB / FRC
  一只都不在 `pairs.txt` 里。改为如实描述:当前在市 ticker 快照 + 向前回填,幸存者偏差极重。
- **根因**:把「NaN 单元被保留、没有前向填充」读成了「退市的名字在矩阵里」—— 前者是**填充
  规则**,后者是**覆盖范围**。五处抄本(adapter + `research/fornax_data_cache.md` /
  `fornax_data_prep.py` / `intl_cross_section_e2e.py` + `qlib_lab/configs/us_dev25_demo.yaml`
  ——最后这份经 `stage_close_panel` 吃的正是同一张 3000 名面板)全是这同一个误读的复制,
  已同步修正。
- **判据方向**:偏差是让结果变好看,所以该面板**安全地站在一个已经为负的判决背后,但不能站在
  一个为正的判决背后** —— 既有 REJECT 仍然成立(甚至被低估),而任何 PASS 在换成含退市的宇宙
  重跑之前都不可采信。新的类 docstring 把用途边界写死:对冲腿 / 机制原型 / 管道测试可用,
  横截面选股判决不可用。
- **探针**(ADR-0012):数据在 fornax、CI 摸不到,所以 `tests/probes/test_qs_5kkj.py` 钉的是
  **假规格本身** —— 读 adapter 源码(AST 取 docstring,全文取注释),问它还有没有这条主张。
  立票时 2 xfail,修好后 9 passed 并摘掉 xfail,留仓作永久回归守卫。守卫是**双向**的:既禁止
  假话回来,也**要求真话留着**(类 docstring 必须含 survivor-biased + 票号)—— 这个缺陷活了
  几个月靠的不是有人写错,是没人被告知,而沉默的 docstring 和骗人的 docstring 对读者是同一
  件事。六个阳性对照里有两个是探针自己踩的坑:第一版逐行匹配,对 `intl_cross_section_e2e.py:7`
  报了「干净」,因为那行把 `survivorship-` / `free:` 断在了行尾;「真话在吗」那条最初大小写
  敏感,一句以句首 `Survivor-biased` 开头的合规警告会被误判成不存在。两个形状都已钉死。
- **闸的边界是白名单,不是全仓扫**:实测检测器跑遍全仓命中 **74 文件 / 127 行**,绝大多数是
  **合法**主张(EODHD SP500-PIT 与 CN-PIT 宇宙**确实**含退市名)。改成全仓扫会立刻常亮,
  而常亮的闸等于没有闸。要扩的是消费方清单本身。
- **未跟进**:消费方影响面(`alpha101` / `systematic` 及 us + 10 国的横截面工作)、
  `data_quality` 里的 survivorship 自检、ledger 正结果复查,均留在 qs-5kkj 的 note 里。
