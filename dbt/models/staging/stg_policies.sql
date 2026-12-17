-- One row per policy, with readable profitability buckets and an in-force flag.
select
    policy_id,
    entity_code,
    product_code,
    portfolio_id,
    group_of_contracts_id,
    cohort_year,
    case profitability_group
        when 'ONR' then 'ONEROUS'
        when 'NSR' then 'NO_SIGNIFICANT_RISK'
        else 'OTHER'
    end                                             as profitability_group,
    measurement_model,
    inception_date,
    expiry_date,
    premium_frequency,
    annual_premium,
    sum_assured,
    currency,
    policyholder_age,
    gender,
    smoker,
    distribution_channel,
    status,
    status_date,
    status = 'IN_FORCE'                             as is_in_force
from {{ source('silver', 'policies') }}
