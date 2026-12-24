-- Conformed dimension: one row per calendar day, from the earliest date any fact
-- or dimension refers to (policy inception) to the end of next year.
-- date_key is a smart key (2026-12-17 -> 20261217).
with bounds as (
    select
        cast(min(inception_date) as date)                                       as first_date,
        cast(date_add('year', 2, date_trunc('year', max(status_date))) as date) as end_exclusive
    from {{ ref('stg_policies') }}
),
days as (
    -- Whole-day offsets from the first date, so every row is a DATE (not a timestamp).
    select date_add('day', n, first_date) as full_date
    from bounds
    cross join unnest(sequence(0, date_diff('day', first_date, end_exclusive) - 1)) as t(n)
)
select
    {{ date_key('full_date') }}                                     as date_key,
    full_date,
    year(full_date)                                                 as calendar_year,
    quarter(full_date)                                              as calendar_quarter,
    cast({{ quarter_label('full_date') }} as varchar)               as reporting_quarter,
    {{ quarter_key(quarter_label('full_date')) }}                   as quarter_key,
    month(full_date)                                                as month_of_year,
    date_format(full_date, '%M')                                    as month_name,
    day(full_date)                                                  as day_of_month,
    day_of_week(full_date)                                          as day_of_week,
    date_format(full_date, '%W')                                    as day_name,
    day_of_week(full_date) in (6, 7)                                as is_weekend,
    full_date = cast({{ quarter_end('full_date') }} as date)        as is_quarter_end,
    full_date = cast(date_add('day', -1, date_add('month', 1, date_trunc('month', full_date))) as date)
                                                                    as is_month_end
from days
