-- A CSM can never be negative: losses go to the loss component instead.
select group_of_contracts_id, reporting_quarter, csm_closing
from {{ ref('fct_ifrs17_csm_rollforward') }}
where csm_closing < -0.01
