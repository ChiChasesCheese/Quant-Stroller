## 2026-08-09 · npz 数据契约的假 `pit: true` + crossasset 第二读者零警示(qs-e1nu.17,#659)

- **修复**:三份读**同一批** fornax npz 矩阵的契约 —— `global.equity`(`stock_data/{country}`)、
  `crypto.prices`(`crypto_data`)、`fx.rates`(`fx_data`)—— 都声明 `pit: true` 且 `notes` 对
  宇宙怎么来的只字未提。`_TEMPLATE.yaml:28` 把 `pit` 定义为「point-in-time correct (no
  lookahead)」,而 `pairs.txt` 是 vendor **今日在市名单向前回填**:在**宇宙构造**这一维就是
  前视,退市/下架的名字根本不在矩阵里。按模板自己的定义,这个布尔是假的 ⇒ 翻成 `pit: false`,
  真事实(构造、实测状态、用途边界)写进 `notes`。
- **第二读者**:`quant.data.crossasset` 的 `global_equity_panel` / `fx_panel` / `crypto_panel`
  绕开 qs-5kkj 已修的 `NpzMatrixSource`,读同一批 npz 而 docstring **零警示** —— 后两个根本
  没有 docstring。一个人可以读完契约(`pit: true`)、调完 loader(无警示),全程没被告知任何
  事。三个 loader、公共缝 `_npz_panel`、模块 docstring 都补上警示并指回 `NpzMatrixSource`。
- **schema 裁决(本票 AC 第三问):不新增 `survivorship_free` 字段。** `Contract` 是固定字段
  列表,`from_dict` 按硬编码 `known` 集**过滤**未知键 —— 只在 YAML 里加而不同时改
  `contract.py` / `_TEMPLATE` / `to_dict` / `warehouse_report`,会被**静默丢弃**(YAML 里看着
  有、代码里没有,比不写更坏)。而 `pit` 全仓只有两个消费方(`cli.py:1471` 打印 yes/no、
  `warehouse_report.py:269` 拷进报告),**零闸依赖它**。零闸消费者的新字段不值那四处改动 ⇒
  走轻量:布尔翻正 + notes 写实。裁决由
  `test_an_unknown_contract_field_is_silently_dropped_schema_ruling` 钉成可执行事实。
- **范围纪律(本次最容易出错的地方)**:只有 `stock_data/us` 被实测过(qs-5kkj,2026-08-02,
  64 年零退市)。`fx_data` 是货币对宇宙、`crypto_data` 是交易对宇宙,**都不是股票退市宇宙,
  谁也没量过**。所以它们只说「同款 currently-listed-snapshot 构造,**未实测**」,`pit: false`
  记录的是**「PIT 这个主张没有证据」**,不是「偏差已被量化」。FX 尤其:货币对因改制/换锚/
  欧元 legacy 退役离场而非破产,效应的大小甚至方向都未知。探针的 `borrows_us_evidence` 硬性
  禁止把 ENRN / 51 687 那批 us 专属证据冒领过去 —— 用一次修复制造一条新的假事实,是**更难
  发现**的那种,因为它长得像刚被核实过。
- **探针**(`tests/probes/test_qs_e1nu_17.py`,ADR-0012):红版单独 commit,**4 xfail(strict)
  + 5 阳性对照绿**;修复后摘标记,9 全绿。数据在 fornax、CI 摸不到,所以钉的是**规格文本**
  而非数据(qs-5kkj 同款约束)。守卫**双向**:既要求真警示在(`warns_about_the_universe`),
  也禁止越界主张回来(`borrows_us_evidence`)。检测器是**双语**的 —— 契约 notes 是英文、
  `crossasset` docstring 是中文,一个只认英文的检测器等于在规定散文用哪种语言。
- **防误伤的阳性对照**:全仓 32 份契约声明 `pit: true`,其中 `cn.index_components` /
  `us.edgar_fundamentals` / `macro.vintage` 是**真 PIT**,探针要求它们**保持 `true`** ——
  没有这条,「三份 npz 变 False」也可能只是有人把 `pit` 这个字段整体废掉了,而那不是诚实,
  是把仪表拆了。探针还在修复过程中抓到了**本次修复自己的一个洞**:`global.equity` 的 notes
  初稿说了构造、说了后果,却漏了 `survivor-biased` 这个词,读者搜不到也连不上那份实测。
- **顺带**:`crossasset.py` 按 qs-5kkj 白名单注释的要求(「任何新的 npz 面板消费方都要加进
  来」)加进 `test_qs_5kkj.py` 的 `_NOTES` —— 它此前一直因为**沉默**而在那条闸上是绿的;同时
  删掉该测试 docstring 里写死的「五份抄本」计数(清单要随消费方增长,抄进散文的计数下次增长
  就静默变成假话)。`docs/reference/capabilities.md` 的 `data.crossasset` 行补上同一句警示 ——
  docsgov impact 硬闸点名,且它是对的:该行把三个 npz loader 与期货/期权/商品并列成同质能力,
  而**紧挨着的下一行** `data.universe` 写着「去幸存者偏差 PIT S&P 500」。
- **未跟进**:npz 数据本身与消费方逻辑(`alpha101` / `systematic` / 横截面实验的影响面)不在
  本票,归 qs-22e7。`docs/deep/data-warehouse.md` 的 pit 列仍显示旧的 `yes` —— 那是生成器
  (`quant warehouse-report`)的产物,需要一次 fornax 库存扫描才能重生成,离机重跑会把可达性
  列清空,故留给下一次在 fornax 上的刷新。
