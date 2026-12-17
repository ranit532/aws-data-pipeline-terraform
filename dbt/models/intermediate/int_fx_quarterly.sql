-- FX into GBP per currency and quarter.
--   closing_rate  : last available rate in the quarter -> balance-sheet items (CSM, own funds, SCR)
--   average_rate  : mean daily rate over the quarter   -> P&L items (revenue, claims, PBT)
with rates as (
    select
        from_currency                                           as currency,
        cast({{ quarter_label('rate_date') }} as varchar)       as reporting_quarter,
        rate_date,
        rate,
        row_number() over (
            partition by from_currency, date_trunc('quarter', rate_date)
            order by rate_date desc
        )                                                       as rn_desc
    from {{ ref('stg_fx_rates') }}
)
select
    currency,
    reporting_quarter,
    max(case when rn_desc = 1 then rate end)    as closing_rate,
    avg(rate)                                   as average_rate,
    count(*)                                    as rate_days
from rates
group by 1, 2
