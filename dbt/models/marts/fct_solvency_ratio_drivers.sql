-- Why did the solvency ratio move this quarter? Decomposes the change in
-- (eligible own funds / SCR) into additive impacts, in ratio points:
--   each own-funds movement driver   : driver amount / closing SCR
--   TIERING_LIMITS                   : change in (eligible - total own funds) / closing SCR
--   SCR_CHANGE                       : opening eligible OF x (1/closing SCR - 1/opening SCR)
-- The impacts sum exactly to closing ratio - opening ratio.
with pos as (
    select
        entity_code,
        reporting_quarter,
        valuation_date,
        solvency_ratio,
        scr,
        eligible_own_funds,
        tiering_restriction,
        lag(solvency_ratio)      over w as opening_solvency_ratio,
        lag(scr)                 over w as opening_scr,
        lag(eligible_own_funds)  over w as opening_eligible_own_funds,
        lag(tiering_restriction) over w as opening_tiering_restriction
    from {{ ref('fct_solvency_position') }}
    window w as (partition by entity_code order by valuation_date)
),
impacts as (
    select
        p.entity_code, p.reporting_quarter, p.valuation_date,
        m.driver,
        'OWN_FUNDS'                            as driver_group,
        m.amount / p.scr                       as ratio_impact
    from pos p
    join {{ ref('stg_sii_own_funds_movements') }} m
        on m.entity_code = p.entity_code and m.reporting_quarter = p.reporting_quarter
    where p.opening_scr is not null

    union all

    select
        entity_code, reporting_quarter, valuation_date,
        'TIERING_LIMITS', 'OWN_FUNDS',
        -(tiering_restriction - opening_tiering_restriction) / scr
    from pos
    where opening_scr is not null

    union all

    select
        entity_code, reporting_quarter, valuation_date,
        'SCR_CHANGE', 'SCR',
        opening_eligible_own_funds * (1.0 / scr - 1.0 / opening_scr)
    from pos
    where opening_scr is not null
)
select
    {{ quarter_key('i.reporting_quarter') }}  as quarter_key,
    {{ surrogate_key(['i.entity_code']) }}  as entity_key,
    {{ surrogate_key(['i.driver']) }}  as driver_key,
    i.*,
    p.opening_solvency_ratio,
    p.solvency_ratio                    as closing_solvency_ratio
from impacts i
join pos p on p.entity_code = i.entity_code and p.reporting_quarter = i.reporting_quarter
