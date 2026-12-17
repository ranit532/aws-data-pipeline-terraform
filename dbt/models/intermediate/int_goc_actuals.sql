-- Actual cash flows per group of contracts and quarter, in local currency:
-- premiums received (cash only), insurance claims paid, and investment components
-- (surrenders) kept apart because IFRS 17 excludes them from the P&L.
with premiums as (
    select p.group_of_contracts_id, t.reporting_quarter, sum(t.amount) as actual_premiums
    from {{ ref('stg_premium_transactions') }} t
    join {{ ref('stg_policies') }} p on p.policy_id = t.policy_id
    where t.is_cash
    group by 1, 2
),
payments as (
    select
        p.group_of_contracts_id,
        c.reporting_quarter,
        sum(case when c.is_insurance_claim then c.amount else 0 end)       as actual_claims,
        sum(case when c.is_investment_component then c.amount else 0 end)  as actual_investment_component,
        count(distinct case when c.is_insurance_claim then c.claim_id end)  as claims_paid_count
    from {{ ref('stg_claim_payments') }} c
    join {{ ref('stg_policies') }} p on p.policy_id = c.policy_id
    group by 1, 2
)
select
    coalesce(pr.group_of_contracts_id, pa.group_of_contracts_id)  as group_of_contracts_id,
    coalesce(pr.reporting_quarter, pa.reporting_quarter)          as reporting_quarter,
    coalesce(pr.actual_premiums, 0)                               as actual_premiums,
    coalesce(pa.actual_claims, 0)                                 as actual_claims,
    coalesce(pa.actual_investment_component, 0)                   as actual_investment_component,
    coalesce(pa.claims_paid_count, 0)                             as claims_paid_count
from premiums pr
full outer join payments pa
    on pa.group_of_contracts_id = pr.group_of_contracts_id
   and pa.reporting_quarter = pr.reporting_quarter
