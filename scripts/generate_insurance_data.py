#!/usr/bin/env python3
"""
generate_insurance_data.py - synthetic source data for the Actuarial Data Platform.

A made-up insurance group, "Meridian Insurance Group", with five Solvency II
undertakings. The script writes the files the source systems of a real insurer
would deliver to the data lake, in the same Bronze layout the pipeline reads:

  POLICY ADMIN / CLAIMS / FINANCE EXTRACTS (gzipped CSV, the bulk of the volume)
    actuarial/raw/policies/entity=XXX/policies_XXX.csv.gz
    actuarial/raw/premium_transactions/entity=XXX/year=YYYY/premium_transactions_XXX_YYYY.csv.gz
    actuarial/raw/claims/entity=XXX/claims_XXX.csv.gz
    actuarial/raw/claim_payments/entity=XXX/year=YYYY/claim_payments_XXX_YYYY.csv.gz
    actuarial/raw/expenses/entity=XXX/expenses_XXX.csv.gz

  ACTUARIAL VALUATION ENGINE OUTPUT (nested JSON, one file per entity and quarter)
    actuarial/valuation/ifrs17/valuation_date=YYYY-MM-DD/entity=XXX/ifrs17_results.json
    actuarial/valuation/solvency2/valuation_date=YYYY-MM-DD/entity=XXX/solvency2_results.json

  MARKET AND REFERENCE DATA (JSON)
    actuarial/market_data/month=YYYY-MM/market_data_YYYY-MM.json   daily FX, month-end yield curves
    actuarial/reference/entities.json, products.json, policy_id_ranges.json

Volume at the default --scale 1.0 is roughly 0.6 M policies, 14 M premium
transactions, 0.1 M claims and 1.2 M claim payments (about 300 MB gzipped).
Use --scale 0.05 for a quick local test. The seed is fixed, so everyone who
runs this gets exactly the same numbers.

THE TRAPS (planted on purpose; the rules that resolve them live only in dbt/)
  1. Amounts are in each entity's local currency (GBP or EUR). Group figures are
     in GBP: balance-sheet items use the closing rate, P&L items the average rate.
  2. premium_transactions holds WRITTEN, COLLECTED and REVERSAL rows for the same
     premium. Summing every row counts a premium twice. Premium cash = COLLECTED + REVERSAL.
  3. Surrender payments are investment components: they are neither insurance
     revenue nor insurance service expense under IFRS 17.
  4. The solvency ratio is ELIGIBLE own funds / SCR. Raw own funds include Tier 3
     deferred tax assets and restricted Tier 1 above the tiering limits, so
     total own funds / SCR overstates the ratio (most of all for UKG).
  5. The MCR is the linear MCR clamped to 25%-45% of the SCR, with an absolute floor.

THE STORY (what the dashboard and the data agent should be able to explain)
  2022 Q1  UKL excess mortality on term assurance (claims AvE ~1.3).
  2022 Q3  Gilt crisis: GBP rates spike; UKL solvency ratio dips.
  2023     UKG motor claims inflation (+25% severity). The 2023 motor cohort is onerous.
  2024 Q1  Storm on UK household (UKG HOM claims AvE ~1.6).
  2024 Q2  IEL issues EUR Tier 2 subordinated debt; solvency ratio +12 pts.
  2025 Q2  IEL unit-linked mass lapse (surrenders ~3x expected, lapse SCR up).
  2025 Q3  Hail on French household (FRG HOM claims AvE ~1.45).
  2026 Q2  DEH health claims come in below expectation (AvE ~0.86).
  2026 Q3  UKL longevity assumption update releases annuity reserves: CSM up,
           own funds up, solvency ratio up ~6 pts.

Requires numpy and pandas:  pip install -r requirements-data.txt
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 17
EPOCH = np.datetime64("2000-01", "M")
DAY = np.timedelta64(1, "D")

TXN_START = np.datetime64("2022-01-01")      # extracts start here
DATA_END = np.datetime64("2026-11-30")       # last day of data ("yesterday" for the extracts)
LIFE_FIRST_YEAR, NONLIFE_FIRST_YEAR = 2012, 2021
QUARTER_ENDS = pd.date_range("2022-03-31", "2026-09-30", freq="QE").values.astype("datetime64[D]")

# --------------------------------------------------------------------------------------
# Static reference data
# --------------------------------------------------------------------------------------
ENTITIES = [
    # code, legal name, country, currency, business type, supervisor, absolute MCR floor (local ccy)
    ("UKL", "Meridian Life UK Ltd", "GB", "GBP", "LIFE", "PRA", 3_500_000),
    ("UKG", "Meridian General Insurance UK Ltd", "GB", "GBP", "NON_LIFE", "PRA", 2_400_000),
    ("IEL", "Meridian Life Ireland DAC", "IE", "EUR", "LIFE", "CBI", 4_000_000),
    ("DEH", "Meridian Krankenversicherung AG", "DE", "EUR", "HEALTH", "BaFin", 4_000_000),
    ("FRG", "Meridian Assurances IARD SA", "FR", "EUR", "NON_LIFE", "ACPR", 2_700_000),
]
ENTITY = {e[0]: e for e in ENTITIES}


@dataclass(frozen=True)
class Product:
    name: str
    line: str             # LIFE, NON_LIFE, HEALTH
    model: str            # IFRS 17 measurement model: GMM, VFA, PAA
    long_term: bool       # True: one policy for many years; False: annual contracts
    monthly_share: float  # share of policies paying monthly (rest annual; ANN pays single)
    sa_median: float      # sum assured / limit / annual benefit
    sa_sigma: float
    age: tuple[int, int]
    lapse: float          # annual lapse rate (long-term products)
    claim_freq: float     # annual claim frequency (non-life / health) or incidence
    severity: float       # median claim severity (non-life); the mean is median * exp(sigma^2 / 2)
    severity_sigma: float
    settle_days: int      # mean settlement period of a claim
    perils: tuple[str, ...]
    margin: float         # CSM at initial recognition as % of PV premiums (GMM/VFA)
    ra_pct: float         # risk adjustment as % of the fulfilment cash flows
    acq_cost: float       # acquisition cost per new policy
    maint_cost: float     # annual maintenance cost per policy


PRODUCTS = {
    "TERM": Product("Level term assurance", "LIFE", "GMM", True, 0.92, 250_000, 0.6, (20, 60), 0.06,
                    0.0, 0, 0.0, 30, ("DEATH",), 0.25, 0.08, 450, 38),
    "WOL": Product("With-profits whole of life", "LIFE", "VFA", True, 0.90, 40_000, 0.5, (30, 70), 0.03,
                   0.0, 0, 0.0, 30, ("DEATH", "SURRENDER"), 0.12, 0.04, 380, 45),
    "ANN": Product("Immediate annuity", "LIFE", "GMM", True, 0.0, 7_200, 0.45, (60, 80), 0.0,
                   0.0, 0, 0.0, 30, ("ANNUITY",), 0.06, 0.05, 900, 60),
    "IP": Product("Income protection", "LIFE", "GMM", True, 0.95, 18_000, 0.4, (22, 55), 0.05,
                  0.006, 0, 0.0, 30, ("DISABILITY",), 0.18, 0.07, 400, 40),
    "UL": Product("Unit-linked savings", "LIFE", "VFA", True, 1.0, 1_800, 0.5, (25, 60), 0.08,
                  0.0, 0, 0.0, 20, ("DEATH", "SURRENDER"), 0.08, 0.02, 250, 30),
    "HIP": Product("Health income protection", "HEALTH", "GMM", True, 0.95, 24_000, 0.4, (22, 55), 0.04,
                   0.006, 0, 0.0, 30, ("DISABILITY",), 0.18, 0.07, 420, 42),
    "MOT": Product("Private motor", "NON_LIFE", "PAA", False, 0.55, 15_000, 0.5, (18, 80), 0.0,
                   0.12, 2_130, 1.1, 75, ("COLLISION", "THEFT", "WINDSCREEN", "THIRD_PARTY_INJURY"),
                   0.0, 0.06, 95, 28),
    "HOM": Product("Household buildings and contents", "NON_LIFE", "PAA", False, 0.55, 300_000, 0.4,
                   (25, 85), 0.0, 0.07, 1_770, 1.0, 60, ("ESCAPE_OF_WATER", "STORM", "FIRE", "THEFT", "SUBSIDENCE"),
                   0.0, 0.06, 70, 22),
    "COM": Product("Commercial property", "NON_LIFE", "PAA", False, 0.10, 2_500_000, 0.7, (30, 70), 0.0,
                   0.05, 21_600, 1.3, 140, ("FIRE", "FLOOD", "BUSINESS_INTERRUPTION", "THEFT"),
                   0.0, 0.07, 400, 120),
    "LIA": Product("General liability", "NON_LIFE", "PAA", False, 0.10, 2_000_000, 0.5, (30, 70), 0.0,
                   0.03, 14_800, 1.4, 420, ("PUBLIC_LIABILITY", "EMPLOYERS_LIABILITY"), 0.0, 0.09, 300, 90),
    "HLT": Product("Private medical insurance", "HEALTH", "PAA", False, 1.0, 100_000, 0.2, (18, 75), 0.0,
                   0.8, 850, 0.9, 20, ("INPATIENT", "OUTPATIENT", "DIAGNOSTICS"), 0.0, 0.05, 120, 35),
}

# Policies written: long-term products = total issued 2012-2026; annual products = per year.
VOLUMES = {
    "UKL": {"TERM": 45_000, "WOL": 12_000, "ANN": 14_000, "IP": 9_000},
    "UKG": {"MOT": 16_000, "HOM": 11_000, "COM": 2_400},
    "IEL": {"UL": 22_000, "TERM": 16_000, "ANN": 6_000},
    "DEH": {"HIP": 9_000, "HLT": 9_000},
    "FRG": {"MOT": 9_000, "HOM": 7_000, "LIA": 1_800},
}
CHANNELS = (["BROKER", "DIRECT", "BANCASSURANCE", "AGGREGATOR"], [0.40, 0.30, 0.15, 0.15])

# Story effects (see the module docstring)
MOTOR_SEVERITY_INDEX = {2021: 1.0, 2022: 1.06, 2023: 1.25, 2024: 1.15, 2025: 1.12, 2026: 1.12}
MOTOR_PREMIUM_INDEX = {2021: 1.0, 2022: 1.02, 2023: 1.12, 2024: 1.30, 2025: 1.33, 2026: 1.35}


def onerous_probability(entity: str, product: str, cohort: int) -> float:
    if entity == "UKG" and product == "MOT":
        return {2023: 0.55, 2024: 0.25}.get(cohort, 0.08)
    if entity == "IEL" and product == "UL" and cohort == 2025:
        return 0.20
    if entity == "FRG" and product == "HOM" and cohort == 2025:
        return 0.30
    return 0.06


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def months(d):
    """datetime64[D] -> integer month index since 2000-01."""
    return (d.astype("datetime64[M]") - EPOCH).astype(np.int64)


def month_start(mi):
    return (EPOCH + mi).astype("datetime64[D]")


def quarter_index(d):
    """datetime64[D] -> index into QUARTER_ENDS (may be out of range)."""
    m = months(d)
    return (m - months(np.datetime64("2022-01-01"))) // 3


def days(x):
    """Float or int number of days -> timedelta64[D] (numpy will not cast floats directly)."""
    return np.asarray(x, dtype=np.float64).astype(np.int64).astype("timedelta64[D]")


def stable_id(*parts: str) -> int:
    """Process-independent seed component (Python's hash() is randomised per process)."""
    return zlib.crc32("|".join(parts).encode())


def lognormal(rng, median, sigma, n):
    return np.exp(rng.normal(math.log(median), sigma, n))


def q_mortality(age):
    """Annual death probability, a simple Gompertz curve."""
    return np.minimum(0.0004 * np.exp(0.088 * (np.asarray(age) - 30)), 0.5)


def write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, compression={"method": "gzip", "compresslevel": 6},
              float_format="%.2f", date_format="%Y-%m-%d")


