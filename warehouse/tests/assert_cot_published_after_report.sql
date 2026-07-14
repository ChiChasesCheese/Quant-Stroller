-- singular 测试:发布戳必须在 report_date 至少 3 天之后(周二快照周五发布)。
-- 任何提早/缺失的 published_at 都是 lookahead 事故信号 —— 返回行即 FAIL。
{{ config(enabled=var('cot_path', '') != '') }}
select *
from {{ ref('stg_cot') }}
where published_at is null
   or published_at < report_date + interval 3 day
