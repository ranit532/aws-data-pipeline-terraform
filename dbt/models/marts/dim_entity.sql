select
    entity_code,
    entity_name,
    country,
    currency          as local_currency,
    business_type,
    supervisor,
    absolute_mcr_floor
from {{ ref('stg_entities') }}
