-- singular test: the publication stamp must be at least 3 days after report_date (Tuesday snapshot, Friday release).
-- Any early/missing published_at signals a look-ahead incident; any returned row FAILs.
{{ config(enabled=var('cot_path', '') != '') }}
select *
from {{ ref('stg_cot') }}
where published_at is null
   or published_at < report_date + interval 3 day
