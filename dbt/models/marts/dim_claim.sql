-- Dimension: claims, at their latest state (SCD type 1). Grain: one row per claim.
-- Reserve and paid amounts are measures, so they stay out of the dimension
-- (payments are in fct_claim_payments).
select
    {{ surrogate_key(['claim_id']) }}                       as claim_key,
    claim_id,
    policy_id,
    entity_code,
    product_code,
    claim_type,
    status,
    is_open,
    loss_date,
    reported_date,
    closed_date,
    date_diff('day', loss_date, reported_date)              as reporting_delay_days
from {{ ref('stg_claims') }}
