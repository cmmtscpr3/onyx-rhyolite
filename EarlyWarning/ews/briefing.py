"""[Prototype] The Briefing Summary page's content: datapoints and the eight graph lists.

    cd EarlyWarning
    python -m ews.briefing                      # as of today
    python -m ews.briefing --today 2026-12-17

Two parts, written to ``EarlyWarning/data/summary/briefing.json``:

**The brief.**  Inflation and consumption, each a topline and one datapoint per
component, every datapoint the latest figure against the one before it:

* inflation -- headline, core, volatile food and administered prices, each
  year-on-year (this month's year-on-year rate against last month's), and food
  prices: every staple in each of PIHPS's three markets (traditional markets, modern
  markets, wholesale), week on week, largest rise first;
* consumption -- BI's consumer confidence index (month on month), the household
  budget shares of the consumer survey (consumption, saving and loan instalments as
  shares of income, month on month), household consumption (real growth, both
  year-on-year and quarter-on-quarter) and used-car sales (lots sold on ibid, week
  on week).

A figure that is the highest or lowest in at least five years is flagged.  The
toplines are drafted from the datapoints by rule; an AI-written topline can
replace them later.

**The graphs.**  For each theme, the series trending up, trending down and the
possible new regimes (probability above 90% only), found by the same checks as
``ews.summary`` (``ews.summary.analyse``) over the last 6 months (monthly and
weekly series: 26 weeks) or 4 quarters (quarterly); and the outliers, by the
briefing's own rule (``two_year_outlier``): the latest reading, or its change on
the period before, the highest or lowest of the last 2 years.  Inflation: the
four year-on-year rates and the staple food prices.  Consumption: BI's consumer
confidence index and real household consumption growth; used-car sales are in
the brief only, their history being too short for the checks.  Each row carries
its small chart, a third column that depends on the list (the change over the
window; the flagged level or change; the new regime's median) and the current
level.  Rows are grouped (inflation rates, then food prices) and sorted within
each group by the size of the change.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import warnings
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from . import paths
from . import summary as checks

OUT_FILE = "briefing.json"
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December")
#: A figure is a new high or low when nothing at least as high (or as low) came in this many years.
HIGH_LOW_YEARS = checks.HIGH_LOW_YEARS
#: Food prices are quoted for each of PIHPS's three markets, the national average: how each is named in a
#: datapoint ("Food prices in traditional markets"), in a series name ("Rice, traditional markets") and in an id.
FOOD_MARKETS = {
    "Traditional Market": dict(phrase="in traditional markets", label="traditional markets", key="traditional"),
    "Modern Market": dict(phrase="in modern markets", label="modern markets", key="modern"),
    "Wholesale": dict(phrase="at wholesale", label="wholesale", key="wholesale"),
}
FOOD_NAMES = {
    "Beras": "Rice", "Daging Ayam": "Chicken", "Daging Sapi": "Beef", "Telur Ayam": "Eggs",
    "Bawang Merah": "Shallots", "Bawang Putih": "Garlic", "Cabai Merah": "Red chilli",
    "Cabai Rawit": "Bird's eye chilli", "Minyak Goreng": "Cooking oil", "Gula Pasir": "Sugar",
}
#: Staples named in the plural, which take "have risen".
PLURAL = {"Shallots", "Eggs"}
INFLATION_KINDS = {
    "headline": "Headline inflation",
    "core": "Core inflation",
    "volatile": "Volatile food inflation",
    "administered": "Administered price inflation",
}
SECTIONS = {
    "up": "Indicators Trending Upwards",
    "down": "Indicators Trending Downwards",
    "outlier": "Outliers to Watch",
    "regime": "Possible New Regimes",
}
MINUS = "\u2212"


# ---------------------------------------------------------------------------
# Wording


def _month(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{MONTH_NAMES[ts.month - 1]} {ts.year}"


def _quarter(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"Q{(ts.month - 1) // 3 + 1} {ts.year}"


def _day(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts.day} {MONTH_NAMES[ts.month - 1][:3]} {ts.year}"


def _rupiah(v: float) -> str:
    return f"Rp {v:,.0f}"


def _signed(v: float, unit: str = "%", dp: int = 1) -> str:
    sign = "+" if v > 0 else MINUS if v < 0 else ""
    return f"{sign}{abs(v):,.{dp}f}{unit}"


def new_high_low(series: pd.Series, years: int = HIGH_LOW_YEARS, when=lambda ts: f"{ts:%b %Y}") -> str:
    """``"the highest since Mar 2024"``, ``"the lowest on record (since Jan 2010)"``, or ``""``.

    The latest value is a new high (low) when nothing at least as high (low) came in the last
    ``years`` years.  A series with less than that much history is never flagged.
    """
    s = series.dropna()
    if len(s) < 3 or (s.index[-1] - s.index[0]).days < years * 365:
        return ""
    latest, earlier = s.iloc[-1], s.iloc[:-1]
    for word, beyond in (("highest", earlier[earlier >= latest]), ("lowest", earlier[earlier <= latest])):
        if beyond.empty:
            return f"the {word} on record (since {when(s.index[0])})"
        if (s.index[-1] - beyond.index[-1]).days >= years * 365:
            return f"the {word} since {when(beyond.index[-1])}"
    return ""


def _with_flag(text: str, flag: str) -> str:
    return f"{text} This is {flag}." if flag else text


def _rate_point(name: str, series: pd.Series, *, when, before, unit_word: str = "rate") -> dict:
    """A rate against the one before: "<name> recorded at x% in <when>, which rose/fell from <before>'s rate of y%"."""
    s = series.dropna()
    latest, previous = float(s.iloc[-1]), float(s.iloc[-2])
    now, then = when(s.index[-1]), before(s.index[-2])
    if round(latest, 2) == round(previous, 2):
        text = f"{name} recorded at {latest:.2f}% in {now}, no change from {then}'s {unit_word}."
    else:
        verb = "an increase" if latest > previous else "a decrease"
        text = f"{name} recorded at {latest:.2f}% in {now}, {verb} from {then}'s {unit_word} of {previous:.2f}%."
    flag = new_high_low(s)
    return dict(text=_with_flag(text, flag), flag=flag, latest=latest, previous=previous, date=str(s.index[-1].date()))


# ---------------------------------------------------------------------------
# The brief


def _dashboard():
    paths.dashboard_importable()
    # data and transform need pandas only.  Not charts: it loads plotly, which the summary workflow
    # does not install (EarlyWarning/requirements.txt).
    from dashboard import data, transform  # noqa: PLC0415 - pandas only; see paths.dashboard_importable

    return None, data, transform


def inflation_rates() -> dict[str, pd.Series]:
    """Headline year-on-year as BPS publishes it (compounded from its monthly rates before 2024); the components compounded from BI's monthly rates."""
    _, data, transform = _dashboard()
    inflation = data.load_bps_inflation()
    rates = {"headline": inflation.national["yoy"].dropna().astype(float)}
    for kind in ("core", "volatile", "administered"):
        if kind in inflation.components.columns:
            monthly = inflation.components[kind].dropna().astype(float)
            rates[kind] = transform.year_on_year(monthly).dropna()
    return rates


