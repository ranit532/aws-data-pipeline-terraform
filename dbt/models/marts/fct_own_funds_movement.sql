-- Analysis of change in total Solvency II own funds per entity and quarter.
-- opening + sum(drivers) = closing.
with drivers as (
    select
        m.reporting_quarter,
        m.valuation_date,
        m.entity_code,
        m.currency                              as local_currency,
        m.driver,
        m.amount,
        m.amount * fx.closing_rate              as amount_gbp
    from {{ ref('stg_sii_own_funds_movements') }} m
    left join {{ ref('int_fx_quarterly') }} fx
        on fx.currency = m.currency and fx.reporting_quarter = m.reporting_quarter
),
positions as (
    select
        entity_code,
        reporting_quarter,
        total_own_funds                                         as closing_own_funds,
        lag(total_own_funds) over (partition by entity_code order by valuation_date) as opening_own_funds
    from {{ ref('fct_solvency_position') }}
)
select
    {{ quarter_key('d.reporting_quarter') }}  as quarter_key,
    {{ surrogate_key(['d.entity_code']) }}  as entity_key,
    {{ surrogate_key(['d.driver']) }}  as driver_key,
    d.*,
    p.opening_own_funds,
    p.closing_own_funds
from drivers d
left join positions p
    on p.entity_code = d.entity_code and p.reporting_quarter = d.reporting_quarter
