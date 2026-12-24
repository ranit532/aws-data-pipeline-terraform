-- Dimension: what moves own funds and the solvency ratio. The own-funds movement
-- drivers come from the valuation data; TIERING_LIMITS and SCR_CHANGE are the two
-- extra drivers fct_solvency_ratio_drivers derives.
with drivers as (
    select distinct driver, 'OWN_FUNDS' as driver_group from {{ ref('stg_sii_own_funds_movements') }}
    union all select 'TIERING_LIMITS', 'OWN_FUNDS'
    union all select 'SCR_CHANGE', 'SCR'
)
select
    {{ surrogate_key(['driver']) }}                         as driver_key,
    driver,
    driver_group,
    case driver
        when 'OPERATING_CAPITAL_GENERATION' then 'Expected profit emerging from the in-force book'
        when 'NEW_BUSINESS_STRAIN'          then 'Capital consumed by writing new business'
        when 'ECONOMIC_VARIANCE'            then 'Market movements versus assumptions'
        when 'ASSUMPTION_CHANGES'           then 'Changes to non-economic assumptions'
        when 'MODEL_CHANGES'                then 'Changes to valuation models'
        when 'DIVIDENDS'                    then 'Dividends paid or foreseeable'
        when 'CAPITAL_ISSUANCE'             then 'New capital raised'
        when 'TAX_AND_OTHER'                then 'Tax and other movements'
        when 'TIERING_LIMITS'               then 'Change in own funds made ineligible by the tiering limits'
        when 'SCR_CHANGE'                   then 'Change in the SCR itself'
    end                                                     as description
from drivers
