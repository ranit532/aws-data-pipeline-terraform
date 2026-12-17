-- Reporting quarters covered by the valuation runs.
select distinct
    reporting_quarter,
    valuation_date                                    as quarter_end_date,
    year(valuation_date)                              as reporting_year,
    quarter(valuation_date)                           as quarter_of_year
from {{ ref('stg_ifrs17_measurement') }}
