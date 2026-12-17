select entity_code, entity_name, country, currency, business_type, supervisor, absolute_mcr_floor
from {{ source('silver', 'ref_entities') }}
