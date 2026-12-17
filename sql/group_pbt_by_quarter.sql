-- Group profit before tax by quarter, GBP (average FX rate), with the P&L walk.
SELECT
    reporting_quarter,
    ROUND(SUM(insurance_service_result_gbp) / 1e6, 2)   AS insurance_service_result_gbp_m,
    ROUND(SUM(net_reinsurance_result_gbp) / 1e6, 2)     AS net_reinsurance_gbp_m,
    ROUND(SUM(net_investment_result_gbp) / 1e6, 2)      AS net_investment_result_gbp_m,
    ROUND(SUM(other_income_gbp) / 1e6, 2)               AS other_income_gbp_m,
    ROUND(-SUM(non_attributable_expenses_gbp) / 1e6, 2) AS overheads_gbp_m,
    ROUND(SUM(profit_before_tax_gbp) / 1e6, 2)          AS profit_before_tax_gbp_m
FROM fct_profit_before_tax
GROUP BY reporting_quarter
ORDER BY reporting_quarter;
