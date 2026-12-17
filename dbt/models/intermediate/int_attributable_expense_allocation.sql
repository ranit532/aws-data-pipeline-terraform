-- The expense ledger is kept by entity and product, but IFRS 17 measures by group
-- of contracts. Attributable expenses are allocated to the groups of a product by
-- their share of in-force policies in that quarter (equal split if none in force).
with expenses as (
    select entity_code, product_code, reporting_quarter, sum(amount) as attributable_expenses
    from {{ ref('stg_expenses') }}
    where is_attributable
    group by 1, 2, 3
),
groups as (
    select
        entity_code,
        product_code,
        reporting_quarter,
        group_of_contracts_id,
        coalesce(inforce_policy_count, 0)                               as inforce_policy_count,
        sum(coalesce(inforce_policy_count, 0)) over (
            partition by entity_code, product_code, reporting_quarter)  as product_inforce,
        count(*) over (partition by entity_code, product_code, reporting_quarter) as product_groups
    from {{ ref('stg_ifrs17_measurement') }}
)
select
    g.group_of_contracts_id,
    g.entity_code,
    g.product_code,
    g.reporting_quarter,
    case when g.product_inforce > 0
         then cast(g.inforce_policy_count as double) / g.product_inforce
         else 1.0 / g.product_groups end                                  as allocation_share,
    coalesce(e.attributable_expenses, 0) *
    case when g.product_inforce > 0
         then cast(g.inforce_policy_count as double) / g.product_inforce
         else 1.0 / g.product_groups end                                  as actual_attributable_expenses
from groups g
left join expenses e
    on e.entity_code = g.entity_code
   and e.product_code = g.product_code
   and e.reporting_quarter = g.reporting_quarter