def write_json(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=float)


# --------------------------------------------------------------------------------------
# 1. Market data: GBP / EUR yield curves (month-end) and daily FX
# --------------------------------------------------------------------------------------
TEN_YEAR_PATH = {  # month -> 10y spot rate (%), linear in between
    "GBP": {"2021-12": 1.00, "2022-06": 2.40, "2022-09": 4.50, "2022-12": 3.60, "2023-09": 4.40,
            "2024-06": 4.10, "2025-01": 4.60, "2025-12": 4.30, "2026-11": 4.10},
    "EUR": {"2021-12": 0.05, "2022-06": 1.60, "2022-10": 2.60, "2023-09": 2.80, "2024-06": 2.40,
            "2025-03": 2.75, "2026-11": 2.60},
}
TENORS = list(range(1, 51))


def ten_year_rate(currency: str, mi: np.ndarray) -> np.ndarray:
    points = TEN_YEAR_PATH[currency]
    xs = np.array([months(np.datetime64(k + "-01")) for k in points])
    ys = np.array(list(points.values()))
    return np.interp(mi, xs, ys) / 100


def curve(currency: str, ten_year: float) -> list[float]:
    """Simple Nelson-Siegel shape anchored on the 10y rate."""
    t = np.array(TENORS, dtype=float)
    slope = -0.004 if currency == "GBP" else -0.006
    shape = slope * (1 - np.exp(-t / 3)) / (t / 3) - slope * (1 - np.exp(-10 / 3)) / (10 / 3)
    long_end = -0.0008 * np.clip(t - 20, 0, None) / 10
    return list(np.round(ten_year + shape + long_end, 6))


def build_market_data(rng, out: Path) -> dict:
    days = np.arange(np.datetime64("2021-12-01"), DATA_END + np.timedelta64(1, "D"))
    business = days[np.is_busday(days)]
    n = len(business)
    eur = 0.845 * np.exp(np.cumsum(rng.normal(0, 0.0032, n)))
    eur = 0.86 + (eur - eur.mean()) * 0.8          # keep EURGBP in a realistic 0.83-0.89 band
    usd = 0.74 * np.exp(np.cumsum(rng.normal(0, 0.0045, n)))
    usd = 0.78 + (usd - usd.mean()) * 0.6
    fx = pd.DataFrame({"rate_date": business, "EUR": eur, "USD": usd})

    month_ids = np.unique(months(business))
    summary = {"closing_eurgbp": {}, "rates": {}}
    for mi in month_ids:
        label = str(EPOCH + mi)
        in_month = fx[months(fx["rate_date"].values.astype("datetime64[D]")) == mi]
        fx_rows = []
        for _, r in in_month.iterrows():
            day = str(np.datetime64(r["rate_date"], "D"))
            fx_rows.append({"rate_date": day, "from_currency": "EUR", "to_currency": "GBP", "rate": round(r["EUR"], 6)})
            fx_rows.append({"rate_date": day, "from_currency": "USD", "to_currency": "GBP", "rate": round(r["USD"], 6)})
        month_end = str(np.datetime64(in_month["rate_date"].max(), "D"))
        curves = []
        for ccy in ("GBP", "EUR"):
            ten = float(ten_year_rate(ccy, np.array([mi]))[0] + rng.normal(0, 0.0007))
            summary["rates"][(ccy, int(mi))] = ten
            for tenor, rate in zip(TENORS, curve(ccy, ten)):
                curves.append({"curve_date": month_end, "currency": ccy, "tenor_years": tenor, "spot_rate": rate})
        summary["closing_eurgbp"][int(mi)] = float(in_month["EUR"].iloc[-1])
        write_json({"source": "meridian_market_data_service", "month": label,
                    "fx_rates": fx_rows, "yield_curves": curves},
                   out / f"actuarial/market_data/month={label}/market_data_{label}.json")
    return summary


# --------------------------------------------------------------------------------------
# 2. Policies
# --------------------------------------------------------------------------------------
def build_policies(rng, entity: str, product_code: str, n_base: int, scale: float) -> pd.DataFrame:
    p = PRODUCTS[product_code]
    currency = ENTITY[entity][3]
    fx_adj = 1.15 if currency == "EUR" else 1.0

    if p.long_term:
        years = np.arange(LIFE_FIRST_YEAR, 2027)
        weights = 1.04 ** (years - LIFE_FIRST_YEAR)
        n = int(n_base * scale)
        year = rng.choice(years, n, p=weights / weights.sum())
    else:
        years = np.arange(NONLIFE_FIRST_YEAR, 2027)
        per_year = [int(n_base * scale * (1.03 ** (y - NONLIFE_FIRST_YEAR)) * (11 / 12 if y == 2026 else 1))
                    for y in years]
        year = np.repeat(years, per_year)
        n = len(year)
    month = rng.integers(1, 13, n)
    month = np.where(year == 2026, np.minimum(month, 11), month)
    day = rng.integers(1, 29, n)
    inception = ((year - 1970).astype("datetime64[Y]").astype("datetime64[M]") + (month - 1)
                 ).astype("datetime64[D]") + (day - 1) * DAY

    age = rng.integers(p.age[0], p.age[1] + 1, n)
    gender = rng.choice(["F", "M"], n)
    smoker = rng.random(n) < (0.14 if p.line == "LIFE" else 0.0)
    channel = rng.choice(CHANNELS[0], n, p=CHANNELS[1])
    sa = np.round(lognormal(rng, p.sa_median * fx_adj, p.sa_sigma, n), 0)

    # Premiums
    if product_code == "TERM":
        premium = sa * q_mortality(age + 8) * np.where(smoker, 2.2, 1.0) * 1.7 + 60
    elif product_code == "WOL":
        premium = sa * 0.034 * (1 + (age - 30) / 80)
    elif product_code == "ANN":
        premium = sa / (0.052 + (age - 60) * 0.0015)          # single premium = purchase price
    elif product_code in ("IP", "HIP"):
        premium = sa * 0.024 * (1 + (age - 22) / 60)
    elif product_code == "UL":
        premium = sa.copy()                                   # annual contribution
        sa = np.round(premium * 10, 0)
    else:
        premium = lognormal(rng, {"MOT": 760, "HOM": 340, "COM": 4_200, "LIA": 1_900, "HLT": 1_450}[product_code]
                            * fx_adj, 0.35, n)
        if product_code == "MOT":
            premium = premium * np.vectorize(MOTOR_PREMIUM_INDEX.get)(year)
    premium = np.round(premium, 2)

    if product_code == "ANN":
        frequency = np.full(n, "SINGLE")
    else:
        frequency = np.where(rng.random(n) < p.monthly_share, "MONTHLY", "ANNUAL")

    # How each policy ends: expiry, lapse, death or still in force
    far = np.datetime64("2100-01-01")
    if p.long_term:
        if product_code == "TERM":
            term_years = rng.integers(10, 31, n)
            expiry = inception + days(term_years * 365.25)
        elif product_code in ("IP", "HIP"):
            expiry = inception + days((65 - age) * 365.25)
        else:
            expiry = np.full(n, far)
        lapse_years = rng.exponential(1 / p.lapse, n) if p.lapse > 0 else np.full(n, 999.0)
        lapse_at = inception + days(np.minimum(lapse_years, 500) * 365.25)
        if entity == "IEL" and product_code == "UL":                     # 2025 Q2 mass lapse
            shock = rng.random(n) < 0.15
            shock_day = np.datetime64("2025-04-01") + rng.integers(0, 91, n).astype("timedelta64[D]")
            hit = shock & (inception < np.datetime64("2025-04-01")) & (lapse_at > shock_day)
            lapse_at = np.where(hit, shock_day, lapse_at)
        q = q_mortality(age + 5) * np.where(smoker, 1.8, 1.0)
        if product_code == "ANN":
            q = np.minimum(0.006 * np.exp(0.1 * (age - 65)), 0.4)
            if entity == "UKL":
                q = q * 1.04                                          # lighter longevity than priced
        death_years = rng.exponential(1 / np.maximum(q, 1e-5), n)
        death_at = inception + days(np.minimum(death_years, 500) * 365.25)
        if entity == "UKL" and product_code in ("TERM", "WOL"):        # 2022 Q1 excess mortality
            extra = rng.random(n) < q * 0.30 / 4
            extra_day = np.datetime64("2022-01-01") + rng.integers(0, 90, n).astype("timedelta64[D]")
            death_at = np.where(extra & (inception < extra_day) & (death_at > extra_day), extra_day, death_at)
        events = np.stack([expiry, lapse_at, death_at]).astype("datetime64[D]")
        first = events.argmin(axis=0)
        end = events.min(axis=0)
        status = np.select([end > DATA_END, first == 0, first == 1, first == 2],
                           ["IN_FORCE", "MATURED", "LAPSED", "DEATH"], "IN_FORCE")
        if product_code in ("WOL", "UL"):
            status = np.where(status == "LAPSED", "SURRENDERED", status)
        if product_code == "ANN":
            status = np.where(status == "DEATH", "DECEASED", status)
    else:
        expiry = inception + np.timedelta64(365, "D")
        cancel = rng.random(n) < 0.04
        cancel_at = inception + rng.integers(30, 330, n).astype("timedelta64[D]")
        end = np.where(cancel, cancel_at, expiry).astype("datetime64[D]")
        status = np.where(end > DATA_END, "IN_FORCE", np.where(cancel, "CANCELLED", "EXPIRED"))
    end = end.astype("datetime64[D]")
    status_date = np.where(status == "IN_FORCE", inception, end).astype("datetime64[D]")

    cohort = inception.astype("datetime64[Y]").astype(int) + 1970
    onerous_p = np.vectorize(lambda c: onerous_probability(entity, product_code, int(c)))(cohort)
    roll = rng.random(n)
    profitability = np.where(roll < onerous_p, "ONR", np.where(roll < onerous_p + 0.35, "NSR", "OTH"))

    seq = np.arange(1, n + 1)
    df = pd.DataFrame({
        "policy_id": [f"{entity}-{product_code}-{s:07d}" for s in seq],
        "entity_code": entity,
        "product_code": product_code,
        "portfolio_id": f"{entity}-{product_code}",
        "group_of_contracts_id": [f"{entity}-{product_code}-{c}-{pg}" for c, pg in zip(cohort, profitability)],
        "cohort_year": cohort,
        "profitability_group": profitability,
        "measurement_model": p.model,
        "inception_date": inception,
        "expiry_date": np.where(expiry >= far, np.datetime64("NaT", "D"), expiry).astype("datetime64[D]"),
        "premium_frequency": frequency,
        "annual_premium": premium,
        "sum_assured": sa,
        "currency": currency,
        "policyholder_age": age,
        "gender": gender,
        "smoker": smoker,
        "distribution_channel": channel,
        "status": status,
        "status_date": status_date,
    })
    df["_end"] = end           # internal: last day of cover (not written)
    return df


