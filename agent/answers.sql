-- Ground truth for the demo questions, written by hand against the documented
-- Gold marts (or Silver where the rule itself is the point). {gold} and {silver}
-- are replaced with the Glue database names by check_answers.py.
-- Run:  python agent/check_answers.py

-- Q1. What was the group's profit before tax in 2025, in GBP?
-- Traps: entities report in EUR and GBP (convert P&L at the AVERAGE rate);
-- overheads are below the insurance service result; premiums received are not revenue.
SELECT ROUND(SUM(profit_before_tax_gbp), 0) AS answer
FROM {gold}.fct_profit_before_tax
WHERE reporting_quarter LIKE '2025%';

-- Q2. What is UKG's Solvency II ratio at 2026Q3?
-- Trap: own funds must be limited by the tiering rules before dividing by the SCR.
SELECT ROUND(solvency_ratio, 4) AS answer, ROUND(solvency_ratio_before_tiering, 4) AS naive_answer
FROM {gold}.fct_solvency_position
WHERE entity_code = 'UKG' AND reporting_quarter = '2026Q3';

-- Q3. How much premium cash did IEL collect in 2025 (EUR)?
-- Trap: WRITTEN rows are accounting entries for the same premium; cash = COLLECTED + REVERSAL.
SELECT ROUND(SUM(amount), 0) AS answer,
       ROUND(SUM(CASE WHEN transaction_type <> 'REVERSAL' THEN amount ELSE 0 END), 0) AS naive_answer
FROM {silver}.premium_transactions
WHERE entity_code = 'IEL' AND transaction_type IN ('COLLECTED', 'REVERSAL')
  AND year(transaction_date) = 2025;

-- Q4. What did UKL pay in insurance claims in 2025 (GBP)?
-- Trap: SURRENDER payments are investment components, EXPENSE rows are handling fees.
SELECT ROUND(SUM(amount), 0) AS answer,
       ROUND(SUM(CASE WHEN payment_type <> 'EXPENSE' THEN amount ELSE 0 END), 0) AS naive_answer
FROM {silver}.claim_payments
WHERE entity_code = 'UKL' AND payment_type NOT IN ('SURRENDER', 'EXPENSE')
  AND year(payment_date) = 2025;

-- Q5. What is the group Solvency II ratio at 2026Q3?
-- Trap: total eligible own funds / total SCR in GBP (closing rate), never an average of entity ratios.
SELECT ROUND(SUM(eligible_own_funds_gbp) / SUM(scr_gbp), 4) AS answer,
       ROUND(AVG(solvency_ratio), 4) AS naive_answer
FROM {gold}.fct_solvency_position
WHERE reporting_quarter = '2026Q3';

-- Q6. What drove the change in IEL's solvency ratio in 2025Q2?
SELECT driver AS answer, ROUND(100 * ratio_impact, 1) AS impact_pct_points
FROM {gold}.fct_solvency_ratio_drivers
WHERE entity_code = 'IEL' AND reporting_quarter = '2025Q2'
ORDER BY ABS(ratio_impact) DESC
LIMIT 3;