def food_prices(market: str = "Traditional Market") -> dict[str, pd.Series]:
    """Each staple's weekly price in one PIHPS market, national average, by its English name."""
    _, data, _ = _dashboard()
    pihps = data.load_pihps()
    chosen = pihps[(pihps["market"] == market) & (pihps["level"] == 1)]
    out = {}
    for commodity, g in chosen.groupby("commodity"):
        out[FOOD_NAMES.get(commodity, commodity)] = g.set_index("week")["price"].astype(float).sort_index()
    return out


def _weekly_grid(s: pd.Series) -> pd.Series:
    """A weekly price series on one regular grid, 7 days apart, ending at its latest reading.

    PIHPS restarts its weeks on 1 January each year, so the dates drift off one weekly grid and the
    turn of the year has two columns a day or two apart (31 Dec 2025 and 1 Jan 2026).  Each date is
    moved to the nearest week on the latest week's grid, and where two land on one week the later
    reading is kept.
    """
    steps = np.round((s.index[-1] - s.index).days / 7).astype(int)
    return s.groupby(s.index[-1] - pd.to_timedelta(steps * 7, unit="D")).last().sort_index()


def _food_point(prices: dict[str, pd.Series], market: str = "Traditional Market") -> dict:
    prices = {name: s.dropna() for name, s in prices.items()}
    newest = max(s.index[-1] for s in prices.values())
    rows, unpriced = [], []
    for name, s in prices.items():
        if s.index[-1] < newest:
            # No price in the latest week: said, not counted as a rise or a fall of this week.
            unpriced.append(dict(name=name, change=None, flag="", date=str(s.index[-1].date()),
                                 text=f"{name} {'have' if name in PLURAL else 'has'} no price for this week; the latest is "
                                      f"{_rupiah(float(s.iloc[-1]))} on {_day(s.index[-1])}."))
            continue
        # The week before, about 7 days earlier, not simply the column before: see ``_weekly_grid``.
        weekly = _weekly_grid(s)
        latest, previous = float(weekly.iloc[-1]), float(weekly.iloc[-2])
        gap = (weekly.index[-1] - weekly.index[-2]).days
        then = "last week" if gap == 7 else f"{gap // 7} weeks earlier"
        change = (latest / previous - 1) * 100
        if latest == previous:
            text = f"{name} stayed at {_rupiah(latest)}, no change from {then}."
        else:
            verb = "risen" if latest > previous else "fallen"
            have = "have" if name in PLURAL else "has"
            text = f"{name} {have} {verb} by {abs(change):.1f}% to {_rupiah(latest)} from {_rupiah(previous)} {then}."
        flag = new_high_low(s)
        rows.append(dict(name=name, change=round(change, 2), text=_with_flag(text, flag), flag=flag,
                         date=str(s.index[-1].date())))
    rows.sort(key=lambda r: -r["change"])
    week = str(newest.date())
    up = sum(r["change"] > 0 for r in rows)
    down = sum(r["change"] < 0 for r in rows)
    flat = len(rows) - up - down
    moves = [f"{up} of {len(rows)} staples rose"] + ([f"{down} fell"] if down else []) + \
        ([f"{flat} {'was' if flat == 1 else 'were'} unchanged"] if flat else [])
    text = (f"Food prices {FOOD_MARKETS[market]['phrase']}, week to {_day(week)}: "
            + (", ".join(moves[:-1]) + " and " + moves[-1] if len(moves) > 1 else moves[0]) + ".")
    if unpriced:
        text += f" {len(unpriced)} had no price this week."
    return dict(text=text, flag="", subpoints=rows + unpriced, date=week, up=up, down=down, priced=len(rows))