# --------------------------------------------------------------------------------------
# 3. Premium transactions
# --------------------------------------------------------------------------------------
def build_premiums(rng, pol: pd.DataFrame) -> pd.DataFrame:
    """WRITTEN on the due date, COLLECTED a few days later (2.5% never collected), rare REVERSALs."""
    inc = pol["inception_date"].values.astype("datetime64[D]")
    end = pol["_end"].values.astype("datetime64[D]")
    freq = pol["premium_frequency"].values
    prem = pol["annual_premium"].values
    day = (inc - inc.astype("datetime64[M]").astype("datetime64[D]")).astype(int)

    first_m, last_m = months(inc), months(np.minimum(end - DAY, DATA_END))
    start_m = months(TXN_START)
    idx_parts, mi_parts, amt_parts = [], [], []

    m = freq == "MONTHLY"
    lo = np.maximum(first_m[m], start_m)
    cnt = np.clip(last_m[m] - lo + 1, 0, None)
    pi = np.repeat(np.flatnonzero(m), cnt)
    off = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    idx_parts.append(pi); mi_parts.append(np.repeat(lo, cnt) + off); amt_parts.append(prem[pi] / 12)

    a = freq == "ANNUAL"
    k0 = np.maximum(0, -((first_m[a] - start_m) // 12))                 # first anniversary >= 2022-01
    cnt = np.clip((last_m[a] - first_m[a]) // 12 - k0 + 1, 0, None)
    pi = np.repeat(np.flatnonzero(a), cnt)
    off = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    idx_parts.append(pi); mi_parts.append(first_m[pi] + 12 * (np.repeat(k0, cnt) + off)); amt_parts.append(prem[pi])

    s = (freq == "SINGLE") & (inc >= TXN_START) & (inc <= DATA_END)
    pi = np.flatnonzero(s)
    idx_parts.append(pi); mi_parts.append(first_m[pi]); amt_parts.append(prem[pi])

    pi, mi, amt = (np.concatenate(x) for x in (idx_parts, mi_parts, amt_parts))
    due = month_start(mi) + day[pi] * DAY
    due = np.minimum(due, DATA_END)
    amt = np.round(amt, 2)
    n = len(pi)

    collected = rng.random(n) < 0.975
    reversed_ = rng.random(n) < 0.004
    col_date = np.minimum(due + rng.integers(0, 6, n) * DAY, DATA_END)
    rev_date = np.minimum(due + 30 * DAY, DATA_END)
    pm = rng.choice(["DIRECT_DEBIT", "CARD", "BANK_TRANSFER"], n, p=[0.78, 0.15, 0.07])

    parts = [
        (pi, due, "WRITTEN", amt, pm),
        (pi[collected], col_date[collected], "COLLECTED", amt[collected], pm[collected]),
        (pi[reversed_], rev_date[reversed_], "REVERSAL", -amt[reversed_], pm[reversed_]),
    ]
    frames = [pd.DataFrame({"_pi": a, "transaction_date": b, "transaction_type": c, "amount": d,
                            "payment_method": e}) for a, b, c, d, e in parts]
    df = pd.concat(frames, ignore_index=True)
    df = df.sort_values(["transaction_date", "_pi"], kind="stable", ignore_index=True)
    return df


# --------------------------------------------------------------------------------------
# 4. Claims and claim payments
# --------------------------------------------------------------------------------------
def explode_payments(rng, claim_idx, start, total, k, spread_days):
    """Split each claim's total into k payments between start and start + spread."""
    cnt = k
    ci = np.repeat(claim_idx, cnt)
    w = rng.gamma(1.0, 1.0, cnt.sum())
    grp_sum = np.bincount(np.repeat(np.arange(len(cnt)), cnt), weights=w, minlength=len(cnt))
    w = w / np.repeat(grp_sum, cnt)
    amt = np.repeat(total, cnt) * w
    dates = np.repeat(start, cnt) + days(rng.random(cnt.sum()) * np.repeat(spread_days, cnt))
    return ci, dates, amt


def build_claims(rng, entity: str, product_code: str, pol: pd.DataFrame):
    p = PRODUCTS[product_code]
    inc = pol["inception_date"].values.astype("datetime64[D]")
    end = pol["_end"].values.astype("datetime64[D]")
    sa = pol["sum_assured"].values
    prem = pol["annual_premium"].values
    status = pol["status"].values
    n_pol = len(pol)

    claims = []     # dicts of arrays: _pi, loss_date, reported_date, claim_type, ultimate, k, spread, payment_type, nil
    if p.line == "NON_LIFE" or product_code == "HLT":
        lo = np.maximum(inc, TXN_START)
        hi = np.minimum(end, DATA_END)
        years = np.clip((hi - lo).astype(int), 0, None) / 365.25
        freq = np.full(n_pol, p.claim_freq)
        n_claims = rng.poisson(freq * years)
        pi = np.repeat(np.arange(n_pol), n_claims)
        loss = lo[pi] + days(rng.random(len(pi)) * (hi[pi] - lo[pi]).astype(int))
        # Story: storms and hail add claims in a short window
        extra = []
        if entity == "UKG" and product_code == "HOM":
            extra.append((np.datetime64("2024-01-02"), 9, 0.06, "STORM", 2.4))
        if entity == "FRG" and product_code == "HOM":
            extra.append((np.datetime64("2025-07-10"), 6, 0.05, "STORM", 2.1))
        extra_sev = np.ones(len(pi))
        extra_peril = np.full(len(pi), None, dtype=object)
        for day0, span, share, peril, sev in extra:
            active = np.flatnonzero((inc <= day0) & (end > day0))
            hit = active[rng.random(len(active)) < share]
            pi = np.concatenate([pi, hit])
            loss = np.concatenate([loss, day0 + rng.integers(0, span, len(hit)).astype("timedelta64[D]")])
            extra_sev = np.concatenate([extra_sev, np.full(len(hit), sev)])
            extra_peril = np.concatenate([extra_peril, np.full(len(hit), peril, dtype=object)])
        # Story: favourable health experience in 2026 Q2 (DEH)
        keep = np.ones(len(pi), bool)
        if entity == "DEH" and product_code == "HLT":
            q2 = (loss >= np.datetime64("2026-04-01")) & (loss < np.datetime64("2026-07-01"))
            keep &= ~(q2 & (rng.random(len(pi)) < 0.15))
        pi, loss, extra_sev, extra_peril = pi[keep], loss[keep], extra_sev[keep], extra_peril[keep]
        n = len(pi)
        sev = lognormal(rng, p.severity * (1.15 if ENTITY[entity][3] == "EUR" else 1.0), p.severity_sigma, n)
        sev *= extra_sev
        sev = np.minimum(sev, sa[pi])                     # a claim never exceeds the policy limit
        if product_code == "MOT" and entity == "UKG":
            loss_year = loss.astype("datetime64[Y]").astype(int) + 1970
            sev *= np.vectorize(MOTOR_SEVERITY_INDEX.get)(loss_year)
        peril = np.where(extra_peril == None, rng.choice(p.perils, n), extra_peril)  # noqa: E711
        delay = rng.exponential(12 if product_code != "LIA" else 120, n).astype(int)
        k = 1 + rng.poisson(0.2 if product_code == "HLT" else 1.4, n)
        spread = rng.exponential(p.settle_days, n) + 1
        claims.append(dict(_pi=pi, loss_date=loss, reported_date=np.minimum(loss + delay * DAY, DATA_END),
                           claim_type=peril, ultimate=sev, k=k, spread=spread,
                           payment_type=np.full(n, "INDEMNITY"), nil=rng.random(n) < 0.06))
    else:
        # Deaths (TERM, WOL, UL): one payment of the sum assured (UL: fund value)
        died = (status == "DEATH") & (end >= TXN_START) & (end <= DATA_END)
        pi = np.flatnonzero(died)
        if len(pi):
            amount = sa[pi] if product_code != "UL" else prem[pi] * ((end[pi] - inc[pi]).astype(int) / 365.25) * 1.08
            claims.append(dict(_pi=pi, loss_date=end[pi], reported_date=np.minimum(end[pi] + 21 * DAY, DATA_END),
                               claim_type=np.full(len(pi), "DEATH"), ultimate=amount, k=np.ones(len(pi), int),
                               spread=np.full(len(pi), 25.0), payment_type=np.full(len(pi), "DEATH"),
                               nil=np.zeros(len(pi), bool)))
        # Surrenders (WOL, UL): investment component
        surr = (status == "SURRENDERED") & (end >= TXN_START) & (end <= DATA_END)
        pi = np.flatnonzero(surr)
        if len(pi):
            paid_years = (end[pi] - inc[pi]).astype(int) / 365.25
            factor = 1.04 if product_code == "UL" else 0.55
            amount = prem[pi] * paid_years * factor * rng.uniform(0.9, 1.15, len(pi))
            claims.append(dict(_pi=pi, loss_date=end[pi], reported_date=end[pi],
                               claim_type=np.full(len(pi), "SURRENDER"), ultimate=amount,
                               k=np.ones(len(pi), int), spread=np.full(len(pi), 10.0),
                               payment_type=np.full(len(pi), "SURRENDER"), nil=np.zeros(len(pi), bool)))
        # Disability (IP, HIP): monthly benefit for a while
        if product_code in ("IP", "HIP"):
            lo = np.maximum(inc, TXN_START)
            hi = np.minimum(end, DATA_END)
            years = np.clip((hi - lo).astype(int), 0, None) / 365.25
            hit = rng.random(n_pol) < p.claim_freq * years
            pi = np.flatnonzero(hit)
            onset = lo[pi] + days(rng.random(len(pi)) * (hi[pi] - lo[pi]).astype(int))
            duration = 1 + rng.geometric(1 / 18, len(pi))
            claims.append(dict(_pi=pi, loss_date=onset, reported_date=np.minimum(onset + 30 * DAY, DATA_END),
                               claim_type=np.full(len(pi), "DISABILITY"), ultimate=sa[pi] / 12 * duration,
                               k=duration, spread=duration * 30.4, payment_type=np.full(len(pi), "DISABILITY"),
                               nil=np.zeros(len(pi), bool), monthly=np.ones(len(pi), bool)))
        # Annuities: one claim per annuitant, monthly payments while alive
        if product_code == "ANN":
            pi = np.flatnonzero(inc <= DATA_END)
            start = np.maximum(inc[pi], TXN_START)
            stop = np.minimum(end[pi], np.datetime64("2100-01-01"))
            n_months = np.clip(months(np.minimum(stop, DATA_END)) - months(start), 0, None)
            alive_any = n_months > 0
            pi, start, n_months = pi[alive_any], start[alive_any], n_months[alive_any]
            claims.append(dict(_pi=pi, loss_date=inc[pi], reported_date=inc[pi],
                               claim_type=np.full(len(pi), "ANNUITY"), ultimate=sa[pi] / 12 * n_months,
                               k=n_months, spread=n_months * 30.4, payment_type=np.full(len(pi), "ANNUITY"),
                               nil=np.zeros(len(pi), bool), monthly=np.ones(len(pi), bool), pay_start=start))

    if not claims:
        return None, None
    def column(part, key):
        if key in part:
            return part[key]
        if key == "monthly":
            return np.zeros(len(part["_pi"]), bool)
        return part["reported_date"]          # pay_start: only annuities set it

    c = {key: np.concatenate([column(part, key) for part in claims])
         for key in ["_pi", "loss_date", "reported_date", "claim_type", "ultimate", "k", "spread",
                     "payment_type", "nil", "monthly", "pay_start"]}
    n = len(c["_pi"])
    c["k"] = np.where(c["nil"], 0, c["k"]).astype(int)
    c["ultimate"] = np.where(c["nil"], 0.0, c["ultimate"])

    # Payments
    monthly = c["monthly"]
    ci_m = np.repeat(np.flatnonzero(monthly), c["k"][monthly])
    off = np.arange(len(ci_m)) - np.repeat(np.cumsum(c["k"][monthly]) - c["k"][monthly], c["k"][monthly])
    first_pay = np.where(c["claim_type"] == "ANNUITY", c["pay_start"], c["reported_date"] + 30 * DAY)
    d_m = month_start(months(first_pay[ci_m]) + off) + 27 * DAY
    a_m = c["ultimate"][ci_m] / np.maximum(c["k"][ci_m], 1)
    lump = ~monthly
    ci_l, d_l, a_l = explode_payments(rng, np.flatnonzero(lump), c["reported_date"][lump] + 3 * DAY,
                                      c["ultimate"][lump], c["k"][lump], c["spread"][lump])
    pay = pd.DataFrame({"_ci": np.concatenate([ci_m, ci_l]),
                        "payment_date": np.concatenate([d_m, d_l]).astype("datetime64[D]"),
                        "amount": np.concatenate([a_m, a_l])})
    pay["payment_type"] = c["payment_type"][pay["_ci"].values]

    # Recoveries (motor salvage / subrogation) and external claims-handling fees
    if product_code == "MOT":
        rec = np.flatnonzero((rng.random(n) < 0.08) & (c["ultimate"] > 0))
        pay = pd.concat([pay, pd.DataFrame({
            "_ci": rec, "payment_date": c["reported_date"][rec] + days(c["spread"][rec] + 40),
            "amount": -c["ultimate"][rec] * rng.uniform(0.2, 0.4, len(rec)), "payment_type": "RECOVERY"})])
    if p.line == "NON_LIFE":
        fee = np.flatnonzero(rng.random(n) < 0.10)
        pay = pd.concat([pay, pd.DataFrame({
            "_ci": fee, "payment_date": c["reported_date"][fee] + 20 * DAY,
            "amount": c["ultimate"][fee] * 0.04 + 150, "payment_type": "EXPENSE"})])

    pay["amount"] = pay["amount"].round(2)
    paid_mask = pay["payment_date"].values <= DATA_END
    paid = pay[paid_mask & (pay["payment_type"] != "EXPENSE").values]
    paid_to_date = np.bincount(paid["_ci"].values, weights=paid["amount"].values, minlength=n)
    last_pay = pay[paid_mask].groupby("_ci")["payment_date"].max()
    future = pay[~paid_mask & (pay["payment_type"] != "EXPENSE").values]
    outstanding = np.bincount(future["_ci"].values, weights=future["amount"].values, minlength=n)

    is_open = outstanding > 0.5
    # Annuities in payment stay open while the annuitant is alive
    is_open |= (c["claim_type"] == "ANNUITY") & (end[c["_pi"]] > DATA_END)
    reserve = np.where(is_open, outstanding * rng.uniform(0.85, 1.25, n), 0.0)
    if p.line != "NON_LIFE" and product_code != "HLT":
        reserve = np.where(c["claim_type"] == "ANNUITY", 0.0, reserve)   # annuity reserves sit in the BEL
    status_c = np.where(c["nil"], "CLOSED_NIL", np.where(is_open, "OPEN", "CLOSED"))
    status_c = np.where((status_c == "CLOSED") & (rng.random(n) < 0.01), "REOPENED", status_c)
    closed = np.full(n, np.datetime64("NaT", "D"), dtype="datetime64[D]")
    closed[last_pay.index.values] = last_pay.values.astype("datetime64[D]")
    closed = np.where(status_c == "CLOSED", closed, np.where(status_c == "CLOSED_NIL", c["reported_date"] + 45 * DAY,
                                                              np.datetime64("NaT", "D")))
    closed = np.minimum(closed, DATA_END) if len(closed) else closed

    claims_df = pd.DataFrame({
        "_ci": np.arange(n), "_pi": c["_pi"],
        "loss_date": c["loss_date"].astype("datetime64[D]"),
        "reported_date": c["reported_date"].astype("datetime64[D]"),
        "claim_type": c["claim_type"], "status": status_c,
        "case_reserve": np.round(reserve, 2), "paid_to_date": np.round(paid_to_date, 2),
        "closed_date": closed,
    })
    # Claims reported after the extract date do not exist yet
    claims_df = claims_df[claims_df["reported_date"].values <= DATA_END]
    pay = pay[paid_mask & np.isin(pay["_ci"].values, claims_df["_ci"].values)]
    return claims_df, pay


# --------------------------------------------------------------------------------------
# 5. Expenses (finance ledger extract, monthly by product)
# --------------------------------------------------------------------------------------
def build_expenses(rng, entity, product_code, pol, claims_df, scale) -> pd.DataFrame:
    p = PRODUCTS[product_code]
    inc_m = months(pol["inception_date"].values.astype("datetime64[D]"))
    end_m = months(pol["_end"].values.astype("datetime64[D]"))
    mis = np.arange(months(TXN_START), months(DATA_END) + 1)
    new_business = np.array([(inc_m == mi).sum() for mi in mis])
    in_force = np.array([((inc_m <= mi) & (end_m > mi)).sum() for mi in mis])
    reported = np.zeros(len(mis))
    if claims_df is not None and len(claims_df):
        rm = months(claims_df["reported_date"].values.astype("datetime64[D]")) - mis[0]
        rm = rm[(rm >= 0) & (rm < len(mis))]
        reported = np.bincount(rm, minlength=len(mis))
    inflation = 1.0 + 0.0058 * (mis - mis[0])          # ~7% a year
    rows = []
    # Non-attributable corporate overhead per month at scale 1.0, roughly 5% of premium
    overhead_base = {"UKL": 500_000, "UKG": 130_000, "IEL": 300_000, "DEH": 100_000, "FRG": 90_000}[entity] * scale
    share = 1 / len(VOLUMES[entity])
    for i, mi in enumerate(mis):
        label = str(EPOCH + mi)
        noise = rng.normal(1, 0.04, 4)
        amounts = {
            "ACQUISITION": new_business[i] * p.acq_cost * inflation[i] * noise[0],
            "MAINTENANCE": max(in_force[i], 0) * p.maint_cost / 12 * inflation[i] * noise[1],
            "CLAIMS_HANDLING": reported[i] * (180 if p.line != "LIFE" else 90) * inflation[i] * noise[2],
            "OVERHEAD": overhead_base * share * inflation[i] * noise[3],
        }
        for etype, amount in amounts.items():
            rows.append((label, etype, etype != "OVERHEAD", round(float(amount), 2)))
    df = pd.DataFrame(rows, columns=["period_month", "expense_type", "is_attributable", "amount"])
    df.insert(0, "product_code", product_code)
    df.insert(0, "entity_code", entity)
    df["cost_centre"] = df["expense_type"].map({"ACQUISITION": "CC100-SALES", "MAINTENANCE": "CC200-OPS",
                                                "CLAIMS_HANDLING": "CC300-CLAIMS", "OVERHEAD": "CC900-CORP"})
    df["currency"] = ENTITY[entity][3]
    return df


# --------------------------------------------------------------------------------------
# 6. Quarterly measures per group of contracts (feeds the valuation engine)
# --------------------------------------------------------------------------------------
def goc_measures(pol, prem_df, claims_df, pay_df, exp_df) -> pd.DataFrame:
    """One row per group of contracts and valuation quarter with the actuals and in-force measures."""
    goc = pol["group_of_contracts_id"].values
    inc = pol["inception_date"].values.astype("datetime64[D]")
    end = pol["_end"].values.astype("datetime64[D]")
    sa = pol["sum_assured"].values
    ap = pol["annual_premium"].values
    freq = pol["premium_frequency"].values
    n_q = len(QUARTER_ENDS)
    out = []
    for qi, qe in enumerate(QUARTER_ENDS):
        qs = (qe.astype("datetime64[M]") - np.timedelta64(2, "M")).astype("datetime64[D]")
        active = (inc <= qe) & (end > qe)
        new = (inc >= qs) & (inc <= qe)
        covered_days = np.clip((np.minimum(end, qe + np.timedelta64(1, "D")) - np.maximum(inc, qs)).astype(int), 0, None)
        annualised = np.where(freq == "SINGLE", 0.0, ap)
        years_in = np.clip((qe - inc).astype(int), 0, None) / 365.25
        remaining = np.where(end > qe, np.clip((np.minimum(end, qe + np.timedelta64(365 * 40, "D")) - qe).astype(int), 0, None) / 365.25, 0)
        frame = pd.DataFrame({
            "group_of_contracts_id": goc,
            "inforce_count": active.astype(int),
            "inforce_sum_assured": np.where(active, sa, 0.0),
            "inforce_annual_premium": np.where(active, annualised, 0.0),
            "nb_annual_premium": np.where(new, np.where(freq == "SINGLE", ap, annualised), 0.0),
            "earned_premium": annualised * covered_days / 365.25,
            "fund_proxy": np.where(active, annualised * years_in * 1.03, 0.0),
            "remaining_years_x_premium": np.where(active, annualised * np.minimum(remaining, 25), 0.0),
        })
        g = frame.groupby("group_of_contracts_id").sum()
        g["quarter_index"] = qi
        out.append(g)
    m = pd.concat(out).reset_index()

    pq = quarter_index(prem_df["transaction_date"].values.astype("datetime64[D]"))
    cash = prem_df[np.isin(prem_df["transaction_type"].values, ["COLLECTED", "REVERSAL"])]
    cq = pq[np.isin(prem_df["transaction_type"].values, ["COLLECTED", "REVERSAL"])]
    prem_q = pd.DataFrame({"group_of_contracts_id": goc[cash["_pi"].values], "quarter_index": cq,
                           "actual_premiums": cash["amount"].values}).groupby(
        ["group_of_contracts_id", "quarter_index"]).sum()
    m = m.merge(prem_q, on=["group_of_contracts_id", "quarter_index"], how="left")

    if pay_df is not None and len(pay_df):
        pol_of_claim = claims_df.set_index("_ci")["_pi"]
        pp = pay_df[pay_df["payment_type"] != "EXPENSE"]
        frame = pd.DataFrame({
            "group_of_contracts_id": goc[pol_of_claim.loc[pp["_ci"].values].values],
            "quarter_index": quarter_index(pp["payment_date"].values.astype("datetime64[D]")),
            "actual_claims": np.where(pp["payment_type"] == "SURRENDER", 0.0, pp["amount"]),
            "actual_investment_component": np.where(pp["payment_type"] == "SURRENDER", pp["amount"], 0.0),
        })
        m = m.merge(frame.groupby(["group_of_contracts_id", "quarter_index"]).sum(),
                    on=["group_of_contracts_id", "quarter_index"], how="left")
        # Liability for incurred claims at each quarter end (PAA): ultimate - paid, for losses so far
        cl = claims_df
        ult = np.bincount(pp["_ci"].values, weights=pp["amount"].values, minlength=int(cl["_ci"].max()) + 1)
        lic_rows = []
        loss_d = cl["loss_date"].values.astype("datetime64[D]")
        ci = cl["_ci"].values
        g_of_claim = goc[cl["_pi"].values]
        for qi, qe in enumerate(QUARTER_ENDS):
            paid_by = pp[pp["payment_date"].values <= qe]
            paid_amt = np.bincount(paid_by["_ci"].values, weights=paid_by["amount"].values, minlength=len(ult))
            occurred = loss_d <= qe
            # outstanding = paid after the quarter end (up to the extract date) + case reserve still open
            os_amt = np.clip(ult[ci] - paid_amt[ci], 0, None) + cl["case_reserve"].values
            lic_rows.append(pd.DataFrame({"group_of_contracts_id": g_of_claim[occurred],
                                          "quarter_index": qi, "lic": os_amt[occurred]}))
        lic = pd.concat(lic_rows).groupby(["group_of_contracts_id", "quarter_index"]).sum()
        m = m.merge(lic, on=["group_of_contracts_id", "quarter_index"], how="left")

    for col in ("actual_premiums", "actual_claims", "actual_investment_component", "lic"):
        if col not in m:
            m[col] = 0.0
    m = m.fillna(0.0)

    # Attributable expenses allocated to groups by in-force count share within the product
    e = exp_df[exp_df["is_attributable"]].copy()
    e["quarter_index"] = quarter_index(pd.to_datetime(e["period_month"]).values.astype("datetime64[D]"))
    e_q = e.groupby("quarter_index")["amount"].sum()
    count_q = m.groupby("quarter_index")["inforce_count"].transform("sum")
    m["actual_expenses"] = m["quarter_index"].map(e_q).fillna(0) * m["inforce_count"] / count_q.replace(0, np.nan)
    m["actual_expenses"] = m["actual_expenses"].fillna(0.0)
    return m


# --------------------------------------------------------------------------------------
# 7. IFRS 17 valuation engine output
# --------------------------------------------------------------------------------------
LOCKED_IN = {"GBP": {y: r for y, r in zip(range(2012, 2027), [2.2, 2.0, 2.2, 1.8, 1.4, 1.3, 1.5, 1.0, 0.6, 0.8,
                                                             2.9, 4.4, 4.1, 4.4, 4.2])},
             "EUR": {y: r for y, r in zip(range(2012, 2027), [1.6, 1.5, 1.2, 0.6, 0.3, 0.4, 0.6, 0.1, -0.1, 0.0,
                                                             1.9, 2.9, 2.6, 2.7, 2.6])}}


def ave_factor(entity, product, quarter_label, measure):
    """How far actual experience is from what the valuation engine expected (story + nothing else)."""
    f = 1.0
    if measure == "claims":
        if entity == "UKL" and product in ("TERM", "WOL") and quarter_label == "2022Q1":
            f = 1.30
        if entity == "UKG" and product == "MOT":
            f = {"2023Q1": 1.18, "2023Q2": 1.24, "2023Q3": 1.22, "2023Q4": 1.16, "2024Q1": 1.10,
                 "2024Q2": 1.06}.get(quarter_label, 1.0)
        if entity == "UKG" and product == "HOM" and quarter_label == "2024Q1":
            f = 1.60
        if entity == "FRG" and product == "HOM" and quarter_label == "2025Q3":
            f = 1.45
        if entity == "DEH" and product == "HLT" and quarter_label == "2026Q2":
            f = 0.86
        if entity == "UKL" and product == "ANN" and quarter_label >= "2024Q1":
            f = 0.97
    if measure == "investment_component" and entity == "IEL" and product == "UL" and quarter_label == "2025Q2":
        f = 2.8
    return f


def build_ifrs17(rng, entity, measures: pd.DataFrame, rates: dict) -> dict[str, list]:
    currency = ENTITY[entity][3]
    by_quarter = {qi: [] for qi in range(len(QUARTER_ENDS))}
    for goc_id, g in measures.groupby("group_of_contracts_id"):
        g = g.sort_values("quarter_index")
        ent, product, cohort, prof = goc_id.split("-")
        cohort = int(cohort)
        p = PRODUCTS[product]
        locked = LOCKED_IN[currency][cohort] / 100
        csm = lc = bel = ra = None
        for _, r in g.iterrows():
            qi = int(r["quarter_index"])
            qe = QUARTER_ENDS[qi]
            ql = f"{str(qe)[:4]}Q{(int(str(qe)[5:7]) - 1) // 3 + 1}"
            started = r["inforce_count"] > 0 or r["actual_premiums"] != 0 or r["actual_claims"] != 0 or r["lic"] > 0
            if not started and csm is None:
                continue
            rate = rates[(currency, int(months(qe)))]
            rate0 = rates[(currency, int(months(np.datetime64("2021-12-01"))))]
            noise = rng.normal(1, 0.03, 4)
            exp_prem = r["actual_premiums"] / noise[0]
            exp_claims = r["actual_claims"] / (noise[1] * ave_factor(entity, product, ql, "claims"))
            exp_ic = r["actual_investment_component"] / (noise[2] * ave_factor(entity, product, ql, "investment_component"))
            exp_exp = r["actual_expenses"] / noise[3]

            # Best estimate liability (present value of future cash flows) by product
            if product == "ANN":
                annuity_factor = (1 - (1 + rate) ** -14) / rate
                bel_c = r["inforce_sum_assured"] * annuity_factor
                if entity == "UKL" and ql >= "2026Q3":
                    bel_c *= 0.955                      # longevity assumption update
            elif product in ("UL", "WOL"):
                bel_c = r["fund_proxy"] * (0.97 if product == "UL" else 0.62)
            elif p.model == "PAA":
                bel_c = r["lic"] * 1.12                 # LIC incl. IBNR loading
            else:
                bel_c = -0.32 * r["remaining_years_x_premium"] * (1 - 6 * (rate - rate0))
            ra_c = abs(bel_c) * p.ra_pct + (r["inforce_annual_premium"] * 0.05 if p.model != "PAA" else 0)
            bel_open = bel if bel is not None else bel_c
            ra_open = ra if ra is not None else ra_c
            release_frac = 0.0 if r["inforce_count"] == 0 else min(
                0.9, r["inforce_annual_premium"] / 4 / max(r["remaining_years_x_premium"] + r["inforce_annual_premium"] / 4, 1))
            if p.model == "PAA":
                release_frac = 0.25
            ra_release = ra_open * release_frac
            ra_nb = r["nb_annual_premium"] * p.ra_pct * 2 if p.model != "PAA" else 0.0

            row = {
                "group_of_contracts_id": goc_id, "portfolio_id": f"{entity}-{product}", "product_code": product,
                "cohort_year": cohort, "profitability_group": {"ONR": "ONEROUS", "NSR": "NO_SIGNIFICANT_RISK",
                                                               "OTH": "OTHER"}[prof],
                "measurement_model": p.model, "transition_approach": "FVA" if cohort < 2022 else "FULL",
                "expected_premiums": round(exp_prem, 2), "expected_claims": round(exp_claims, 2),
                "expected_investment_component": round(exp_ic, 2), "expected_expenses": round(exp_exp, 2),
                "bel_opening": round(bel_open, 2), "bel_closing": round(bel_c, 2),
                "ra_opening": round(ra_open, 2), "ra_new_business": round(ra_nb, 2),
                "ra_release": round(ra_release, 2),
                "ra_closing": round(ra_c, 2),
                "insurance_finance_expense": round((bel_open + ra_open + (csm or 0)) * locked / 4, 2),
                "locked_in_rate": round(locked, 5), "current_discount_rate_10y": round(rate, 5),
                "coverage_units_current": round(r["inforce_sum_assured"], 0),
                "inforce_policy_count": int(r["inforce_count"]),
            }
            row["ra_changes_in_estimates"] = round(row["ra_closing"] - row["ra_opening"] - row["ra_new_business"]
                                                   + row["ra_release"], 2)

            pv_nb = r["nb_annual_premium"] * (1 if product == "ANN" else (0.9 if p.model == "PAA" else 9.0))
            if p.model == "PAA":
                lc_nb = pv_nb * 0.08 if prof == "ONR" else 0.0
                lc_open = lc or 0.0
                lc_rel = lc_open * 0.30
                lc_close = lc_open + lc_nb - lc_rel
                row.update(csm_opening=0.0, csm_new_business=0.0, csm_interest_accretion=0.0,
                           csm_changes_in_estimates=0.0, csm_release=0.0, csm_closing=0.0,
                           lc_opening=round(lc_open, 2), lc_new_business=round(lc_nb, 2), lc_changes_in_estimates=0.0,
                           lc_release=round(lc_rel, 2), lc_closing=round(lc_close, 2),
                           paa_insurance_revenue=round(r["earned_premium"], 2))
                lc = lc_close
            else:
                if csm is None:     # first quarter: transition (FVA) or first new business
                    csm_open = (r["remaining_years_x_premium"] * p.margin * 0.6) if cohort < 2022 else 0.0
                    lc_open = 0.0
                    if prof == "ONR":
                        lc_open, csm_open = csm_open * 0.2, 0.0
                else:
                    csm_open, lc_open = csm, lc
                csm_nb = 0.0 if prof == "ONR" else pv_nb * p.margin * (1.15 if prof == "NSR" else 1.0)
                lc_nb = pv_nb * 0.05 if prof == "ONR" else 0.0
                accretion = csm_open * locked / 4
                coe = csm_open * rng.normal(0, 0.012)
                if p.model == "VFA":
                    coe += csm_open * rng.normal(0.004, 0.02)      # share of underlying item returns
                if entity == "UKL" and product == "ANN" and ql == "2026Q3":
                    coe += abs(bel_open) * 0.045 * 0.55            # longevity release, part to CSM
                if entity == "IEL" and product == "UL" and ql == "2025Q2":
                    coe -= csm_open * 0.12                         # mass lapse: lost future fees
                if entity == "UKL" and product == "TERM" and ql == "2022Q1":
                    coe -= csm_open * 0.03
                pre_release = csm_open + csm_nb + accretion + coe
                lc_change = 0.0
                if pre_release < 0:                                 # group turns onerous
                    lc_change, pre_release, coe = -pre_release, 0.0, coe - pre_release
                rel = pre_release * max(release_frac, 0.02)
                csm_close = pre_release - rel
                lc_rel = lc_open * max(release_frac, 0.02)
                lc_close = lc_open + lc_nb + lc_change - lc_rel
                row.update(csm_opening=round(csm_open, 2), csm_new_business=round(csm_nb, 2),
                           csm_interest_accretion=round(accretion, 2), csm_changes_in_estimates=round(coe, 2),
                           csm_release=round(rel, 2), csm_closing=round(csm_close, 2),
                           lc_opening=round(lc_open, 2), lc_new_business=round(lc_nb, 2),
                           lc_changes_in_estimates=round(lc_change, 2), lc_release=round(lc_rel, 2),
                           lc_closing=round(lc_close, 2), paa_insurance_revenue=0.0)
                # rounding: make the roll-forward close exactly
                row["csm_closing"] = round(row["csm_opening"] + row["csm_new_business"] + row["csm_interest_accretion"]
                                           + row["csm_changes_in_estimates"] - row["csm_release"], 2)
                row["lc_closing"] = round(row["lc_opening"] + row["lc_new_business"] + row["lc_changes_in_estimates"]
                                          - row["lc_release"], 2)
                csm, lc = row["csm_closing"], row["lc_closing"]
            bel, ra = bel_c, ra_c
            by_quarter[qi].append(row)
    return by_quarter


# --------------------------------------------------------------------------------------
# 8. Solvency II results
# --------------------------------------------------------------------------------------
TARGET_RATIO = {   # eligible own funds / SCR before story effects
    "UKL": 1.72, "UKG": 1.55, "IEL": 1.86, "DEH": 2.08, "FRG": 1.64,
}


def ratio_story(entity, ql):
    bump = 0.0
    if entity == "UKL":
        bump += {"2022Q3": -0.09, "2022Q4": -0.04}.get(ql, 0.0)
        bump += 0.06 if ql >= "2026Q3" else 0.0
    if entity == "UKG":
        bump += {"2023Q1": -0.06, "2023Q2": -0.12, "2023Q3": -0.15, "2023Q4": -0.12, "2024Q1": -0.13,
                 "2024Q2": -0.07, "2024Q3": -0.04}.get(ql, 0.0)
    if entity == "IEL":
        bump += 0.12 if ql >= "2024Q2" else 0.0
        bump += -0.15 if ql == "2025Q2" else (-0.09 if ql == "2025Q3" else (-0.05 if "2025Q3" < ql <= "2026Q1" else 0.0))
    if entity == "DEH" and ql >= "2026Q2":
        bump += 0.04
    if entity == "FRG":
        bump += {"2025Q3": -0.09, "2025Q4": -0.05}.get(ql, 0.0)
    return bump


def build_solvency(rng, entity, ifrs_by_q: dict, measures: pd.DataFrame, rates: dict, scale: float) -> dict[int, dict]:
    currency = ENTITY[entity][3]
    amcr = ENTITY[entity][6] * scale       # scaled with the data so small test runs stay coherent
    btype = ENTITY[entity][4]
    results = {}
    prev_total = None
    t2_fixed = t1r_fixed = None
    for qi, qe in enumerate(QUARTER_ENDS):
        ql = f"{str(qe)[:4]}Q{(int(str(qe)[5:7]) - 1) // 3 + 1}"
        rows = pd.DataFrame(ifrs_by_q[qi])
        mq = measures[measures["quarter_index"] == qi]
        by_prod = rows.groupby("product_code")[["bel_closing", "ra_closing", "csm_closing"]].sum() if len(rows) else None

        def bel_of(*prods):
            if by_prod is None:
                return 0.0
            return float(by_prod.loc[by_prod.index.intersection(prods), "bel_closing"].abs().sum())

        sa = mq.assign(product=mq["group_of_contracts_id"].str.split("-").str[1]).groupby("product")[
            ["inforce_sum_assured", "inforce_annual_premium", "earned_premium", "lic"]].sum()

        def m(col, *prods):
            return float(sa.loc[sa.index.intersection(prods), col].sum())

        total_bel = float(rows["bel_closing"].abs().sum()) if len(rows) else 0.0
        assets = total_bel * 1.18 + m("earned_premium", *PRODUCTS) * 1.6 + 5e6
        rate = rates[(currency, int(months(qe)))]
        mkt = {
            "INTEREST_RATE": total_bel * 0.022 * (1.3 if rate < 0.02 else 1.0),
            "EQUITY": assets * 0.12 * 0.39,
            "PROPERTY": assets * 0.03 * 0.25,
            "SPREAD": assets * 0.40 * 0.045,
            "CURRENCY": assets * 0.04 * 0.25,
            "CONCENTRATION": assets * 0.002,
        }
        life = {
            "MORTALITY": m("inforce_sum_assured", "TERM", "WOL", "UL") * 0.0012,
            "LONGEVITY": bel_of("ANN") * 0.055 * (0.93 if (entity == "UKL" and ql >= "2026Q3") else 1.0),
            "DISABILITY_MORBIDITY": bel_of("IP") * 0.25 + m("inforce_annual_premium", "IP") * 0.6,
            "LAPSE": (bel_of("UL", "WOL") * 0.06 + m("inforce_annual_premium", "TERM") * 1.2)
                     * (1.3 if (entity == "IEL" and ql >= "2025Q2") else 1.0),
            "EXPENSE": m("inforce_annual_premium", "TERM", "WOL", "UL", "IP", "ANN") * 0.08 + bel_of("ANN") * 0.004,
            "LIFE_CAT": m("inforce_sum_assured", "TERM", "WOL", "UL") * 0.0015,
        }
        nl = {
            "PREMIUM_RESERVE": (m("earned_premium", "MOT", "HOM", "COM", "LIA") + m("lic", "MOT", "HOM", "COM", "LIA")) * 0.27,
            "NL_CAT": m("inforce_sum_assured", "HOM", "COM") * 0.0009,
            "NL_LAPSE": m("earned_premium", "MOT", "HOM", "COM", "LIA") * 0.02,
        }
        health = {
            "SLT_HEALTH": bel_of("HIP") * 0.25 + m("inforce_annual_premium", "HIP") * 0.6,
            "NSLT_HEALTH": (m("earned_premium", "HLT") + m("lic", "HLT")) * 0.16,
            "HEALTH_CAT": m("inforce_sum_assured", "HLT") * 0.00005,
        }
        counterparty = {"TYPE_1": assets * 0.006, "TYPE_2": m("earned_premium", *PRODUCTS) * 0.01}
        modules = {"MARKET": mkt, "COUNTERPARTY_DEFAULT": counterparty, "LIFE_UNDERWRITING": life,
                   "NON_LIFE_UNDERWRITING": nl, "HEALTH_UNDERWRITING": health}
        scr_rows, module_totals = [], {}
        for mod, subs in modules.items():
            subs = {k: v * rng.normal(1, 0.01) for k, v in subs.items() if v > 1}
            if not subs:
                continue
            gross = sum(subs.values())
            div = -gross * (0.22 if len(subs) > 2 else 0.1)
            for k, v in subs.items():
                scr_rows.append({"module": mod, "sub_module": k, "amount": round(v, 2)})
            scr_rows.append({"module": mod, "sub_module": "INTRA_MODULE_DIVERSIFICATION", "amount": round(div, 2)})
            module_totals[mod] = gross + div
        bscr_gross = sum(module_totals.values())
        bscr_div = -bscr_gross * 0.24
        bscr = bscr_gross + bscr_div
        earned_annual = m("earned_premium", *PRODUCTS) * 4
        op = min(0.3 * bscr, 0.04 * earned_annual + 0.0045 * total_bel)
        lac_tp = -bscr * 0.04 if btype == "LIFE" else 0.0
        lac_dt = -(bscr + op + lac_tp) * 0.12
        scr_rows += [
            {"module": "BSCR_DIVERSIFICATION", "sub_module": "BETWEEN_MODULES", "amount": round(bscr_div, 2)},
            {"module": "OPERATIONAL", "sub_module": "OPERATIONAL", "amount": round(op, 2)},
            {"module": "ADJUSTMENTS", "sub_module": "LAC_TECHNICAL_PROVISIONS", "amount": round(lac_tp, 2)},
            {"module": "ADJUSTMENTS", "sub_module": "LAC_DEFERRED_TAXES", "amount": round(lac_dt, 2)},
        ]
        scr = sum(r["amount"] for r in scr_rows)

        # Own funds: fixed instruments, then T1 unrestricted solved to hit the target eligible ratio
        if t2_fixed is None:
            t2_fixed = {"UKL": 0.28, "UKG": 0.10, "IEL": 0.0, "DEH": 0.05, "FRG": 0.12}[entity] * scr
            t1r_fixed = {"UKL": 0.12, "UKG": 0.0, "IEL": 0.0, "DEH": 0.0, "FRG": 0.0}[entity] * scr
            dta = {"UKL": 0.04, "UKG": 0.24, "IEL": 0.03, "DEH": 0.02, "FRG": 0.05}[entity]
            share_cap = {"UKL": 0.30, "UKG": 0.45, "IEL": 0.35, "DEH": 0.40, "FRG": 0.42}[entity] * scr
        t2 = t2_fixed + (0.26 * scr if (entity == "IEL" and ql >= "2024Q2") else 0.0)
        t3 = dta * scr * rng.normal(1, 0.03)
        target = (TARGET_RATIO[entity] + ratio_story(entity, ql) + rng.normal(0, 0.012)) * scr
        t3_elig = min(t3, 0.15 * scr)
        t23_elig = min(t2 + t3_elig, 0.5 * scr)
        t1u = (target - t23_elig) / (1 + 0.0)
        t1r_elig = min(t1r_fixed, 0.25 * t1u)
        t1u = target - t23_elig - t1r_elig
        surplus = 0.10 * scr if entity in ("UKL", "IEL") else 0.0
        rff = -0.6 * surplus
        dividends = -0.05 * scr if ql[-2:] in ("Q4",) else 0.0
        recon = t1u - share_cap - share_cap * 0.35 - surplus - rff - dividends
        own_funds = [
            {"item_code": "ORDINARY_SHARE_CAPITAL", "item_name": "Ordinary share capital", "tier": "T1_UNRESTRICTED",
             "amount": round(share_cap, 2)},
            {"item_code": "SHARE_PREMIUM", "item_name": "Share premium account", "tier": "T1_UNRESTRICTED",
             "amount": round(share_cap * 0.35, 2)},
            {"item_code": "SURPLUS_FUNDS", "item_name": "Surplus funds (with-profits)", "tier": "T1_UNRESTRICTED",
             "amount": round(surplus, 2)},
            {"item_code": "RECONCILIATION_RESERVE", "item_name": "Reconciliation reserve", "tier": "T1_UNRESTRICTED",
             "amount": round(recon, 2)},
            {"item_code": "RING_FENCED_FUND_ADJUSTMENT", "item_name": "Restricted own funds in ring-fenced funds",
             "tier": "T1_UNRESTRICTED", "amount": round(rff, 2)},
            {"item_code": "FORESEEABLE_DIVIDENDS", "item_name": "Foreseeable dividends and distributions",
             "tier": "T1_UNRESTRICTED", "amount": round(dividends, 2)},
            {"item_code": "RT1_NOTES", "item_name": "Restricted Tier 1 notes", "tier": "T1_RESTRICTED",
             "amount": round(t1r_fixed, 2)},
            {"item_code": "SUBORDINATED_DEBT_T2", "item_name": "Tier 2 subordinated liabilities", "tier": "T2",
             "amount": round(t2, 2)},
            {"item_code": "NET_DEFERRED_TAX_ASSETS", "item_name": "Net deferred tax assets", "tier": "T3",
             "amount": round(t3, 2)},
        ]
        own_funds = [o for o in own_funds if abs(o["amount"]) > 0.5]
        total = sum(o["amount"] for o in own_funds)

        movement = []
        if prev_total is not None:
            delta = total - prev_total
            parts = {
                "OPERATING_CAPITAL_GENERATION": scr * rng.normal(0.035, 0.008),
                "NEW_BUSINESS_STRAIN": -scr * rng.normal(0.012, 0.003),
                "ECONOMIC_VARIANCE": 0.0,
                "ASSUMPTION_CHANGES": 0.0,
                "MODEL_CHANGES": scr * rng.normal(0, 0.003),
                "CAPITAL_ISSUANCE": 0.26 * scr if (entity == "IEL" and ql == "2024Q2") else 0.0,
                "DIVIDENDS": dividends,
            }
            if entity == "UKL" and ql == "2026Q3":
                parts["ASSUMPTION_CHANGES"] = 0.075 * scr
            if entity == "IEL" and ql == "2025Q2":
                parts["ASSUMPTION_CHANGES"] = -0.06 * scr
            parts["ECONOMIC_VARIANCE"] = delta - sum(parts.values()) - scr * rng.normal(0, 0.004)
            parts["TAX_AND_OTHER"] = delta - sum(parts.values())
            movement = [{"driver": k, "amount": round(v, 2)} for k, v in parts.items()]
            drift = round(delta - sum(x["amount"] for x in movement), 2)
            movement[-1]["amount"] = round(movement[-1]["amount"] + drift, 2)
        prev_total = total

        linear_share = {"UKL": 0.36, "UKG": 0.38, "IEL": 0.33, "DEH": 0.52, "FRG": 0.22}[entity]
        results[qi] = {
            "own_funds": own_funds, "scr": scr_rows,
            "mcr": {"linear_mcr": round(scr * linear_share * rng.normal(1, 0.02), 2),
                    "absolute_floor": float(amcr)},
            "own_funds_movement": movement,
            "balance_sheet": {"total_assets": round(assets, 2), "technical_provisions": round(total_bel * 1.04, 2)},
        }
    return results


def entity_financials(rng, entity, ifrs_rows, solvency_q, rates, qe):
    currency = ENTITY[entity][3]
    rows = pd.DataFrame(ifrs_rows)
    assets = solvency_q["balance_sheet"]["total_assets"]
    rate = rates[(currency, int(months(qe)))]
    nl_rev = float(rows.loc[rows["measurement_model"] == "PAA", "paa_insurance_revenue"].sum()) if len(rows) else 0.0
    ceded = nl_rev * 0.11 + float(rows["expected_claims"].sum()) * 0.03
    recov_factor = 0.62
    q = f"{str(qe)[:4]}Q{(int(str(qe)[5:7]) - 1) // 3 + 1}"
    if (entity == "UKG" and q == "2024Q1") or (entity == "FRG" and q == "2025Q3"):
        recov_factor = 1.35
    # Bonds are held at amortised cost / FVOCI (OCI option), so P&L earns the book yield:
    # roughly the locked-in rates of the liabilities they back, plus a credit spread.
    weights = rows["bel_closing"].abs() if len(rows) else pd.Series([1.0])
    book_yield = float((weights * rows["locked_in_rate"]).sum() / max(weights.sum(), 1)) if len(rows) else rate
    book_yield = 0.75 * book_yield + 0.25 * rate + 0.006
    return {
        "investment_income": round(assets * book_yield / 4 * rng.normal(1, 0.04), 2),
        "other_income": round(assets * 0.0004 * rng.normal(1, 0.2), 2),
        "reinsurance_premiums_ceded": round(ceded, 2),
        "reinsurance_recoveries": round(ceded * recov_factor * rng.normal(1, 0.08), 2),
        "total_assets": round(assets, 2),
    }


# --------------------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "data" / "insurance"))
    parser.add_argument("--scale", type=float, default=1.0, help="volume multiplier (default 1.0)")
    args = parser.parse_args()
    out = Path(args.out)
    t0 = time.time()
    rng = np.random.default_rng(SEED)
    totals = {"policies": 0, "premium_transactions": 0, "claims": 0, "claim_payments": 0, "expenses": 0}

    print(f"Writing to {out} (scale {args.scale})")
    rates = build_market_data(rng, out)["rates"]

    id_ranges = []
    for entity_no, (entity, products) in enumerate(VOLUMES.items(), start=1):
        e_pol, e_prem, e_claims, e_pay, e_exp, e_measures = [], [], [], [], [], []
        claim_seq = pay_seq = txn_seq = 0
        for product_code, n_base in products.items():
            prng = np.random.default_rng([SEED, stable_id(entity, product_code)])
            pol = build_policies(prng, entity, product_code, n_base, args.scale)
            prem = build_premiums(prng, pol)
            claims_df, pay = build_claims(prng, entity, product_code, pol)
            exp = build_expenses(prng, entity, product_code, pol, claims_df, args.scale)
            e_measures.append(goc_measures(pol, prem, claims_df, pay, exp))
            id_ranges.append({"entity_code": entity, "product_code": product_code,
                              "policy_id_prefix": f"{entity}-{product_code}-", "max_sequence": len(pol),
                              "currency": ENTITY[entity][3], "measurement_model": PRODUCTS[product_code].model,
                              "median_annual_premium": float(np.median(pol["annual_premium"])),
                              "median_sum_assured": float(np.median(pol["sum_assured"]))})

            ids = pol["policy_id"].values
            # numeric ids keep 14 M rows light: entity number * 1e10 + sequence
            prem.insert(0, "transaction_id", entity_no * 10**10 + np.arange(txn_seq + 1, txn_seq + len(prem) + 1))
            txn_seq += len(prem)
            prem.insert(1, "policy_id", ids[prem.pop("_pi").values])
            prem.insert(2, "entity_code", entity)
            prem["currency"] = ENTITY[entity][3]
            e_prem.append(prem)
            if claims_df is not None:
                claim_ids = np.array([f"CL-{entity}-{s:08d}" for s in range(claim_seq + 1, claim_seq + int(claims_df["_ci"].max()) + 2)])
                claim_seq += int(claims_df["_ci"].max()) + 1
                c = claims_df.copy()
                c.insert(0, "claim_id", claim_ids[c.pop("_ci").values])
                c.insert(1, "policy_id", ids[c.pop("_pi").values])
                c.insert(2, "entity_code", entity)
                c.insert(3, "product_code", product_code)
                c["currency"] = ENTITY[entity][3]
                e_claims.append(c)
                py = pay.copy()
                py.insert(0, "payment_id", entity_no * 10**10 + np.arange(pay_seq + 1, pay_seq + len(py) + 1))
                pay_seq += len(py)
                py.insert(1, "claim_id", claim_ids[py.pop("_ci").values])
                py.insert(2, "entity_code", entity)
                py["currency"] = ENTITY[entity][3]
                e_pay.append(py)
            e_exp.append(exp)
            e_pol.append(pol.drop(columns=["_end"]))

        pol_all = pd.concat(e_pol, ignore_index=True)
        write_csv(pol_all, out / f"actuarial/raw/policies/entity={entity}/policies_{entity}.csv.gz")
        prem_all = pd.concat(e_prem, ignore_index=True)
        years = prem_all["transaction_date"].values.astype("datetime64[Y]").astype(int) + 1970
        for y in np.unique(years):
            write_csv(prem_all[years == y],
                      out / f"actuarial/raw/premium_transactions/entity={entity}/year={y}/premium_transactions_{entity}_{y}.csv.gz")
        claims_all = pd.concat(e_claims, ignore_index=True)
        write_csv(claims_all, out / f"actuarial/raw/claims/entity={entity}/claims_{entity}.csv.gz")
        pay_all = pd.concat(e_pay, ignore_index=True).sort_values("payment_date", kind="stable")
        pyears = pay_all["payment_date"].values.astype("datetime64[Y]").astype(int) + 1970
        for y in np.unique(pyears):
            write_csv(pay_all[pyears == y],
                      out / f"actuarial/raw/claim_payments/entity={entity}/year={y}/claim_payments_{entity}_{y}.csv.gz")
        exp_all = pd.concat(e_exp, ignore_index=True)
        exp_all.insert(0, "expense_id", [f"EX-{entity}-{i:07d}" for i in range(1, len(exp_all) + 1)])
        write_csv(exp_all, out / f"actuarial/raw/expenses/entity={entity}/expenses_{entity}.csv.gz")

        # Valuation engine output
        measures = pd.concat(e_measures, ignore_index=True)
        vrng = np.random.default_rng([SEED, stable_id("valuation", entity)])
        ifrs_by_q = build_ifrs17(vrng, entity, measures, rates)
        sii = build_solvency(vrng, entity, ifrs_by_q, measures, rates, args.scale)
        for qi, qe in enumerate(QUARTER_ENDS):
            vdate = str(qe)
            run_id = f"VAL-{vdate.replace('-', '')}-{entity}"
            fin = entity_financials(vrng, entity, ifrs_by_q[qi], sii[qi], rates, qe)
            write_json({
                "valuation_date": vdate, "entity_code": entity, "currency": ENTITY[entity][3],
                "engine": "MeridianVal 4.2", "run_id": run_id, "run_type": "QUARTERLY_CLOSE",
                "basis": {"oci_option": True, "discount_approach": "BOTTOM_UP", "ra_confidence_level": 0.75,
                          "coverage_units": "SUM_ASSURED_IN_FORCE"},
                "groups_of_contracts": ifrs_by_q[qi],
                "entity_results": fin,
            }, out / f"actuarial/valuation/ifrs17/valuation_date={vdate}/entity={entity}/ifrs17_results.json")
            write_json({
                "valuation_date": vdate, "entity_code": entity, "currency": ENTITY[entity][3],
                "engine": "MeridianCapital 2.7", "run_id": run_id.replace("VAL", "SII"),
                "standard_formula": True, **sii[qi],
            }, out / f"actuarial/valuation/solvency2/valuation_date={vdate}/entity={entity}/solvency2_results.json")

        totals["policies"] += len(pol_all)
        totals["premium_transactions"] += len(prem_all)
        totals["claims"] += len(claims_all)
        totals["claim_payments"] += len(pay_all)
        totals["expenses"] += len(exp_all)
        print(f"  {entity}: {len(pol_all):>9,} policies {len(prem_all):>11,} premium txns "
              f"{len(claims_all):>8,} claims {len(pay_all):>10,} payments   ({time.time() - t0:.0f}s)")

    write_json({"entities": [dict(zip(["entity_code", "entity_name", "country", "currency", "business_type",
                                       "supervisor", "absolute_mcr_floor"], e)) for e in ENTITIES]},
               out / "actuarial/reference/entities.json")
    write_json({"products": [{"product_code": k, "product_name": v.name, "line_of_business": v.line,
                              "measurement_model": v.model, "long_term": v.long_term} for k, v in PRODUCTS.items()]},
               out / "actuarial/reference/products.json")
    write_json({"generated_through": str(DATA_END), "ranges": id_ranges},
               out / "actuarial/reference/policy_id_ranges.json")

    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print("Done in {:.0f}s: ".format(time.time() - t0) + ", ".join(f"{v:,} {k}" for k, v in totals.items())
          + f"; {size / 1e6:,.0f} MB on disk")


if __name__ == "__main__":
    main()
