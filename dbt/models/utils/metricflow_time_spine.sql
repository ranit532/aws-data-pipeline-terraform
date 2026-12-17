-- Daily time spine required by the dbt semantic layer (MetricFlow).
{{ config(materialized='table') }}
select date_add('day', n, date '2020-01-01') as date_day
from unnest(sequence(0, 365 * 10)) as t(n)
