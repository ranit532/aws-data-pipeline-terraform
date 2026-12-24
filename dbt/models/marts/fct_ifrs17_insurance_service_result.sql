-- IFRS 17 insurance service result per group of contracts and quarter.
--
-- Insurance revenue
--   GMM / VFA : expected claims + expected expenses - loss component release
--               + RA release + CSM release
--   PAA       : premium allocation (earned premium) from the valuation engine
-- Insurance service expenses
--   actual claims (excluding SURRENDER investment components and EXPENSE fees)
--   + change in liability for incurred claims (PAA)
--   + actual attributable expenses (allocated from the ledger)
--   + losses on onerous contracts (new business + changes) - loss component release
-- P&L amounts, so GBP uses the quarter's AVERAGE rate.
with base as (
    select
        m.reporting_quarter,
        m.valuation_date,
        m.entity_code,
        m.product_code,
        m.portfolio_id,
        m.group_of_contracts_id,
        m.cohort_year,
        m.profitability_group,
        m.measurement_model,
        m.currency                                                   as local_currency,
        fx.average_rate                                              as fx_average_rate,
        case when m.measurement_model = 'PAA' then m.paa_insurance_revenue
             else m.expected_claims + m.expected_expenses - m.lc_release + m.ra_release + m.csm_release
        end                                                          as insurance_revenue,
        coalesce(a.actual_claims, 0)                                 as actual_claims,
        case when m.measurement_model = 'PAA' then m.bel_closing - m.bel_opening else 0 end
                                                                     as change_in_lic,
        coalesce(e.actual_attributable_expenses, 0)                  as attributable_expenses,
        m.lc_new_business + m.lc_changes_in_estimates - m.lc_release as onerous_contract_losses,
        m.csm_release,
        m.ra_release,
        m.insurance_finance_expense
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
    actual_claims + change_in_lic + attributable_expenses + onerous_contract_losses
                                                                     as insurance_service_expenses,
    insurance_revenue
      - (actual_claims + change_in_lic + attributable_expenses + onerous_contract_losses)
                                                                     as insurance_service_result,
    insurance_revenue * fx_average_rate                              as insurance_revenue_gbp,
    (actual_claims + change_in_lic + attributable_expenses + onerous_contract_losses) * fx_average_rate
                                                                     as insurance_service_expenses_gbp,
    (insurance_revenue
      - (actual_claims + change_in_lic + attributable_expenses + onerous_contract_losses)) * fx_average_rate
                                                                     as insurance_service_result_gbp,
    csm_release * fx_average_rate                                    as csm_release_gbp,
    insurance_finance_expense * fx_average_rate                      as insurance_finance_expense_gbp
from base
