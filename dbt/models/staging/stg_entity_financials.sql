select
    valuation_date,
    cast({{ quarter_label('valuation_date') }} as varchar) as reporting_quarter,
    entity_code,
    currency,
    investment_income,
    other_income,
    reinsurance_premiums_ceded,
    reinsurance_recoveries,
    total_assets
from {{ source('silver', 'entity_financials') }}