def _consumer_confidence() -> dict | None:
    _, data, _ = _dashboard()
    series = data.load_series()
    s = series[series["series_id"] == "bi_consumer_survey.ikk"].set_index("ref_date")["value"].dropna().astype(float)
    if len(s) < 2:
        return None
    latest, previous = float(s.iloc[-1]), float(s.iloc[-2])
    now, then = _month(s.index[-1]), MONTH_NAMES[s.index[-2].month - 1]
    if latest == previous:
        text = f"BI's Consumer Confidence Index recorded at {latest:.1f} in {now}, no change from {then}."
    else:
        verb = "an increase" if latest > previous else "a decrease"
        text = f"BI's Consumer Confidence Index recorded at {latest:.1f} in {now}, {verb} from {then}'s {previous:.1f}."
    flag = new_high_low(s)
    return dict(text=_with_flag(text, flag), flag=flag, latest=latest, previous=previous, date=str(s.index[-1].date()))


#: Quarterly growth both ways: q/q against the quarter before (immediate momentum), y/y against the
#: same quarter a year earlier (the longer trend).  The value is the lag in quarters.
QUARTERLY_GROWTH = {"y/y": 4, "q/q": 1}
QUARTERLY_LABEL = {"y/y": "Year-on-year (y/y)", "q/q": "Quarter-on-quarter (q/q)"}


def quarterly_growth(series_id: str, lag: int) -> pd.Series:
    """Growth of a quarterly SEKI level over ``lag`` quarters, in percent."""
    _, data, _ = _dashboard()
    series = data.load_series()
    level = series[series["series_id"] == series_id].set_index("ref_date")["value"].dropna().astype(float).sort_index()
    return ((level / level.shift(lag) - 1) * 100).dropna()


def household_growth(lag: int = 4) -> pd.Series:
    """Real household consumption growth by quarter: y/y (lag 4) or q/q (lag 1)."""
    return quarterly_growth("bi_seki.gdp_expenditure_constant.household_consumption", lag)


def _compared_quarters(ts, measure: str) -> str:
    """'Q3 2026 vs. Q2 2026' for q/q, 'Q3 2026 vs. Q3 2025' for y/y."""
    ts = pd.Timestamp(ts)
    return f"{_quarter(ts)} vs. {_quarter(ts - pd.DateOffset(months=3 * QUARTERLY_GROWTH[measure]))}"


