-- Claims actual versus expected by entity and product over the last four quarters.
WITH q AS (
    SELECT DISTINCT reporting_quarter FROM fct_actual_vs_expected
    ORDER BY reporting_quarter DESC LIMIT 4
)
SELECT
    entity_code,
    product_code,
    ROUND(SUM(expected_claims_gbp) / 1e6, 2)                               AS expected_claims_gbp_m,
    ROUND(SUM(actual_claims_gbp) / 1e6, 2)                                 AS actual_claims_gbp_m,
    ROUND(SUM(actual_claims_gbp) / NULLIF(SUM(expected_claims_gbp), 0), 3) AS ae_ratio
FROM fct_actual_vs_expected
WHERE reporting_quarter IN (SELECT reporting_quarter FROM q)
GROUP BY entity_code, product_code
HAVING SUM(expected_claims_gbp) > 0
ORDER BY ae_ratio DESC;
