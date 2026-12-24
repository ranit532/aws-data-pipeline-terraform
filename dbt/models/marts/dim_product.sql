-- Conformed dimension: products and their IFRS 17 measurement model.
select
    {{ surrogate_key(['product_code']) }}   as product_key,
    product_code,
    product_name,
    line_of_business,
    measurement_model,
    long_term
from {{ ref('stg_products') }}
