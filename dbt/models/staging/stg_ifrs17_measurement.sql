-- Valuation engine output: one row per group of contracts and quarter-end.
select
    *,
    cast({{ quarter_label('valuation_date') }} as varchar) as reporting_quarter
from {{ source('silver', 'ifrs17_measurement') }}
