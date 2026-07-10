# Polymarket Phase 0 判决 note(初判,2026-07-10)

样本:本地 lake top-volume resolved 子集(**96,916 个市场价格全史**,markets 层已收全
155,197 个 volume≥$50k 的 resolved 市场;12h 网格)。Phase 0 主判决用 volume≥$100k 的
11,758 个事件;三个策略探针各自扩到 35k/3k/相应样本。**fornax 全量 lake(≥$5k 含体育长尾,
多日累积中)跑完后用同一脚本复核,但方向性结论预期不变**(样本已是流动性最好的头部,
加长尾只会让费后结论更差)。脚本:`research/polymarket_phase0.py` +
`research/pm_probe_{favorite,reversal,sweep}.py`(三个并行 agent 实现,探针 JSON 在
lake `probes/`)。

## 预注册三问判决

**Q1 favorite/longshot 费后边际(n_trials=2 预注册)→ 两侧全灭,taker 持有线关闭。**
校准表本身惊人地好(Brier 0.071;bin[0,0.1) implied 1.8% vs realized 1.8%——极端档几乎
完美定价)。favorite 侧 all(n=1,534)费后 −0.34%/$1、CI 含 0;组合视角(预注册格
h=30d/thr≥0.80)月度 Sharpe **−0.97**。longshot 买侧 all(n=8,797)**−44%/$1**——溢价
存在但只对卖方/做市方可得。唯一正格 economics favorites(+8~12%,n≤41,hit≈100%)是
2024-26 单一降息 regime 的小样本幻象(63 格多重检验),入观察名单不作数。
**判决:按预注册规则,无品类过 CI 闸 → alpha 线(taker 侧持有到结算)关闭,数据层+overlay
保留。**

**Q2 概率路径 12h 结构(诊断)→ 触发阈值但证伪为微观结构噪声。**
pooled lag-1 自相关 −0.094(t=−37.5,n=8,233)远超 |t|≥3——但可交易性探针证伪:
①隔步信号重跑抹掉 ~90% 收益(gross Sharpe 11.1→1.34);②低流动性反转单调更强
(AC −0.147 vs 高流动性 −0.107)。两项 bounce 检验同向 = **主要是 bid-ask bounce**。
每步 ~101bps 的 gross"edge"恰与买卖价差同量级;150bps 成本档打穿(−100%)。
**判决:REJECT 作为策略;正确用途是把 ~10% 报价噪声当微观结构度量事实**,给后续任何
Polymarket 回测的成本模型定标。细数据升优先级的动机变弱,HyperSync/常驻票维持后置。

**Q3 尾部保险定价(overlay 核算)→ 基准成立,溢价温和。**
geopolitics 尾部(YES≤0.3,n=791,免 taker 费档):hit 5.9% vs implied 6.4%,买 $1 尾部
YES 期望损耗 **−49.6%**。相对定价溢价 ≈8%(6.4/5.9)——**尾部保险不贵**,二元凸性的
成本主要是"事件不发生就烧掉本金"的结构本身而非定价剥削。overlay 保险腿可按
"预算 × 期望损耗 50%"设计;与 zz1000 sleeve 的回撤对照实验留组合层(需 sleeve 净值
月度对齐,backlog)。

## 附带策略探针:收敛扫尾(cash sweep)→ 朴素版 REJECT,一个窄切片探针级存活

朴素版("买一切 ≥0.90 临近结算")死:63 格全表月度组合 Sharpe **−1.26**(40 个月,
被 crypto 价格档主导);[0.98,1) 档费用是 gross 的 0.76–3.1×(politics D=5 净 +0.01¢
=费后恰好归零);最差尾全是 crypto 价格档(0.92 入场直接翻 0,单笔 −102%——那不是
oracle 翻案,是把 delta-one crypto 赌注误标成"高确定")。
**窄切片探针级 PASS(待订单簿点差复核,不足以 promotion)**:D=10、[0.95,0.98) 档、
剔 crypto —— sports +2.9¢/politics +2.3¢/economics +2.1¢ per $1,hit 99–100%;
**geopolitics 因 0 费在 [0.98,1) 档也保持正(+0.5–0.6¢,样本内全胜)——费率表本身
就是品类选择的 edge**。caveats:2–3¢ 的 edge 与点差同量级(真实 taker 成交可能砍半)、
D=10 每品类 n=7–49、全胜格的 oracle 翻案尾在样本外。下一步若开这条线:先用 CLOB
`/book` 实测 0.95–0.98 档的真实点差,再决定是否走闸。

## 元结论(与本仓库跨市场定律互证)

**公开、粗粒度(12h)、taker 侧的 Polymarket edge 费后全灭**——三个文献/坊间"牛逼策略"
(favorite 收割/路径反转/收敛扫尾)全部死于 2026 费率表 + 点差,和 US/CN 的
"intra-bar gross 信号死于成本墙"“朴素单因子全 REJECT"是同一条定律的第五个市场版本。
Polymarket 的结构性活路(若有)在:①**maker 侧**(收费表的另一边:返佣+点差,C 档,
等于开新店);②**事件概率模型 vs 市场分歧**(需要领域模型,B/A 档混合);③**overlay
保险腿**(Q3 已给定价基准,唯一免费品类恰是 geopolitics)。数据层资产(155k 市场元数据
+ 96k 价格史 + 归档管线)与判决本身是本轮的正资产。

Caveats(全部偏乐观方向):12h 网格价为 mid/last 打印未计点差;2026 费率追溯至零费时代
样本;年化上界假设资金无缝滚动;top-volume 子集(长尾只会更差)。
