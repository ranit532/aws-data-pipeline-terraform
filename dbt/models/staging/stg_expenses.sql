-- Monthly expense ledger. Attributable expenses (acquisition, maintenance, claims
-- handling) belong in insurance service expenses; OVERHEAD is non-attributable and
-- goes below the insurance service result.
select
    expense_id,
    entity_code,
    product_code,
    date_parse(period_month || '-01', '%Y-%m-%d')   as period_start,
    cast({{ quarter_label("date_parse(period_month || '-01', '%Y-%m-%d')") }} as varchar) as reporting_quarter,
    expense_type,
    is_attributable,
    amount,
    cost_centre,
    currency
from {{ source('silver', 'expenses') }}
