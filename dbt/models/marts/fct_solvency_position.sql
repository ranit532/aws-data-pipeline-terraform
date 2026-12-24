-- Solvency II position per entity and quarter.
--
-- Eligible own funds apply the tiering limits (Delegated Regulation art. 82):
--   restricted Tier 1  <= 25% of unrestricted Tier 1 (i.e. 20% of total Tier 1)
--   Tier 3             <= 15% of SCR
--   Tier 2 + Tier 3    <= 50% of SCR
-- Solvency ratio = eligible own funds / SCR. Dividing TOTAL own funds by SCR
-- overstates the ratio for entities with restricted capital.
-- MCR = max(min(linear MCR, 45% SCR), 25% SCR, absolute floor).
-- Balance-sheet amounts, so GBP uses the quarter's CLOSING rate.
with tiers as (
    select
        entity_code,
        reporting_quarter,
        max(valuation_date)                                                    as valuation_date,
        max(currency)                                                          as local_currency,
        sum(case when tier = 'T1_UNRESTRICTED' then amount else 0 end)         as tier1_unrestricted,
        sum(case when tier = 'T1_RESTRICTED' then amount else 0 end)           as tier1_restricted,
        sum(case when tier = 'T2' then amount else 0 end)                      as tier2,
        sum(case when tier = 'T3' then amount else 0 end)                      as tier3,
        sum(amount)                                                            as total_own_funds
    from {{ ref('stg_sii_own_funds') }}
    group by 1, 2
),
scr as (
    select entity_code, reporting_quarter, sum(amount) as scr
    from {{ ref('stg_sii_scr') }}
    group by 1, 2
),
eligible as (
    select
        t.*,
        s.scr,
        m.linear_mcr,
        m.absolute_floor,
        m.technical_provisions,
        m.total_assets,
        least(t.tier1_restricted, 0.25 * t.tier1_unrestricted)                as tier1_restricted_eligible,
        least(t.tier3, 0.15 * s.scr)                                           as tier3_eligible_pre_cap,
        least(t.tier2 + least(t.tier3, 0.15 * s.scr), 0.5 * s.scr)             as tier2_and_3_eligible
    from tiers t
    join scr s on s.entity_code = t.entity_code and s.reporting_quarter = t.reporting_quarter
    left join {{ ref('stg_sii_mcr_inputs') }} m
        on m.entity_code = t.entity_code and m.reporting_quarter = t.reporting_quarter
),
final as (
    select
        e.*,
        e.tier1_unrestricted + e.tier1_restricted_eligible + e.tier2_and_3_eligible  as eligible_own_funds,
        greatest(least(e.linear_mcr, 0.45 * e.scr), 0.25 * e.scr, e.absolute_floor)  as mcr
    from eligible e
)
select
    {{ quarter_key('f.reporting_quarter') }}  as quarter_key,
    {{ surrogate_key(['f.entity_code']) }}  as entity_key,
    f.reporting_quarter,
    f.valuation_date,
    f.entity_code,
    f.local_currency,
    fx.closing_rate                                         as fx_closing_rate,
    f.tier1_unrestricted,
    f.tier1_restricted,
    f.tier1_restricted_eligible,
    f.tier2,
    f.tier3,
    f.tier2_and_3_eligible,
    f.total_own_funds,
    f.eligible_own_funds,
    f.total_own_funds - f.eligible_own_funds                as tiering_restriction,
    f.scr,
    f.linear_mcr,
    f.absolute_floor,
    f.mcr,
    f.eligible_own_funds / f.scr                            as solvency_ratio,
    f.total_own_funds / f.scr                               as solvency_ratio_before_tiering,
    f.eligible_own_funds / f.mcr                            as mcr_coverage_ratio,
    f.eligible_own_funds - f.scr                            as surplus_over_scr,
    f.technical_provisions,
    f.total_assets,
    f.total_own_funds * fx.closing_rate                     as total_own_funds_gbp,
    f.eligible_own_funds * fx.closing_rate                  as eligible_own_funds_gbp,
    f.scr * fx.closing_rate                                 as scr_gbp,
    f.mcr * fx.closing_rate                                 as mcr_gbp,
    (f.eligible_own_funds - f.scr) * fx.closing_rate        as surplus_over_scr_gbp
from final f
left join {{ ref('int_fx_quarterly') }} fx
    on fx.currency = f.local_currency and fx.reporting_quarter = f.reporting_quarter