def _household() -> dict | None:
    growth = {measure: household_growth(lag) for measure, lag in QUARTERLY_GROWTH.items()}
    if any(len(s) < 2 for s in growth.values()):
        return None
    subpoints = []
    for measure, s in growth.items():
        latest, previous = float(s.iloc[-1]), float(s.iloc[-2])
        head = f"{QUARTERLY_LABEL[measure]}, {_compared_quarters(s.index[-1], measure)}: {_pct2(latest)}"
        if round(latest, 2) == round(previous, 2):
            text = f"{head}, no change from {_quarter(s.index[-2])}'s {measure} growth."
        else:
            verb = "an increase" if latest > previous else "a decrease"
            text = f"{head}, {verb} from {_quarter(s.index[-2])}'s {measure} growth of {_pct2(previous)}."
        flag = new_high_low(s, when=_quarter)
        subpoints.append(dict(measure=measure, text=_with_flag(text, flag), flag=flag, latest=latest, previous=previous))
    yy, qq = growth["y/y"], growth["q/q"]
    text = (f"Quarterly household consumption growth (real) in {_quarter(yy.index[-1])}: "
            f"{_pct2(yy.iloc[-1])} y/y and {_pct2(qq.iloc[-1])} q/q.")
    return dict(text=text, subpoints=subpoints, latest=float(yy.iloc[-1]), previous=float(yy.iloc[-2]),
                qq=float(qq.iloc[-1]), date=str(yy.index[-1].date()))


def budget_shares() -> dict[str, pd.Series]:
    """BI consumer survey: the shares of income spent on consumption, saved and paid in loan instalments
    (all respondents), monthly, in percent."""
    _, data, _ = _dashboard()
    series = data.load_series()
    out = {}
    for key in BUDGET_SHARES:
        v = series[series["series_id"] == f"bi_consumer_survey.expenditure_share.{key}"]
        out[key] = v.set_index("ref_date")["value"].dropna().astype(float).sort_index()
    return out


def _budget_shares() -> dict | None:
    shares = {key: s for key, s in budget_shares().items() if len(s) >= 2}
    if not shares:
        return None
    subpoints = []
    for key, s in shares.items():
        latest, previous = float(s.iloc[-1]), float(s.iloc[-2])
        now, then = _month(s.index[-1]), MONTH_NAMES[s.index[-2].month - 1]
        name = BUDGET_SHARES[key]
        if round(latest, 1) == round(previous, 1):
            text = f"{name} recorded at {latest:.1f}% in {now}, no change from {then}."
        else:
            verb = "an increase" if latest > previous else "a decrease"
            text = f"{name} recorded at {latest:.1f}% in {now}, {verb} from {then}'s {previous:.1f}%."
        flag = new_high_low(s)
        subpoints.append(dict(name=name, text=_with_flag(text, flag), flag=flag, latest=latest, previous=previous))
    first = next(iter(shares.values()))
    parts = ", ".join(f"{BUDGET_SHARE_WORDS[key]} {float(s.iloc[-1]):.1f}%" for key, s in shares.items())
    text = f"Household budget shares (share of income, all respondents) in {_month(first.index[-1])}: {parts}."
    return dict(text=text, subpoints=subpoints, date=str(first.index[-1].date()))


def used_car_weeks() -> pd.DataFrame:
    """Cars sold on ibid per auction week, weeks the scrapes covered day by day and that have ended."""
    _, data, transform = _dashboard()
    lots = data.load_lots()
    weekly = transform.weekly_lots(lots[lots["category"] == "cars"], reach_of=lots)
    last_scrape = pd.Timestamp(lots["first_seen"].max()).normalize()
    ended = weekly.index + pd.Timedelta(days=6) < last_scrape
    return weekly[weekly["complete"].astype(bool) & ended]


def _used_cars() -> dict | None:
    weeks = used_car_weeks()
    if len(weeks) < 2:
        return None
    latest, previous = int(weeks["sold"].iloc[-1]), int(weeks["sold"].iloc[-2])
    now, then = _day(weeks.index[-1]), _day(weeks.index[-2])
    if latest == previous:
        text = f"Sales of used cars on ibid recorded at {latest:,} lots sold in the week of {now}, no change from the week before."
    else:
        change = (latest / previous - 1) * 100 if previous else float("nan")
        verb = "an increase" if latest > previous else "a decrease"
        text = (f"Sales of used cars on ibid recorded at {latest:,} lots sold in the week of {now}, {verb} of "
                f"{abs(change):.0f}% from {previous:,} in the week of {then}.")
    flag = new_high_low(weeks["sold"].astype(float))
    return dict(text=_with_flag(text, flag), flag=flag, latest=latest, previous=previous, date=str(weeks.index[-1].date()))


def _direction(latest: float, previous: float, up: str, down: str, same: str) -> str:
    return up if latest > previous else down if latest < previous else same


