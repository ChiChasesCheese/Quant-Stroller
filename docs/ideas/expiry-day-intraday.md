# Expiry-day 日内结构（ETF 5m）

## 这是什么（一句话）

在美股月度期权到期日（每月第三个周五）附近，用 5 分钟粒度看流动性 ETF（如 SPY）是否有可交易的尾盘结构效应。

## 背后的知识点

到期日附近对冲与滚动会改变短时供需。若毛利盖不住点差的两倍，就不是可交易 edge（成本墙）。

## 我们实测的结果

见 `research/expiry_day_intraday_e2e.py` + ledger family `expiry_day_intraday`。成本墙：尾盘窗平均 |收益| ≥ 2× half-spread。
