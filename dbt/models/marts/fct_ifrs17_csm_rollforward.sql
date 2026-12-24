-- IFRS 17 roll-forward of the contractual service margin, risk adjustment and loss
-- component per group of contracts and quarter. Balance-sheet amounts, so GBP uses
-- the quarter's CLOSING rate.
select
    {{ quarter_key('m.reporting_quarter') }}  as quarter_key,
    {{ surrogate_key(['m.entity_code']) }}  as entity_key,
    {{ surrogate_key(['m.product_code']) }}  as product_key,
    {{ surrogate_key(['m.group_of_contracts_id']) }}  as group_of_contracts_key,
    m.reporting_quarter,
    m.valuation_date,
    m.entity_code,
    m.product_code,
    m.portfolio_id,
    m.group_of_contracts_id,
    m.cohort_year,
    m.profitability_group,
    m.measurement_model,
    m.currency                                          as local_currency,
    fx.closing_rate                                     as fx_closing_rate,
    -- local currency
    m.csm_opening,
    m.csm_new_business,
    m.csm_interest_accretion,
    m.csm_changes_in_estimates,
    m.csm_release,
    m.csm_closing,
    m.ra_opening,
    m.ra_new_business,
    m.ra_changes_in_estimates,
    m.ra_release,
    m.ra_closing,
    m.lc_opening,
    m.lc_new_business,
    m.lc_changes_in_estimates,
    m.lc_release,
    m.lc_closing,
    m.bel_opening,
    m.bel_closing,
    m.coverage_units_current,
    m.locked_in_rate,
    m.current_discount_rate_10y,
    -- GBP at closing rate
    m.csm_opening * fx.closing_rate                     as csm_opening_gbp,
    m.csm_new_business * fx.closing_rate                as csm_new_business_gbp,
    m.csm_interest_accretion * fx.closing_rate          as csm_interest_accretion_gbp,
    m.csm_changes_in_estimates * fx.closing_rate        as csm_changes_in_estimates_gbp,
    m.csm_release * fx.closing_rate                     as csm_release_gbp,
    m.csm_closing * fx.closing_rate                     as csm_closing_gbp,
    m.ra_closing * fx.closing_rate                      as ra_closing_gbp,
    m.lc_closing * fx.closing_rate                      as lc_closing_gbp,
    m.bel_closing * fx.closing_rate                     as bel_closing_gbp,
    -- roll-forward check: should be ~0
    m.csm_opening + m.csm_new_business + m.csm_interest_accretion
        + m.csm_changes_in_estimates - m.csm_release - m.csm_closing as csm_rollforward_difference
from {{ ref('stg_ifrs17_measurement') }} m
left join {{ ref('int_fx_quarterly') }} fx
    on fx.currency = m.currency
   and fx.reporting_quarter = m.reporting_quarter
