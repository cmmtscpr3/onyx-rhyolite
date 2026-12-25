"""Prepare the economic indicators for the unrest index. It prepares data only and fits no model.

    python build_indicators.py        # rebuilds data/*.csv from the repository's Dataset folder

Weeks run Saturday to Friday, as in ACLED's weekly files. A weekly row holds only what had been published by the
Friday that ends the week.
"""
import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DATASET, OUT = REPO / "Dataset", HERE / "data"
sys.path[:0] = [str(REPO / "EarlyWarning"), str(REPO / "Collectors")]
from ews.inventory import load_inventory  # noqa: E402
from ews.load import load_pihps  # noqa: E402

FIRST_WEEK = pd.Timestamp("2015-01-03")      # first Saturday of 2015
MONTHS_FROM = "2015-01-01"
MAX_AGE_DAYS = {"fuel": 70}                  # an older monthly figure is left blank, not carried on
DEFAULT_MAX_AGE = 200

# (months after the month described, day of that month) on which a figure counts as published. Set late on purpose.
RELEASE = {"inflation": (1, 5), "survey": (1, 15), "fx": (1, 1), "payments": (3, 1), "fuel": (1, 1)}

# The five parts of the Economic Pressure Index and their sign (up = more pressure). Same as in Study 1.
EPI_PARTS = {"inflation_headline_yoy": 1, "inflation_volatile_yoy": 1, "inflation_administered_yoy": 1,
             "rupiah_yoy": 1, "consumer_confidence": -1}
RUPIAH_Z_FROM = "2010-01-01"                 # where Study 1 starts the past mean and spread of the exchange rate

# Weeks dated on a public holiday in which the average food price moves by more than 5% and mostly moves back a week
# later: a reporting gap. They stay in food_prices_weekly.csv but are not used in the price changes.
FOOD_WEEKS_NOT_USED = pd.to_datetime(["2019-02-05", "2020-12-09", "2021-04-02", "2022-05-16", "2023-12-25"])

FOODS = {"01_beras": "rice", "02_daging_ayam": "chicken", "03_daging_sapi": "beef", "04_telur_ayam": "eggs",
         "05_bawang_merah": "shallots", "06_bawang_putih": "garlic", "07_cabai_merah": "red_chili",
         "08_cabai_rawit": "birds_eye_chili", "09_minyak_goreng": "cooking_oil", "10_gula_pasir": "sugar"}

IDUL_FITRI = pd.to_datetime(["2015-07-17", "2016-07-06", "2017-06-25", "2018-06-15", "2019-06-05", "2020-05-24",
                             "2021-05-13", "2022-05-02", "2023-04-22", "2024-04-10", "2025-03-31", "2026-03-20"])
NATIONAL_VOTE = pd.to_datetime(["2019-04-17", "2024-02-14"])
REGIONAL_VOTE = pd.to_datetime(["2015-12-09", "2017-02-15", "2018-06-27", "2020-12-09", "2024-11-27"])
COVID = pd.Timestamp("2020-04-01"), pd.Timestamp("2020-06-30")