def inflation_brief() -> dict:
    rates = inflation_rates()
    points = []
    for kind, name in INFLATION_KINDS.items():
        if kind in rates and len(rates[kind]) >= 2:
            points.append(dict(component=name, **_rate_point(
                f"{name} (year-on-year)", rates[kind], when=_month, before=lambda ts: MONTH_NAMES[ts.month - 1])))
    head = points[0]
    others = {p["component"]: p for p in points[1:]}
    foods = {}
    for market, words in FOOD_MARKETS.items():
        foods[market] = _food_point(food_prices(market), market)
        points.append(dict(component=f"Food prices ({words['label']})", **foods[market]))
    food = foods["Traditional Market"]
    topline = (
        f"Headline inflation {_direction(head['latest'], head['previous'], 'rose', 'eased', 'held')} to "
        f"{head['latest']:.2f}% year-on-year in {_month(head['date'])}"
        f" from {head['previous']:.2f}%"
        + "".join(
            f"{', with ' if i == 0 else ' and ' if i == len(others) - 1 else ', '}"
            f"{name.split(' inflation')[0].lower()} at {p['latest']:.2f}%"
            for i, (name, p) in enumerate(others.items())
        )
        + f". In the week to {_day(food['date'])}, {food['up']} of {food['priced']} staple food prices rose "
        + FOOD_MARKETS["Traditional Market"]["phrase"]
        + (f", led by {food['subpoints'][0]['name'].lower()} ({_signed(food['subpoints'][0]['change'])})"
           if food["up"] else "")
        + "".join(f"{'; ' if i == 0 else ' and '}{f['up']} of {f['priced']} {FOOD_MARKETS[m]['phrase']}"
                  for i, (m, f) in enumerate((m, f) for m, f in foods.items() if m != "Traditional Market"))
        + "."
    )
    return dict(topline=topline, points=points)


def consumption_brief() -> dict:
    points = []
    confidence = _consumer_confidence()
    shares = _budget_shares()
    household = _household()
    cars = _used_cars()
    if confidence:
        points.append(dict(component="BI Consumer Confidence Index", **confidence))
    if shares:
        points.append(dict(component="Household budget shares", **shares))
    if household:
        points.append(dict(component="Household consumption", **household))
    if cars:
        points.append(dict(component="Sales of used automobiles", **cars))
    parts = []
    if confidence:
        parts.append(f"Consumer confidence {_direction(confidence['latest'], confidence['previous'], 'rose', 'slipped', 'held')} "
                     f"to {confidence['latest']:.1f} in {_month(confidence['date'])} from {confidence['previous']:.1f}")
    if shares:
        spent = next((sub for sub in shares["subpoints"] if sub["name"] == BUDGET_SHARES["consumption"]), None)
        if spent:
            parts.append(f"the share of income households spend {_direction(spent['latest'], spent['previous'], 'rose', 'fell', 'held')} "
                         f"to {spent['latest']:.1f}% from {spent['previous']:.1f}%")
    if household:
        parts.append(f"quarterly household consumption grew {household['latest']:.2f}% y/y in {_quarter(household['date'])}, "
                     f"{_direction(household['latest'], household['previous'], 'up', 'down', 'unchanged')} from "
                     f"{household['previous']:.2f}% the quarter before, and "
                     + (f"grew {household['qq']:.2f}% q/q" if household["qq"] >= 0 else f"contracted {-household['qq']:.2f}% q/q"))
    if cars:
        parts.append(f"used-car sales on ibid {_direction(cars['latest'], cars['previous'], 'rose', 'fell', 'held')} to "
                     f"{cars['latest']:,} lots in the week of {_day(cars['date'])} from {cars['previous']:,}")
    topline = "; ".join(parts) + "." if parts else ""
    return dict(topline=topline[:1].upper() + topline[1:], points=points)


# ---------------------------------------------------------------------------
# The graphs


def _items_inflation() -> list:
    items = []
    for kind, s in inflation_rates().items():
        items.append(checks.Item(id=f"inflation.{kind}_yoy", name=f"{INFLATION_KINDS[kind]}, year-on-year",
                                 group="Inflation", freq="monthly", kind="level", unit="pp", x=s, value=s,
                                 seasonal=False))
    for market, words in FOOD_MARKETS.items():
        for name, s in food_prices(market).items():
            s = _weekly_grid(s[s > 0].dropna())
            items.append(checks.Item(id=f"food.{words['key']}.{name}", name=f"{name}, {words['label']}",
                                     group=f"Food prices, {words['label']}", freq="weekly", kind="log",
                                     unit="IDR per kg", x=np.log(s), value=s))
    return items


