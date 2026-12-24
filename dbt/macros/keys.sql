{#
  Kimball keys for the Gold star schema.

  surrogate_key: a hash of the business key (MD5, hex). Facts compute the same
  hash from their own business columns, so no lookup join is needed and keys are
  stable across rebuilds. A NULL business key gives a NULL foreign key (not a
  hash of NULL), so an unknown member never matches the wrong dimension row.

  date_key / quarter_key: integer "smart keys" for the time dimensions, the usual
  Kimball convention (20261217, 20263), readable and naturally ordered.
#}
{% macro surrogate_key(columns) -%}
    case when {% for c in columns %}{{ c }} is null{% if not loop.last %} or {% endif %}{% endfor %} then null
         else to_hex(md5(to_utf8(concat_ws('|'{% for c in columns %}, cast({{ c }} as varchar){% endfor %}))))
    end
{%- endmacro %}

{% macro date_key(date_expr) -%}
    cast(date_format({{ date_expr }}, '%Y%m%d') as integer)
{%- endmacro %}

{# From a reporting quarter label such as 2026Q3 to 20263. #}
{% macro quarter_key(label_expr) -%}
    cast(replace({{ label_expr }}, 'Q', '') as integer)
{%- endmacro %}
