-- The solvency ratio drivers of each entity-quarter must add up to the ratio change.
select entity_code, reporting_quarter,
       sum(ratio_impact) as explained,
       max(closing_solvency_ratio) - max(opening_solvency_ratio) as actual_change
from {{ ref('fct_solvency_ratio_drivers') }}
group by 1, 2
having abs(sum(ratio_impact) - (max(closing_solvency_ratio) - max(opening_solvency_ratio))) > 0.0001
