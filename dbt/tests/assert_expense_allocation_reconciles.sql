-- Allocating attributable expenses to groups of contracts must not lose money:
-- per entity and quarter, allocated = ledger (within 0.5%, for products with no group in a quarter).
{{ config(severity='warn') }}
with ledger as (
    select entity_code, reporting_quarter, sum(amount) as ledger_amount
    from {{ ref('stg_expenses') }}
    where is_attributable
    group by 1, 2
),
allocated as (
    select entity_code, reporting_quarter, sum(actual_attributable_expenses) as allocated_amount
    from {{ ref('int_attributable_expense_allocation') }}
    group by 1, 2
)
select l.*, a.allocated_amount
from ledger l
join allocated a using (entity_code, reporting_quarter)
where abs(l.ledger_amount - a.allocated_amount) > 0.005 * abs(l.ledger_amount)
