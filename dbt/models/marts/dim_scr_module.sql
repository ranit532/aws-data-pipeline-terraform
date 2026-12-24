-- Dimension: Solvency II standard formula SCR modules and sub-modules.
-- Diversification and loss-absorbing adjustments are rows of their own, so the
-- sum of fct_scr_breakdown over all modules of an entity and quarter is the SCR.
select distinct
    {{ surrogate_key(['module', 'sub_module']) }}           as scr_module_key,
    module,
    sub_module,
    case when module = 'BSCR_DIVERSIFICATION' or sub_module = 'INTRA_MODULE_DIVERSIFICATION'
         then 'DIVERSIFICATION' else module end             as module_group,
    module not in ('BSCR_DIVERSIFICATION', 'ADJUSTMENTS', 'OPERATIONAL')
        and sub_module <> 'INTRA_MODULE_DIVERSIFICATION'    as is_gross_risk_charge
from {{ ref('stg_sii_scr') }}