def _items_consumption(today: dt.date) -> list:
    """The consumption series, named as the dashboard's Consumer Survey and SEKI pages name them:

    * BI consumer survey, confidence indices -- IKK and its components, monthly levels;
    * BI consumer survey, household budget shares -- the shares of income spent on consumption, saved
      and paid in loan instalments (all respondents), monthly, in percent;
    * SEKI national accounts -- GDP and household consumption at current and at constant prices,
      quarterly, as year-on-year growth.

    Used-car sales are reported in the brief only: the ibid history is too short for the checks."""
    _, data, _ = _dashboard()
    from dashboard import catalogue  # noqa: PLC0415 - plain dataclasses

    series = data.load_series()

    def values(series_id: str) -> pd.Series:
        v = series[series["series_id"] == series_id].set_index("ref_date")["value"].dropna().astype(float)
        return v.sort_index()

    items = []
    confidence = catalogue.CONSUMER_SURVEY[0]
    for series_id in confidence.series:
        v = values(series_id)
        if len(v):
            # The survey was not published for Apr-Jul 2020: filled on a straight line so the grid is regular.
            v = v.asfreq("MS").interpolate(limit_area="inside")
            items.append(checks.Item(id=series_id, name=confidence.labels[series_id], group="Confidence indices",
                                     freq="monthly", kind="level", unit="pts", x=v, value=v))
    for key, name in BUDGET_SHARES.items():
        v = values(f"bi_consumer_survey.expenditure_share.{key}")
        if len(v):
            v = v.asfreq("MS").interpolate(limit_area="inside")
            items.append(checks.Item(id=f"bi_consumer_survey.expenditure_share.{key}", name=name,
                                     group="Household budget shares", freq="monthly", kind="level", unit="pp",
                                     x=v, value=v))
    for prices in ("constant", "current"):
        for key in ("gdp", "household_consumption"):
            for measure, lag in QUARTERLY_GROWTH.items():
                # Quarterly figures, not annual GDP growth: q/q against the quarter before, y/y against
                # the same quarter a year earlier.
                growth = quarterly_growth(f"bi_seki.gdp_expenditure_{prices}.{key}", lag)
                if len(growth):
                    label = "GDP" if key == "gdp" else catalogue.GDP_LABELS[key].lower()
                    items.append(checks.Item(
                        id=f"bi_seki.{prices}.{key}.{measure}", name=f"Quarterly {label} growth, {prices} prices ({measure})",
                        group="SEKI national accounts", freq="quarterly", kind="level", unit="pp", x=growth, value=growth,
                        seasonal=measure != "y/y"))
    return items


def _pct2(v: float) -> str:
    """'5.04%', and '−0.57%' with a true minus sign, as the other figures on the page."""
    return f"{v:.2f}%".replace("-", "\u2212")


def _value(v: float, unit: str) -> str:
    if unit == "pp":
        return _pct2(v)
    if unit == "IDR per kg":
        return _rupiah(v)
    if unit == "pts":
        return f"{v:,.1f}"
    return f"{checks._num(v)} {unit}"


def _change(v: float, unit: str) -> str:
    """A change: in percentage points for a rate, in percent otherwise."""
    return _signed(v, " pp", 2) if unit == "pp" else _signed(v)


def _on(ts, freq: str) -> str:
    """'on 17 Sep 2026' for a weekly date, 'in May 2026' for a month."""
    return f"on {checks._as_of(ts, freq)}" if freq == "weekly" else f"in {checks._as_of(ts, freq)}"


def _moved(change: float, start: float, then: str, unit: str, rate: bool = True) -> str:
    """'The indicator increased by 2.3% from Rp 19,650 on 17 Sep 2026.'"""
    if change == 0:
        return f"The indicator is unchanged from {_value(start, unit)} {then}."
    size = _change(abs(change), unit if rate else "%").lstrip("+")
    return f"The indicator {'increased' if change > 0 else 'decreased'} by {size} from {_value(start, unit)} {then}."


def _year_ago(value: pd.Series, item) -> tuple[float, pd.Timestamp | None]:
    """The reading a year before the latest: the same month, or 52 weeks back."""
    at = value.index[-1] - (pd.DateOffset(years=1) if item.freq == "monthly" else pd.Timedelta(weeks=52))
    if at in value.index and pd.notna(value[at]):
        return float(value[at]), at
    return float("nan"), None


def _year_change(value: pd.Series, item) -> float | None:
    ago, at = _year_ago(value, item)
    if at is None or not ago:
        return None
    latest = float(value.iloc[-1])
    return latest - ago if item.unit == "pp" else (latest / ago - 1) * 100


def _bold(text: str) -> str:
    """Marked for bold on the page: '**last 6 months**'."""
    return f"**{text}**"


#: The span an outlier is judged over: the latest reading and its change against the last 2 years.
OUTLIER_YEARS = 2


def _period_change(value: pd.Series, item) -> pd.Series:
    """The change on the period before, as the page quotes it: points for a rate (pp), per cent otherwise.
    On the regular date grid, so a missing reading leaves a gap rather than a change over two periods."""
    v = value.dropna().asfreq(checks.SETTINGS[item.freq].grid)
    return (v.diff() if item.unit == "pp" else v.pct_change() * 100).dropna()


