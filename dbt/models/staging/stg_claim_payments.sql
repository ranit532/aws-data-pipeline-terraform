-- Claim payments. SURRENDER payments are investment components (IFRS 17 excludes
-- them from revenue and from insurance service expenses). EXPENSE rows are
-- claims-handling fees, already in the expense ledger.
select
    p.payment_id,
    p.claim_id,
    c.policy_id,
    p.entity_code,
    p.payment_date,
    cast({{ quarter_label('p.payment_date') }} as varchar) as reporting_quarter,
    p.amount,
    p.payment_type,
    p.currency,
    p.payment_type = 'SURRENDER'                    as is_investment_component,
    p.payment_type not in ('SURRENDER', 'EXPENSE')  as is_insurance_claim
from {{ source('silver', 'claim_payments') }} p
left join {{ source('silver', 'claims') }} c on c.claim_id = p.claim_id
