-- Standard formula SCR by module and sub-module, with GBP at the CLOSING rate.
-- Diversification and loss-absorbing adjustments are negative rows, so the sum
-- over all rows of an entity and quarter is the SCR.
select
    {{ quarter_key('s.reporting_quarter') }}  as quarter_key,
    {{ surrogate_key(['s.entity_code']) }}  as entity_key,
    {{ surrogate_key(['s.module', 's.sub_module']) }}  as scr_module_key,
    s.reporting_quarter,
    s.valuation_date,
    s.entity_code,
    s.currency                                  as local_currency,
    s.module,
    s.sub_module,
    s.module not in ('BSCR_DIVERSIFICATION', 'ADJUSTMENTS', 'OPERATIONAL')
        and s.sub_module <> 'INTRA_MODULE_DIVERSIFICATION'  as is_gross_risk_charge,
    case when s.module = 'BSCR_DIVERSIFICATION' or s.sub_module = 'INTRA_MODULE_DIVERSIFICATION'
         then 'DIVERSIFICATION' else s.module end      as module_group,
    s.amount,
    s.amount * fx.closing_rate                  as amount_gbp
from {{ ref('stg_sii_scr') }} s
left join {{ ref('int_fx_quarterly') }} fx
    on fx.currency = s.currency and fx.reporting_quarter = s.reporting_quarter