PROVINCES = {
    "ACEH": "Aceh", "BALI": "Bali", "BANTEN": "Banten", "BENGKULU": "Bengkulu", "DI YOGYAKARTA": "Yogyakarta",
    "DKI JAKARTA": "Jakarta", "GORONTALO": "Gorontalo", "JAMBI": "Jambi", "JAWA BARAT": "West Java",
    "JAWA TENGAH": "Central Java", "JAWA TIMUR": "East Java", "KALIMANTAN BARAT": "West Kalimantan",
    "KALIMANTAN SELATAN": "South Kalimantan", "KALIMANTAN TENGAH": "Central Kalimantan",
    "KALIMANTAN TIMUR": "East Kalimantan", "KALIMANTAN UTARA": "North Kalimantan",
    "KEPULAUAN BANGKA BELITUNG": "Bangka Belitung Islands", "KEPULAUAN RIAU": "Riau Islands", "LAMPUNG": "Lampung",
    "MALUKU": "Maluku", "MALUKU UTARA": "North Maluku", "NUSA TENGGARA BARAT": "West Nusa Tenggara",
    "NUSA TENGGARA TIMUR": "East Nusa Tenggara", "PAPUA": "Papua", "PAPUA BARAT": "West Papua",
    "PAPUA BARAT DAYA": "Southwest Papua", "PAPUA PEGUNUNGAN": "Highland Papua", "PAPUA SELATAN": "South Papua",
    "PAPUA TENGAH": "Central Papua", "RIAU": "Riau", "SULAWESI BARAT": "West Sulawesi",
    "SULAWESI SELATAN": "South Sulawesi", "SULAWESI TENGAH": "Central Sulawesi",
    "SULAWESI TENGGARA": "Southeast Sulawesi", "SULAWESI UTARA": "North Sulawesi", "SUMATERA BARAT": "West Sumatra",
    "SUMATERA SELATAN": "South Sumatra", "SUMATERA UTARA": "North Sumatra"}


def growth(s, months):
    return 100 * (s / s.shift(months) - 1)


def expanding_z(s, min_periods=36):
    """z-score that uses the mean and spread of the past only."""
    return (s - s.expanding(min_periods).mean()) / s.expanding(min_periods).std()


def _bi(name, ids):
    d = pd.read_csv(DATASET / "Consumption" / f"{name}.csv", parse_dates=["ref_date"])
    d = d[d.series_id.isin([f"{name}.{i}" for i in ids])]
    d = d.pivot(index="ref_date", columns="series_id", values="value").asfreq("MS")
    return d.rename(columns={f"{name}.{i}": new for i, new in ids.items()})


def monthly_series():
    """{column: (series by the month it describes, release group)}, over all available history."""
    inf = pd.read_csv(DATASET / "BPS-Inflation/bi_inflation_long.csv", parse_dates=["date"])
    inf = inf.pivot(index="date", columns="series", values="inflation").asfreq("MS")
    yoy = ((1 + inf / 100).rolling(12).apply(np.prod, raw=True) - 1) * 100
    out = {f"inflation_{c}_yoy": (yoy[c], "inflation") for c in ("headline", "volatile", "administered", "core")}
    out["inflation_headline_mom"] = (inf.headline, "inflation")

    fx = pd.read_csv(REPO / "UnrestRisk/data/idr_usd.csv", parse_dates=["date"]).set_index("date").idr_per_usd.asfreq("MS")
    out["rupiah_per_usd"] = (fx, "fx")
    out["rupiah_yoy"] = (100 * np.log(fx).diff(12), "fx")
    out["rupiah_chg3m"] = (100 * np.log(fx).diff(3), "fx")

    survey = _bi("bi_consumer_survey", {
        "ikk": "consumer_confidence", "ike": "current_conditions", "iek": "expectations", "ipsi": "current_income",
        "iklk": "job_availability", "durable_goods_purchase": "durable_goods",
        "expenditure_share.consumption": "share_consumption", "expenditure_share.saving": "share_saving",
        "expenditure_share.loan_instalment": "share_loan_instalment"})
    out |= {c: (survey[c], "survey") for c in survey}

    cash = _bi("bi_payment_system", {"currency_in_circulation": "v"}).v
    card = _bi("bi_card_transactions", {"atm_debit.value": "debit", "credit.value": "credit"})
    emoney = _bi("bi_emoney", {"value_purchase": "v"}).v
    out["cash_in_circulation_yoy"] = (growth(cash, 12), "payments")
    out["debit_card_value_yoy"] = (growth(card.debit, 12), "payments")
    out["credit_card_value_yoy"] = (growth(card.credit, 12), "payments")
    out["emoney_purchases_yoy"] = (growth(emoney, 12), "payments")

    fuel = pd.read_csv(DATASET / "Fuel-Prices/indonesia_fuel_prices.csv", parse_dates=["date"])
    fuel = fuel.pivot(index="date", columns="fuel_id", values="price_idr_per_litre").asfreq("MS")
    for fid, name in (("gasoline_ron90_pertalite", "pertalite"), ("gasoline_ron92_pertamax", "pertamax")):
        out[f"fuel_{name}_price"] = (fuel[fid], "fuel")
        out[f"fuel_{name}_chg3m"] = (growth(fuel[fid], 3), "fuel")

    for c, sign in EPI_PARTS.items():                       # z-scores, signed so that up = more pressure
        s, group = out[c]
        out[f"z_{c}"] = (sign * expanding_z(s.loc[RUPIAH_Z_FROM:] if group == "fx" else s), group)
    return out


