{# Reporting quarter label, e.g. 2026Q3, from a date expression. #}
{% macro quarter_label(date_expr) -%}
    concat(cast(year({{ date_expr }}) as varchar), 'Q', cast(quarter({{ date_expr }}) as varchar))
{%- endmacro %}

{# Last day of the quarter that contains a date expression. #}
{% macro quarter_end(date_expr) -%}
    date_add('day', -1, date_add('month', 3, date_trunc('quarter', {{ date_expr }})))
{%- endmacro %}
