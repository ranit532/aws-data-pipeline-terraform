-- CSM opening + movements must equal closing for every group and quarter.
select group_of_contracts_id, reporting_quarter, csm_rollforward_difference
from {{ ref('fct_ifrs17_csm_rollforward') }}
where abs(csm_rollforward_difference) > 0.01