def released(month, group):
    months, day = RELEASE[group]
    return month + pd.DateOffset(months=months) + pd.Timedelta(days=day - 1)


def known_on(dates, series, group):
    """The latest published value on each date, and the month it describes."""
    s = series.dropna()
    table = pd.DataFrame({"released": [released(m, group) for m in s.index], "month": s.index, "value": s.values})
    got = pd.merge_asof(pd.DataFrame({"released": dates}), table.sort_values("released"), on="released")
    too_old = (got.released - got.month).dt.days > MAX_AGE_DAYS.get(group, DEFAULT_MAX_AGE)
    return got.value.mask(too_old).values, got.month.mask(too_old).values


def food_prices(today):
    """National weekly prices of ten foods in three market types, for complete weeks, by PIHPS's date for the week."""
    records, _ = load_pihps(load_inventory())
    d = pd.DataFrame.from_records(records).drop_duplicates(["series_id", "source_date"], keep="last")
    part = d.series_id.str.split(".", expand=True)
    d["column"] = part[1] + "_" + part[2].map(FOODS)
    d = d.pivot(index="source_date", columns="column", values="raw_value").dropna(how="all")
    order = [f"{m}_{f}" for m in ("traditional", "modern", "wholesale") for f in FOODS.values()]
    d = d.loc[d.index + pd.Timedelta(days=6) <= today, order]
    d.index.name = "pihps_week"
    return d


def food_known_on(dates, prices):
    """Traditional-market price changes from complete PIHPS weeks only."""
    p = prices.drop(FOOD_WEEKS_NOT_USED, errors="ignore")[[f"traditional_{f}" for f in FOODS.values()]].dropna()
    p.columns = list(FOODS.values())
    when = p.index + pd.Timedelta(days=6)

    def at(days_back):
        left = pd.DataFrame({"t": dates - pd.Timedelta(days=days_back)})
        return pd.merge_asof(left, p.assign(t=when).reset_index(drop=True), on="t",
                             tolerance=pd.Timedelta(days=20))[p.columns]
    now, month_ago, year_ago = at(0), at(28), at(364)
    m, y = 100 * (now / month_ago - 1), 100 * (now / year_ago - 1)
    out = {"food_basket_chg4w": m.mean(axis=1, skipna=False), "food_basket_yoy": y.mean(axis=1, skipna=False)}
    out |= {f"{f}_yoy": y[f] for f in ("rice", "cooking_oil", "red_chili", "eggs")}
    return out


def controls(start, end):
    """Calendar columns for periods that run from start to end, both included."""
    def has(days):
        return [int(any(s <= d <= e for d in days)) for s, e in zip(start, end)]

    def overlap(lo, hi):
        return [max(0, (min(e, hi) - max(s, lo)).days + 1) for s, e in zip(start, end)]
    years = range(start.min().year, end.max().year + 1)
    vote_months = [(d.replace(day=1), d + pd.offsets.MonthEnd(0)) for d in NATIONAL_VOTE]
    mid = pd.DatetimeIndex(start + (end - start) / 2)
    angle = 2 * np.pi * (mid.day_of_year - 1) / 365.25
    return pd.DataFrame({
        "ramadan_days": np.sum([overlap(f - pd.Timedelta(days=30), f - pd.Timedelta(days=1)) for f in IDUL_FITRI], axis=0),
        "idul_fitri": has(IDUL_FITRI),
        "labour_day": has([pd.Timestamp(y, 5, 1) for y in years]),
        "national_election_month": (np.sum([overlap(a, b) for a, b in vote_months], axis=0) > 0).astype(int),
        "regional_election": has(REGIONAL_VOTE),
        "covid_restrictions": (np.array(overlap(*COVID)) > 0).astype(int),
        "season_sin": np.sin(angle), "season_cos": np.cos(angle)})


