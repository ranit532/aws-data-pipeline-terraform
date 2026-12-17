select
    valuation_date,
    cast({{ quarter_label('valuation_date') }} as varchar) as reporting_quarter,
    entity_code,
    currency,
    linear_mcr,
    absolute_floor,
    total_assets,
    technical_provisions
from {{ source('silver', 'sii_mcr_inputs') }}
