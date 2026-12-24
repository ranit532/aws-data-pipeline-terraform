-- Atomic fact: one row per claim payment. Degenerate dimension: payment_id.
-- SURRENDER payments are investment components and EXPENSE payments are fees:
-- neither is an insurance claim under IFRS 17 (see is_insurance_claim).
-- P&L amounts, GBP at the AVERAGE rate.
select
    {{ date_key('pay.payment_date') }}                      as date_key,
    {{ quarter_key('pay.reporting_quarter') }}              as quarter_key,
    {{ surrogate_key(['pay.claim_id']) }}                   as claim_key,
    {{ surrogate_key(['pay.policy_id']) }}                  as policy_key,
    {{ surrogate_key(['pay.entity_code']) }}                as entity_key,
    {{ surrogate_key(['c.product_code']) }}                 as product_key,
    {{ surrogate_key(['p.group_of_contracts_id']) }}        as group_of_contracts_key,
    pay.payment_id,
    pay.claim_id,
    pay.policy_id,
    pay.entity_code,
    c.product_code,
    p.group_of_contracts_id,
    pay.payment_date,
    pay.reporting_quarter,
    pay.payment_type,
    pay.is_insurance_claim,
    pay.is_investment_component,
    pay.currency                                            as local_currency,
    pay.amount,
    pay.amount * fx.average_rate                            as amount_gbp
from {{ ref('stg_claim_payments') }} pay
left join {{ ref('stg_claims') }} c
    on c.claim_id = pay.claim_id
left join {{ ref('stg_policies') }} p
    on p.policy_id = pay.policy_id
left join {{ ref('int_fx_quarterly') }} fx
    on fx.currency = pay.currency and fx.reporting_quarter = pay.reporting_quarter
