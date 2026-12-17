-- Premium ledger. WRITTEN is the accounting entry; COLLECTED and REVERSAL are the
-- cash movements. Summing every row double counts premium, so the flags below are
-- the only supported way to aggregate.
select
    transaction_id,
    policy_id,
    entity_code,
    transaction_date,
    cast({{ quarter_label('transaction_date') }} as varchar)   as reporting_quarter,
    transaction_type,
    amount,
    payment_method,
    currency,
    transaction_type in ('COLLECTED', 'REVERSAL')               as is_cash,
    transaction_type = 'WRITTEN'                                as is_written
from {{ source('silver', 'premium_transactions') }}
