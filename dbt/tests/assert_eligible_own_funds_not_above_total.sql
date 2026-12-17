-- Tiering limits can only reduce own funds.
select entity_code, reporting_quarter, eligible_own_funds, total_own_funds
from {{ ref('fct_solvency_position') }}
where eligible_own_funds > total_own_funds + 0.01
