-- One row per IFRS 17 group of contracts (entity x product x annual cohort x profitability).
with latest as (
    select
        *,
        row_number() over (partition by group_of_contracts_id order by valuation_date desc) as rn
    from {{ ref('stg_ifrs17_measurement') }}
)
select
    {{ surrogate_key(['group_of_contracts_id']) }}  as group_of_contracts_key,
    group_of_contracts_id,
    portfolio_id,
    entity_code,
    product_code,
    cohort_year,
    profitability_group,
    measurement_model,
    transition_approach,
    valuation_date      as latest_valuation_date,
    inforce_policy_count as latest_inforce_policy_count
from latest
where rn = 1
