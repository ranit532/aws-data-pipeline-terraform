-- Conformed dimension: every calendar quarter in dim_date, so facts at any grain
-- (quarterly valuations and daily transactions alike) find their quarter.
-- quarter_key is a smart key (2026Q3 -> 20263). has_valuation_results marks the
-- quarters the valuation engine has produced IFRS 17 / Solvency II results for;
-- the quarterly reporting facts only exist for those.
with quarters as (
    select
        quarter_key,
        reporting_quarter,
        min(calendar_year)      as reporting_year,
        min(calendar_quarter)   as quarter_of_year,
        min(full_date)          as quarter_start_date,
        max(full_date)          as quarter_end_date
    from {{ ref('dim_date') }}
    group by 1, 2
),
valuations as (
    select reporting_quarter, max(valuation_date) as valuation_date
    from {{ ref('stg_ifrs17_measurement') }}
    group by 1
)
select
    q.quarter_key,
    q.reporting_quarter,
    q.quarter_start_date,
    q.quarter_end_date,
    q.reporting_year,
    q.quarter_of_year,
    v.valuation_date,
    v.reporting_quarter is not null     as has_valuation_results
from quarters q
left join valuations v on v.reporting_quarter = q.reporting_quarter
