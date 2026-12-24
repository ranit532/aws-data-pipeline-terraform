-- Atomic fact: one row per premium transaction (written, collected, reversed...).
-- The lowest grain in the Gold layer; the quarterly facts summarise this kind of
-- detail. Degenerate dimension: transaction_id. P&L amounts, GBP at the AVERAGE rate.
select
    {{ date_key('t.transaction_date') }}                    as date_key,
    {{ quarter_key('t.reporting_quarter') }}                as quarter_key,
    {{ surrogate_key(['t.policy_id']) }}                    as policy_key,
    {{ surrogate_key(['t.entity_code']) }}                  as entity_key,
    {{ surrogate_key(['p.product_code']) }}                 as product_key,
    {{ surrogate_key(['p.group_of_contracts_id']) }}        as group_of_contracts_key,
    t.transaction_id,
    t.policy_id,
    t.entity_code,
    p.product_code,
    p.group_of_contracts_id,
    t.transaction_date,
    t.reporting_quarter,
    t.transaction_type,
    t.payment_method,
    t.is_cash,
    t.is_written,
    t.currency                                              as local_currency,
    t.amount,
    t.amount * fx.average_rate                              as amount_gbp
from {{ ref('stg_premium_transactions') }} t
left join {{ ref('stg_policies') }} p
    on p.policy_id = t.policy_id
left join {{ ref('int_fx_quarterly') }} fx
    on fx.currency = t.currency and fx.reporting_quarter = t.reporting_quarter