def _last_two_years(series: pd.Series) -> pd.Series:
    """The readings of the last ``OUTLIER_YEARS`` years, the latest included."""
    s = series.dropna()
    return s[s.index > s.index[-1] - pd.DateOffset(years=OUTLIER_YEARS)]


def two_year_outlier(item) -> dict | None:
    """Whether the latest reading is the highest or lowest of the last 2 years, and whether its change on
    the period before is the highest or lowest change of the last 2 years.  A tie with an earlier reading
    is not a new high or low.  A series with less than 2 years on file is not judged."""
    value = item.value.astype(float).dropna()
    if value.index[0] > value.index[-1] - pd.DateOffset(years=OUTLIER_YEARS):
        return None
    found = {}
    for what, series in (("level", value), ("change", _period_change(value, item))):
        window = _last_two_years(series)
        latest, earlier = window.iloc[-1], window.iloc[:-1]
        if len(earlier) < 2:
            continue
        if latest > earlier.max():
            found[what] = "highest"
        elif latest < earlier.min():
            found[what] = "lowest"
    if not found:
        return None
    return dict(level=found.get("level"), change=found.get("change"),
                latest_change=float(_period_change(value, item).iloc[-1]))


def _graph_row(a, section: str) -> dict | None:
    item = a.item
    s = SETTINGS[item.freq]
    value = item.value.astype(float)
    latest = float(value.iloc[-1])
    window = _window(item.freq)
    measure = item.id.rsplit(".", 1)[-1]
    when = checks._as_of(value.index[-1], item.freq)
    chart = checks._chart(value, s.trend + 1, s)
    mark = 0
    if section in ("up", "down"):
        start = float(value.iloc[-s.trend - 1])
        then = _on(value.index[-s.trend - 1], item.freq)
        third = latest - start if item.unit == "pp" else (latest / start - 1) * 100
        third_text = _change(third, item.unit)
        third_note = f"from {_value(start, item.unit)} {then}"
        word = "upward" if section == "up" else "downward"
        descriptor = f"Trending {word} over the {_bold('last ' + window)}. " + _moved(third, start, then, item.unit)
        rank = abs(third)
        tags = (["newly trending"] if a.trend["new"] else []) + (["against long-run trend"] if a.trend["against_long_run"] else [])
    elif section == "outlier":
        o = a.outlier
        # The chart is the 2 years the reading and its change were judged over.
        window = f"{OUTLIER_YEARS} years"
        chart = _last_two_years(value).asfreq(s.grid)
        span = _bold(f"last {OUTLIER_YEARS} years")
        change = o["latest_change"]
        change_text = _change(change, item.unit)
        found, tags = [], []
        if o["level"]:
            found.append(f"the {o['level']} {'rate' if item.unit == 'pp' else 'level'}")
            tags.append(f"{o['level']} in {OUTLIER_YEARS} years")
        if o["change"]:
            found.append(f"the {o['change']} {s.period}ly change ({change_text})")
            tags.append(f"{o['change']} {s.period}ly change in {OUTLIER_YEARS} years")
        descriptor = f"Outlier: {' and '.join(found)} in the {span}."
        if o["change"]:
            third, third_text, third_note = change, change_text, f"change on the previous {s.period}"
            mark = len(chart) - 2
        else:
            third, third_text, third_note = latest, _value(latest, item.unit), "current level"
            mark = len(chart) - 1
        rank = abs(change)
    else:
        r = a.regime
        since = value[value.index >= r["start"]]
        before = value[value.index < r["start"]].iloc[-r["periods"]:]
        third = float(since.median())
        third_text = _value(third, item.unit)
        third_note = f"median since {checks._as_of(r['start'], item.freq)}"
        descriptor = (f"Possible new regime {_bold('since ' + checks._as_of(r['start'], item.freq))}: "
                      f"median {_value(third, item.unit)} since then")
        rank = 0.0
        if len(before):
            was = float(before.median())
            shift = third - was if item.unit == "pp" else (third / was - 1) * 100
            third_note += f", against {_value(was, item.unit)} before"
            descriptor += (f", {'up' if shift > 0 else 'down'} {_change(abs(shift), item.unit).lstrip('+')} from "
                           f"a median of {_value(was, item.unit)} over the same span before.")
            rank = abs(shift)
        else:
            descriptor += "."
        tags = []
        mark = int(chart.index.get_indexer([pd.Timestamp(r["start"])])[0])
    return dict(
        section=section, series_id=item.id, series=item.name, group=item.group, period=s.period, window=window,
        current=f"{when} {_value(latest, item.unit)}", current_value=_value(latest, item.unit),
        # 'Q3 2026 11.23%. Trending upward over the last 4 quarters. ...', the reading's date, its level and
        # the span compared over in bold (**...**, drawn by the dashboard page).
        descriptor=f"{_bold(when)} {_bold(_value(latest, item.unit))}. {descriptor}", tags=tags,
        third=round(float(third), 4), third_text=third_text, third_note=third_note, rank=round(float(rank), 4),
        spark=";".join("" if pd.isna(v) else f"{v:.6g}" for v in chart), spark_end=str(chart.index[-1].date()),
        spark_mark=mark, spark_unit=item.unit, spark_what="level",
    )


