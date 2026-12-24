-- Dimension: policies and policyholders, at their latest state (SCD type 1:
-- Silver keeps the latest version of each policy, so a change of status
-- overwrites the old value). Grain: one row per policy.
select
    {{ surrogate_key(['policy_id']) }}                      as policy_key,
    policy_id,
    entity_code,
    product_code,
    portfolio_id,
    group_of_contracts_id,
    cohort_year,
    profitability_group,
    measurement_model,
    inception_date,
    expiry_date,
    premium_frequency,
    annual_premium,
    sum_assured,
    currency                                                as local_currency,
    policyholder_age,
    case
        when policyholder_age < 30 then '18-29'
        when policyholder_age < 40 then '30-39'
        when policyholder_age < 50 then '40-49'
        when policyholder_age < 60 then '50-59'
        when policyholder_age < 70 then '60-69'
        else '70+'
    end                                                     as age_band,
    gender,
    smoker,
    distribution_channel,
    status,
    status_date,
    is_in_force
from {{ ref('stg_policies') }}
