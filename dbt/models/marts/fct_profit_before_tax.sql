-- Profit before tax per entity and quarter (IFRS 17 basis).
--
--   insurance service result
-- + net reinsurance result     (recoveries - premiums ceded)
-- + investment income
-- - insurance finance expense
-- + other income
-- - non-attributable expenses  (OVERHEAD from the expense ledger)
-- = profit before tax
--
-- P&L amounts, so GBP uses the quarter's AVERAGE rate.
with isr as (
    select
        entity_code,
        reporting_quarter,
        sum(insurance_revenue)              as insurance_revenue,
        sum(insurance_service_expenses)     as insurance_service_expenses,
        sum(insurance_service_result)       as insurance_service_result,
        sum(insurance_finance_expense)      as insurance_finance_expense,
        sum(csm_release)                    as csm_release
    from {{ ref('fct_ifrs17_insurance_service_result') }}
    group by 1, 2
),
overhead as (
    select entity_code, reporting_quarter, sum(amount) as non_attributable_expenses
    from {{ ref('stg_expenses') }}
    where not is_attributable
    group by 1, 2
),
pnl as (
    select
        f.reporting_quarter,
        f.valuation_date,
        f.entity_code,
        f.currency                                                  as local_currency,
        fx.average_rate                                             as fx_average_rate,
        coalesce(i.insurance_revenue, 0)                            as insurance_revenue,
        coalesce(i.insurance_service_expenses, 0)                   as insurance_service_expenses,
        coalesce(i.insurance_service_result, 0)                     as insurance_service_result,
        coalesce(i.csm_release, 0)                                  as csm_release,
        f.reinsurance_recoveries - f.reinsurance_premiums_ceded     as net_reinsurance_result,
        f.investment_income,
        coalesce(i.insurance_finance_expense, 0)                    as insurance_finance_expense,
        f.other_income,
        coalesce(o.non_attributable_expenses, 0)                    as non_attributable_expenses
    from {{ ref('stg_entity_financials') }} f
    left join isr i
        on i.entity_code = f.entity_code and i.reporting_quarter = f.reporting_quarter
    left join overhead o
        on o.entity_code = f.entity_code and o.reporting_quarter = f.reporting_quarter
    left join {{ ref('int_fx_quarterly') }} fx
        on fx.currency = f.currency and fx.reporting_quarter = f.reporting_quarter
)
select
    {{ quarter_key('reporting_quarter') }}  as quarter_key,
    {{ surrogate_key(['entity_code']) }}  as entity_key,
    *,
    investment_income - insurance_finance_expense                   as net_investment_result,
    insurance_service_result + net_reinsurance_result + investment_income
      - insurance_finance_expense + other_income - non_attributable_expenses
                                                                    as profit_before_tax,
    insurance_revenue * fx_average_rate                             as insurance_revenue_gbp,
    insurance_service_result * fx_average_rate                      as insurance_service_result_gbp,
    net_reinsurance_result * fx_average_rate                        as net_reinsurance_result_gbp,
    (investment_income - insurance_finance_expense) * fx_average_rate as net_investment_result_gbp,
    other_income * fx_average_rate                                  as other_income_gbp,
    non_attributable_expenses * fx_average_rate                     as non_attributable_expenses_gbp,
    (insurance_service_result + net_reinsurance_result + investment_income
      - insurance_finance_expense + other_income - non_attributable_expenses) * fx_average_rate
                                                                    as profit_before_tax_gbp
from pnl
