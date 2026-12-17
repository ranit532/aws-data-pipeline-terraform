-- How much own funds the tiering limits disallow, and the ratio with and without them.
SELECT
    reporting_quarter,
    entity_code,
    ROUND(total_own_funds_gbp / 1e6, 2)                   AS total_own_funds_gbp_m,
    ROUND(eligible_own_funds_gbp / 1e6, 2)                AS eligible_own_funds_gbp_m,
    ROUND(tiering_restriction * fx_closing_rate / 1e6, 2) AS restricted_gbp_m,
    ROUND(100 * solvency_ratio_before_tiering, 1)         AS ratio_before_tiering_pct,
    ROUND(100 * solvency_ratio, 1)                        AS solvency_ratio_pct
FROM fct_solvency_position
WHERE tiering_restriction > 0
ORDER BY reporting_quarter DESC, restricted_gbp_m DESC;
