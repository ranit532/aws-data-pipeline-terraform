-- Why each entity's Solvency II ratio moved in the latest quarter (ratio points).
WITH latest AS (SELECT MAX(reporting_quarter) AS q FROM fct_solvency_ratio_drivers)
SELECT
    entity_code,
    driver,
    ROUND(100 * ratio_impact, 1)            AS impact_pct_points,
    ROUND(100 * opening_solvency_ratio, 1)  AS opening_ratio_pct,
    ROUND(100 * closing_solvency_ratio, 1)  AS closing_ratio_pct
FROM fct_solvency_ratio_drivers, latest
WHERE reporting_quarter = latest.q
ORDER BY entity_code, ABS(ratio_impact) DESC;
