select
    valuation_date,
    cast({{ quarter_label('valuation_date') }} as varchar) as reporting_quarter,
    entity_code,
    currency,
    module,
    sub_module,
    amount
from {{ source('silver', 'sii_scr') }}
