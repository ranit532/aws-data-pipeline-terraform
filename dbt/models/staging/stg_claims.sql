select
    claim_id,
    policy_id,
    entity_code,
    product_code,
    loss_date,
    reported_date,
    claim_type,
    status,
    coalesce(case_reserve, 0)                       as case_reserve,
    coalesce(paid_to_date, 0)                       as paid_to_date,
    coalesce(paid_to_date, 0) + coalesce(case_reserve, 0) as incurred_to_date,
    closed_date,
    currency,
    status in ('OPEN', 'REOPENED')                  as is_open
from {{ source('silver', 'claims') }}