Z_COLUMNS = [f"z_{c}" for c in EPI_PARTS]


def weekly_table(series, prices, last_friday):
    start = pd.date_range(FIRST_WEEK, last_friday - pd.Timedelta(days=6), freq="7D")
    end = start + pd.Timedelta(days=6)
    w = pd.DataFrame({"week_start": start, "week_end": end})
    values, months = {}, {}
    for c, (s, group) in series.items():
        values[c], months[c] = known_on(end, s, group)
    w["economic_pressure_index"] = pd.DataFrame({c: values[c] for c in Z_COLUMNS}).mean(axis=1, skipna=False)
    w = pd.concat([w, pd.DataFrame(values), pd.DataFrame(food_known_on(end, prices)), controls(start, end)], axis=1)
    for name, c in (("inflation", "inflation_headline_yoy"), ("rupiah", "rupiah_per_usd"),
                    ("survey", "consumer_confidence"), ("payments", "debit_card_value_yoy")):
        w[f"month_of_{name}"] = months[c]
    return w


def monthly_table(series):
    m = pd.DataFrame({c: s for c, (s, _) in series.items()}).loc[MONTHS_FROM:]
    m.insert(0, "economic_pressure_index", m[Z_COLUMNS].mean(axis=1, skipna=False))
    m.index.name = "month"
    m = m.reset_index()
    return pd.concat([m, controls(m.month, m.month + pd.offsets.MonthEnd(0))], axis=1)


def province_table():
    d = pd.read_csv(DATASET / "BPS-Inflation/provinsi_yoy_wide.csv", parse_dates=["date"]).rename(columns={"date": "month"})
    d = d.melt("month", var_name="bps_name", value_name="inflation_yoy")
    national = d[d.bps_name == "INDONESIA"].set_index("month").inflation_yoy
    d = d[d.bps_name != "INDONESIA"].copy()
    d["province"] = d.bps_name.str.removeprefix("PROV ").map(PROVINCES)
    d["gap_to_national"] = d.inflation_yoy - d.month.map(national)
    d["known_from"] = [released(m, "inflation") for m in d.month]
    return d[["month", "known_from", "province", "bps_name", "inflation_yoy", "gap_to_national"]].sort_values(["province", "month"])


def dictionary(tables):
    """What each column is, with its first and last value and the number of blanks."""
    about = pd.read_csv(HERE / "column_notes.csv").set_index("column")
    rows = []
    for name, t in tables.items():
        key = t.columns[0]
        for c in t:
            note = about.loc["food_price" if name == "food_prices_weekly.csv" and c != key else c]
            seen = t.loc[t[c].notna(), key]
            rows.append({"file": name, "column": c, **note, "first": seen.iloc[0], "last": seen.iloc[-1], "blank_rows": int(t[c].isna().sum())})
    return pd.DataFrame(rows)


def main(today=None):
    today = pd.Timestamp(today or dt.date.today())
    last_friday = today - pd.Timedelta(days=(today.weekday() - 4) % 7)
    OUT.mkdir(exist_ok=True)
    series, prices = monthly_series(), food_prices(today)
    tables = {"indicators_weekly.csv": weekly_table(series, prices, last_friday),
              "indicators_monthly.csv": monthly_table(series),
              "inflation_by_province.csv": province_table(),
              "food_prices_weekly.csv": prices.reset_index()}
    tables["data_dictionary.csv"] = dictionary(tables)
    for name, t in tables.items():
        t.to_csv(OUT / name, index=False, date_format="%Y-%m-%d", float_format="%.6g")
        print(f"{name}: {len(t)} rows, {t.shape[1]} columns")
    return tables


if __name__ == "__main__":
    main(*sys.argv[1:2])
