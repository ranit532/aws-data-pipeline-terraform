select product_code, product_name, line_of_business, measurement_model, long_term
from {{ source('silver', 'ref_products') }}
