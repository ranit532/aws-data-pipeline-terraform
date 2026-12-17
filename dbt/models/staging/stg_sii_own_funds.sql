select
    valuation_date,
    cast({{ quarter_label('valuation_date') }} as varchar) as reporting_quarter,
    entity_code,
    currency,
    item_code,
    item_name,
    tier,
    amount
from {{ source('silver', 'sii_own_funds') }}
