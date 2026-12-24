-- Actual versus expected (A vs E) per group of contracts and quarter. Expected
-- cash flows come from the valuation engine; actuals come from the ledgers.
-- variance = actual - expected (positive premium variance is good, positive
-- claims / expense variance is bad). P&L basis, GBP at the AVERAGE rate.
with joined as (
    select
        m.reporting_quarter,
        m.valuation_date,
        m.entity_code,
        m.product_code,
        m.group_of_contracts_id,
        m.cohort_year,
        m.profitability_group,
        m.measurement_model,
        m.currency                                          as local_currency,
        fx.average_rate                                     as fx_average_rate,
        m.expected_premiums,
        coalesce(a.actual_premiums, 0)                      as actual_premiums,
        m.expected_claims,
        coalesce(a.actual_claims, 0)                        as actual_claims,
        m.expected_investment_component,
        coalesce(a.actual_investment_component, 0)          as actual_investment_component,
        m.expected_expenses,
        coalesce(e.actual_attributable_expenses, 0)         as actual_expenses
    from {{ ref('stg_ifrs17_measurement') }} m
    left join {{ ref('int_goc_actuals') }} a
        on a.group_of_contracts_id = m.group_of_contracts_id
       and a.reporting_quarter = m.reporting_quarter
    left join {{ ref('int_attributable_expense_allocation') }} e
        on e.group_of_contracts_id = m.group_of_contracts_id
       and e.reporting_quarter = m.reporting_quarter
    left join {{ ref('int_fx_quarterly') }} fx
        on fx.currency = m.currency
       and fx.reporting_quarter = m.reporting_quarter
)
select
    {{ quarter_key('reporting_quarter') }}  as quarter_key,
    {{ surrogate_key(['entity_code']) }}  as entity_key,
    {{ surrogate_key(['product_code']) }}  as product_key,
    {{ surrogate_key(['group_of_contracts_id']) }}  as group_of_contracts_key,
    *,
    actual_premiums - expected_premiums                                 as premium_variance,
    actual_claims - expected_claims                                     as claims_variance,
    actual_investment_component - expected_investment_component         as investment_component_variance,
    actual_expenses - expected_expenses                                 as expense_variance,
    (actual_premiums - expected_premiums) * fx_average_rate             as premium_variance_gbp,
    (actual_claims - expected_claims) * fx_average_rate                 as claims_variance_gbp,
    (actual_investment_component - expected_investment_component) * fx_average_rate
                                                                        as investment_component_variance_gbp,
    (actual_expenses - expected_expenses) * fx_average_rate             as expense_variance_gbp,
    expected_claims * fx_average_rate                                   as expected_claims_gbp,
    actual_claims * fx_average_rate                                     as actual_claims_gbp,
    case when expected_claims <> 0 then actual_claims / expected_claims end
                                                                        as claims_ae_ratio
from joined
