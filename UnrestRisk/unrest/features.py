"""Step 4. Build what an analyst could have known at the end of each month, and the outcome of the month after.

Rows are forecast origins t (month end). Every economic series is moved back by its publication lag, so the value on
row t is the latest one published by the end of month t.
"""
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent.parent
DATASET = HERE.parent / "Dataset"
START, END = "2015-03-01", "2026-11-01"

# months between the period a figure describes and the month end at which it is available
LAG = {"inflation": 1, "survey": 1, "fx": 0, "spip": 2}
EPI_PARTS = {"headline_yoy": 1, "volatile_yoy": 1, "administered_yoy": 1, "fx_yoy": 1, "ikk": -1}   # sign: up is worse
IDUL_FITRI = pd.to_datetime(["2015-07-17", "2016-07-06", "2017-06-25", "2018-06-15", "2019-06-05", "2020-05-24",
                             "2021-05-13", "2022-05-02", "2023-04-22", "2024-04-10", "2025-03-31", "2026-03-20", "2027-03-10"])
ELECTIONS = pd.to_datetime(["2019-04-01", "2024-02-01"])
COVID = pd.to_datetime(["2020-04-01", "2020-05-01", "2020-06-01"])

ECON = ["epi", "epi_chg3", "headline_yoy", "volatile_yoy", "administered_yoy", "core_yoy", "headline_chg3", "ikk",
        "ikk_chg3", "jobs", "loan_share", "fx_yoy", "fx_chg3", "cash_yoy", "debit_yoy"]
HISTORY = ["log_rate", "log_rate_3m", "gap_to_threshold", "log_other", "elevated_now"]
CALENDAR = ["sin1", "cos1", "may", "ramadan_days"]


def _long(name, ids):
    d = pd.read_csv(DATASET / "Consumption" / f"{name}.csv", parse_dates=["ref_date"])
    d = d[d.series_id.isin(ids)].pivot(index="ref_date", columns="series_id", values="value").rename(columns=ids)
    return d.asfreq("MS")


def economic_by_reference_month():
    """Economic series on the month they describe, before any publication lag. {name: (series, lag group)}."""
    inf = pd.read_csv(DATASET / "BPS-Inflation/bi_inflation_long.csv", parse_dates=["date"])
    inf = inf.pivot(index="date", columns="series", values="inflation").asfreq("MS")
    yoy = ((1 + inf / 100).rolling(12).apply(np.prod, raw=True) - 1) * 100
    out = {f"{c}_yoy": (yoy[c], "inflation") for c in ("headline", "core", "volatile", "administered")}
    sv = _long("bi_consumer_survey", {"bi_consumer_survey.ikk": "ikk", "bi_consumer_survey.iklk": "jobs",
                                      "bi_consumer_survey.expenditure_share.loan_instalment": "loan_share"})
    for c in sv:
        out[c] = (sv[c], "survey")
    fx = pd.read_csv(HERE / "data/idr_usd.csv", parse_dates=["date"]).set_index("date").idr_per_usd.asfreq("MS")
    out["fx_yoy"] = (100 * np.log(fx).diff(12), "fx")
    out["fx_chg3"] = (100 * np.log(fx).diff(3), "fx")
    cash = _long("bi_payment_system", {"bi_payment_system.currency_in_circulation": "cash"}).cash
    out["cash_yoy"] = (100 * np.log(cash).diff(12), "spip")
    deb = _long("bi_card_transactions", {"bi_card_transactions.atm_debit.value": "debit"}).debit
    out["debit_yoy"] = (100 * np.log(deb / deb.index.days_in_month).diff(12), "spip")
    return out


def expanding_z(s, min_periods=36):
    """z-score with the mean and spread of the past only."""
    return (s - s.expanding(min_periods).mean()) / s.expanding(min_periods).std()


def economic_as_known(series=None):
    """The economic block on forecast origins: published values only, gaps filled with the last published value."""
    series = series or economic_by_reference_month()
    idx = pd.date_range("2010-01-01", END, freq="MS")
    X = pd.DataFrame({k: s.shift(LAG[g], freq="MS").reindex(idx).ffill(limit=6) for k, (s, g) in series.items()})
    Z = pd.DataFrame({k: sign * expanding_z(X[k]) for k, sign in EPI_PARTS.items()})
    X["epi"] = Z.mean(axis=1, skipna=False)
    for c in ("epi", "headline_yoy", "ikk"):
        X[{"headline_yoy": "headline_chg3"}.get(c, f"{c}_chg3")] = X[c].diff(3)
    return X, Z


def unrest_monthly(panel=False):
    d = pd.read_csv(HERE / "data/unrest_daily.csv", parse_dates=["date"]).set_index("date")
    m = d.resample("MS").sum()
    sfx = "_panel" if panel else ""
    out = pd.DataFrame({"articles": m["articles" + sfx], "econ": m["econ" + sfx], "other": m["other" + sfx],
                        "cameo14": m.cameo14_all, "files": m.files})
    out = out.loc[START:END]
    out["rate"] = 1e4 * out.econ / out.articles
    out["rate_other"] = 1e4 * out.other / out.articles
    return out


def threshold(rate, q=0.75, window=24):
    """What counts as elevated next month, from the trailing window that ends this month."""
    return rate.rolling(window, min_periods=12).quantile(q)


def design(q=0.75, window=24, panel=False, unrest=None, series=None):
    """One row per forecast origin: features known at the end of month t, and y for month t+1 (NaN if not yet seen)."""
    u = unrest if unrest is not None else unrest_monthly(panel)
    E, _ = economic_as_known(series)
    F = E.reindex(u.index).copy()
    thr = threshold(u.rate, q, window)
    F["log_rate"] = np.log(u.rate + 1)
    F["log_rate_3m"] = F.log_rate.rolling(3).mean()
    F["gap_to_threshold"] = F.log_rate - np.log(thr + 1)
    F["log_other"] = np.log(u.rate_other + 1)
    F["elevated_now"] = (u.rate > thr.shift(1)).where(thr.shift(1).notna()).astype(float)
    target = F.index + pd.offsets.MonthBegin(1)
    F["sin1"], F["cos1"] = np.sin(2 * np.pi * target.month / 12), np.cos(2 * np.pi * target.month / 12)
    F["may"] = (target.month == 5).astype(float)
    F["ramadan_days"] = [sum(((f - pd.Timedelta(days=k)).to_period("M") == t.to_period("M"))
                             for f in IDUL_FITRI for k in range(-5, 31)) for t in target]
    F["target_month"] = target
    nxt = u.rate.shift(-1)
    F["threshold"], F["next_rate"] = thr, nxt
    F["y"] = (nxt > thr).where(nxt.notna() & thr.notna()).astype(float)
    return F
