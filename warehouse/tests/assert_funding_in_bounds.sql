-- singular 测试:单期 |funding_rate| > 2% = 数据故障信号。阈值取 2% 而非直觉的 1%,
-- 因为实测存在真实的 >1% 打印:SOLUSDT 在 FTX 崩盘窗(2022-11-09..11)连续打到 -2.0%
-- 的 clamp 上限,且 interval 实时从 8h 切 4h 再切 2h——|rate| 恰好顶在 0.02,是真数据。
-- 解析/单位错误(x100 之类)会大幅越过 2%,仍会被抓住。返回行数 > 0 即失败。
{{ config(enabled=var('crypto_funding_path', '') != '') }}
select symbol, funding_time, funding_rate
from {{ ref('stg_crypto_funding') }}
where abs(funding_rate) > 0.02