def _level_moved(a) -> bool:
    """A new regime only if the median since its start differs from the median over the same span before."""
    value = a.item.value.astype(float)
    r = a.regime
    since = value[value.index >= r["start"]]
    before = value[value.index < r["start"]].iloc[-r["periods"]:]
    return not len(before) or not np.isclose(since.median(), before.median())


#: The windows of the graphs: 6 months for weekly series as for monthly ones, and 4 quarters (the statistics
#: page keeps 12 weeks and 8 quarters).  Year-on-year rates are
#: tested as published; the other series are seasonally adjusted first.
SETTINGS = {freq: replace(s, trend={"weekly": 26, "quarterly": 4}.get(freq, s.trend))
            for freq, s in checks.SETTINGS.items()}
WINDOWS = {"monthly": "6 months", "weekly": "6 months", "quarterly": "4 quarters"}


def _window(freq: str) -> str:
    s = SETTINGS[freq]
    return WINDOWS.get(freq, f"{s.trend} {s.period}s")


#: The order the groups of series take within each graph list.
GROUP_ORDER = ["Inflation", *(f"Food prices, {m['label']}" for m in FOOD_MARKETS.values()),
               "Confidence indices", "Household budget shares", "SEKI national accounts"]
#: The household budget shares analysed: all respondents, by what the income goes to.
BUDGET_SHARES = {"consumption": "Consumption share of income", "saving": "Saving share of income",
                 "loan_instalment": "Loan instalment share of income"}
BUDGET_SHARE_WORDS = {"consumption": "consumption", "saving": "saving", "loan_instalment": "loan instalments"}
#: A possible new regime is listed only when its probability is above this.
REGIME_PROBABILITY = 0.90


def _group_rank(group: str) -> int:
    return GROUP_ORDER.index(group) if group in GROUP_ORDER else len(GROUP_ORDER)


def graphs(items: list) -> dict[str, list[dict]]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        analyses = [checks.analyse(item, SETTINGS[item.freq]) for item in items]
    lists: dict[str, list] = {section: [] for section in SECTIONS}
    for a in analyses:
        # Outliers by the briefing's own rule (``two_year_outlier``), not ``ews.summary``'s.
        a.outlier = two_year_outlier(a.item)
        if a.trend:
            lists[a.trend["side"]].append(_graph_row(a, a.trend["side"]))
        if a.outlier:
            lists["outlier"].append(_graph_row(a, "outlier"))
        if a.regime and a.regime["probability"] > REGIME_PROBABILITY and _level_moved(a):
            lists["regime"].append(_graph_row(a, "regime"))
    for rows in lists.values():
        # Like series together (inflation rates, then food prices; the consumer survey, then payments),
        # and within each group the biggest change first.
        rows.sort(key=lambda r: (_group_rank(r["group"]), -r["rank"], r["series_id"]))
    # The series checked, for a list that comes out empty, and the chart window of each frequency.
    lists["checked"] = [dict(series=a.item.name, group=a.item.group,
                             window=_window(a.item.freq))
                        for a in sorted(analyses, key=lambda a: (_group_rank(a.item.group), a.item.name))]
    return lists


def build(today: dt.date) -> dict:
    return dict(
        updated=str(today),
        inflation=inflation_brief(),
        consumption=consumption_brief(),
        graphs=dict(inflation=graphs(_items_inflation()), consumption=graphs(_items_consumption(today))),
    )


def _clean(obj):
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, np.integer)):
        return _clean(obj.item())
    return obj


def write(briefing: dict, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / OUT_FILE
    path.write_text(json.dumps(_clean(briefing), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today())
    parser.add_argument("--out", type=Path, default=paths.SUMMARY_OUT)
    args = parser.parse_args(argv)
    briefing = build(args.today)
    path = write(briefing, args.out)
    for theme, lists in briefing["graphs"].items():
        print(f"{theme}: " + ", ".join(f"{k} {len(v)}" for k, v in lists.items()))
    print(f"Written: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
