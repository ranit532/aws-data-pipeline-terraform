-- CSM roll-forward per entity for the latest quarter, GBP (closing FX rate).
WITH latest AS (SELECT MAX(reporting_quarter) AS q FROM fct_ifrs17_csm_rollforward)
SELECT
    entity_code,
    ROUND(SUM(csm_opening_gbp) / 1e6, 2)               AS opening_gbp_m,
    ROUND(SUM(csm_new_business_gbp) / 1e6, 2)          AS new_business_gbp_m,
    ROUND(SUM(csm_interest_accretion_gbp) / 1e6, 2)    AS interest_accretion_gbp_m,
    ROUND(SUM(csm_changes_in_estimates_gbp) / 1e6, 2)  AS changes_in_estimates_gbp_m,
    ROUND(-SUM(csm_release_gbp) / 1e6, 2)              AS release_gbp_m,
    ROUND(SUM(csm_closing_gbp) / 1e6, 2)               AS closing_gbp_m
FROM fct_ifrs17_csm_rollforward, latest
WHERE reporting_quarter = latest.q
GROUP BY entity_code
ORDER BY closing_gbp_m DESC;
