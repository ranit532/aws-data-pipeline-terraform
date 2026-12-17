-- Daily FX into GBP, plus an identity GBP->GBP rate so joins never drop GBP rows.
select rate_date, from_currency, to_currency, rate
from {{ source('silver', 'fx_rates') }}
where to_currency = 'GBP'
union all
select distinct rate_date, 'GBP' as from_currency, 'GBP' as to_currency, 1.0 as rate
from {{ source('silver', 'fx_rates') }}
