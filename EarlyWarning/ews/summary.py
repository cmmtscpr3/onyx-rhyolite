"""The update statistics behind the dashboard's "[Prototype] AI summary and update statistics" page.

    cd EarlyWarning
    python -m ews.summary                      # as of today
    python -m ews.summary --today 2026-12-10   # as of a given date
    python -m ews.summary --out /tmp/summary   # write somewhere else

For every series it runs three checks and lists the series that stand out,
separately for the monthly and the weekly series:

1. **Trending up / down.**  Mann-Kendall (Hamed-Rao) on the seasonally
   adjusted series over the last 6 months or 12 weeks.  A series is listed
   only when the published figure moved the same way over that window.
2. **Possible new regimes.**  After the latest reading, how likely is it that
   the series is in a regime that began in the last 12 months or 26 weeks,
   against the old one continuing?  The probability is read off the Bayesian
   online changepoint detector; a series is listed at 20% or more.  PELT is
   run alongside, for the audit files.
3. **Outliers.**  The latest change against the series' own changes over the
   past two years (3 robust standard deviations), and whether the latest
   reading is the highest or lowest in at least five years.

Series: the 54 of the Phase 1 pipeline (monthly BI payment series and weekly
PIHPS prices, in logs, flows per day), plus 12 consumer-survey series and 4
inflation series read through the dashboard's loaders and analysed on their
published level.

Writes to ``EarlyWarning/data/summary/`` (``Dataset/`` is only read):

* ``flags.csv``           -- the listed series, one row each, as the page shows them: the latest
                             reading's date and value, its change from the reading before, the
                             chart and percentage change over the last 6 months or 12 weeks (the
                             same two columns in every list), and the line that says why the
                             series is listed
* ``coverage.csv``        -- series checked and the windows used, per frequency
* ``series_outputs.csv``  -- one row per series: every number the checks produced
* ``changepoints.csv``    -- every confirmed regime start either detector finds
* ``volatile_food_yoy.csv`` -- volatile food inflation month by month: BI's month-on-month rate and
                             the year-on-year rate compounded from it, as the dashboard draws it
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import detectors, paths
from .findings import ValidationStop

# ---------------------------------------------------------------------------
# Settings


@dataclass(frozen=True)
class Settings:
    """Windows for one frequency, in periods."""

    period: str            # "month" or "week", for the page's wording
    stl_period: int        # seasonal period for STL
    trend: int             # trend window: this many periods of change, so one more reading
    regime: int            # a regime is "new" if it began within this many periods
    history: int | None    # outlier check: the changes of this many past periods (None: the whole history)
    grid: str              # pandas frequency of the regular date grid


SETTINGS = {
    "monthly": Settings(period="month", stl_period=12, trend=6, regime=12, history=24, grid="MS"),
    "weekly": Settings(period="week", stl_period=52, trend=12, regime=26, history=104, grid="7D"),
    # Household consumption (SEKI GDP by expenditure): two years of quarters for a trend.
    "quarterly": Settings(period="quarter", stl_period=4, trend=8, regime=8, history=20, grid="QS"),
}
#: Regimes read off the run-length probabilities: a start within 2 periods counts as the same start.
BOCD_TOL, BOCD_THRESHOLD, BOCD_HOLD = 2, 0.5, 8
#: List a series when the probability of a new regime is at least this.
POSSIBLE_REGIME = 0.20
#: Latest change at least this many robust standard deviations from the median: a sharp move.
SHARP_MOVE_SD = 3.0
#: No reading as high / as low for at least this many years: a high / low.
HIGH_LOW_YEARS = 5
#: A high / low is not judged on fewer readings than this.
MIN_READINGS_HIGH_LOW = 36

NG, PELT = "Bayesian changepoint (Normal-Gamma)", "PELT"
SECTIONS = ("up", "down", "regime", "outlier")
MINUS = "−"
ARROW = "→"

# ---------------------------------------------------------------------------
# Series

GOODS = {
    "01_beras": "Rice", "02_daging_ayam": "Chicken", "03_daging_sapi": "Beef", "04_telur_ayam": "Eggs",
    "05_bawang_merah": "Shallots", "06_bawang_putih": "Garlic", "07_cabai_merah": "Red chilli",
    "08_cabai_rawit": "Bird's eye chilli", "09_minyak_goreng": "Cooking oil", "10_gula_pasir": "Sugar",
}
MARKETS = {"traditional": "traditional markets", "modern": "modern markets", "wholesale": "wholesale"}
PAYMENTS = {
    "bi_card_transactions.atm_debit.cards": "ATM/debit cards in issue",
    "bi_card_transactions.atm_debit.value": "ATM/debit transaction value",
    "bi_card_transactions.atm_debit.volume": "ATM/debit transaction volume",
    "bi_card_transactions.credit.cards": "Credit cards in issue",
    "bi_card_transactions.credit.value": "Credit card transaction value",
    "bi_card_transactions.credit.volume": "Credit card transaction volume",
    "bi_emoney.float_funds": "E-money float",
    "bi_emoney.float_funds_bank": "E-money float, bank issuers",
    "bi_emoney.float_funds_nonbank": "E-money float, non-bank issuers",
    "bi_emoney.instruments": "E-money instruments",
    "bi_emoney.instruments_chip": "E-money instruments, chip-based",
    "bi_emoney.instruments_server": "E-money instruments, server-based",
    "bi_emoney.value": "E-money transaction value",
    "bi_emoney.value_purchase": "E-money purchase value",
    "bi_emoney.value_topup": "E-money top-up value",
    "bi_emoney.volume": "E-money transaction volume",
    "bi_emoney.volume_purchase": "E-money purchase volume",
    "bi_emoney.volume_topup": "E-money top-up volume",
    "bi_payment_system.currency_in_circulation": "Currency in circulation",
    "bi_payment_system.demand_deposits_rupiah": "Rupiah demand deposits",
    "bi_payment_system.emoney_instruments_outstanding": "E-money instruments outstanding (payment statistics)",
    "bi_payment_system.narrow_money": "Narrow money (M1)",
    "bi_payment_system.rtgs.value": "RTGS value",
    "bi_payment_system.rtgs.volume": "RTGS volume",
}
#: Consumer-survey series still published, by their id under ``bi_consumer_survey.``.
SURVEY = {
    "ikk": "Consumer confidence (IKK)",
    "ike": "Current economic conditions (IKE)",
    "iek": "Consumer expectations (IEK)",
    "ipsi": "Current income index",
    "iklk": "Job availability index",
    "durable_goods_purchase": "Durable goods purchases",
    "ieku": "Business activity expectations",
    "ieklk": "Job availability expectations",
    "iep": "Income expectations",
    "expenditure_share.consumption": "Share of income spent",
    "expenditure_share.saving": "Share of income saved",
    "expenditure_share.loan_instalment": "Share of income on loan instalments",
}
#: Bank Indonesia's inflation components, month-on-month: already changes, so not trend-tested.
COMPONENTS = {
    "core": "Core inflation, m-to-m",
    "volatile": "Volatile food inflation, m-to-m",
    "administered": "Administered prices inflation, m-to-m",
}


@dataclass
class Item:
    """One series as the checks see it.

    ``x`` is what the checks run on and ``value`` the published figure the
    page quotes.  ``kind`` says how they relate: ``log`` (``x = ln(value)``,
    per day for flows), ``level`` (``x = value``) or ``rate`` (``x = value``,
    already a period-to-period change).  ``seasonal`` is False for a year-on-year rate: comparing a
    period with the same one a year earlier has already taken the season out, and adjusting it again
    invents a pattern.
    """

    id: str
    name: str
    group: str
    freq: str
    kind: str
    unit: str
    x: pd.Series
    value: pd.Series
    seasonal: bool = True


def series_name(series_id: str) -> str:
    parts = series_id.split(".")
    if parts[0] == "pihps" and len(parts) == 3:
        return f"{GOODS.get(parts[2], parts[2])}, {MARKETS.get(parts[1], parts[1])}"
    return PAYMENTS.get(series_id, series_id.replace("_", " ").replace(".", " "))


def items_from_observations(observations: pd.DataFrame) -> list[Item]:
    """The Phase 1 series: ``x`` and ``value`` as the pipeline wrote them, missing periods dropped."""
    items = []
    obs = observations.copy()
    obs["ref_date"] = pd.to_datetime(obs["ref_date"])
    for series_id, g in obs.groupby("series_id", sort=True):
        g = g.sort_values("ref_date").dropna(subset=["x"]).set_index("ref_date")
        if g.empty:
            continue
        items.append(Item(
            id=series_id, name=series_name(series_id), group="Food prices" if series_id.startswith("pihps") else "Payments",
            freq=g["frequency"].iloc[0], kind="log", unit=g["unit"].iloc[0],
            x=g["x"].astype(float), value=g["value"].astype(float),
        ))
    return items


def extra_items() -> list[Item]:
    """The consumer survey and the inflation rates, through the dashboard's loaders."""
    paths.dashboard_importable()
    from dashboard import data  # noqa: PLC0415 - pandas only; see paths.dashboard_importable

    items = []
    series = data.load_series()
    for key, name in SURVEY.items():
        v = series[series["series_id"] == f"bi_consumer_survey.{key}"].set_index("ref_date")["value"].dropna()
        if v.empty:
            continue
        # The survey was not published for Apr-Jul 2020: filled on a straight line so the grid is regular.
        v = v.asfreq("MS").interpolate(limit_area="inside").astype(float)
        items.append(Item(id=f"survey.{key}", name=name, group="Consumer survey", freq="monthly", kind="level",
                          unit="pp" if "share" in key else "pts", x=v, value=v))
    inflation = data.load_bps_inflation()
    if "yoy" in inflation.national.columns:
        v = inflation.national["yoy"].dropna().astype(float)
        if not v.empty:
            items.append(Item(id="inflation.yoy", name="Headline inflation, year-on-year", group="Inflation",
                              freq="monthly", kind="level", unit="pp", x=v, value=v, seasonal=False))
    for column, name in COMPONENTS.items():
        if column in inflation.components.columns:
            v = inflation.components[column].dropna().astype(float)
            if not v.empty:
                items.append(Item(id=f"inflation.{column}", name=name, group="Inflation", freq="monthly", kind="rate",
                                  unit="pp", x=v, value=v))
    return items


# ---------------------------------------------------------------------------
# The three checks


def _day(ts) -> str:
    return str(pd.Timestamp(ts).date())


@dataclass
class Analysis:
    """Everything the checks found for one series."""

    item: Item
    row: dict                                  # one row of series_outputs.csv
    trend: dict | None = None                  # set when the series is listed as trending
    left_out: bool = False                     # a trend was found but the published figure disagrees
    regime: dict | None = None                 # set when a new regime is possible
    outlier: dict | None = None                # set on a sharp move or a high / low
    changepoints: list[dict] = field(default_factory=list)


def _mann_kendall(values):
    import pymannkendall as mk

    return mk.hamed_rao_modification_test(values)


def _seasonally_adjusted(x: pd.Series, s: Settings) -> pd.Series:
    """``x`` less its STL seasonal.  STL needs an unbroken series, so a missing period is filled on a
    straight line for the seasonal estimate only and taken out again."""
    from statsmodels.tsa.seasonal import STL

    filled = x.asfreq(s.grid).interpolate(limit_area="inside")
    return (filled - STL(filled, period=s.stl_period, robust=True).fit().seasonal).reindex(x.index)


def analyse(item: Item, settings: Settings | None = None) -> Analysis:
    """The checks on one series.  ``settings`` replaces the frequency's ``SETTINGS`` (the briefing's windows)."""
    s = settings or SETTINGS[item.freq]
    x, val, kind = item.x.astype(float), item.value.astype(float), item.kind
    n = len(x)
    result = Analysis(item=item, row=dict(
        series_id=item.id, name=item.name, group=item.group, frequency=item.freq, scale=kind, unit=item.unit,
        first_reading=_day(x.index[0]), latest_reading=_day(x.index[-1]), readings=n, latest_value=float(val.iloc[-1]),
    ))
    row = result.row

    # ---- 1  trend ---------------------------------------------------------------------------
    w = s.trend
    if kind == "rate":
        row.update(trend_result="not tested (already a monthly change)")
    else:
        adjusted = _seasonally_adjusted(x, s) if item.seasonal else x
        now = _mann_kendall(adjusted.iloc[-(w + 1):])            # the last w + 1 readings
        before = _mann_kendall(adjusted.iloc[-(w + 2):-1])       # the same test one period earlier
        long_run = _mann_kendall(adjusted)                       # the whole history
        sen_total = now.slope * w                                # Sen slope per period x w periods
        v0, v1 = float(val.iloc[-w - 1]), float(val.iloc[-1])
        actual = (v1 / v0 - 1) * 100 if v0 > 0 else float("nan")  # change in the published figure
        if now.trend == "no trend":
            listed, note = "", "no trend at the 5% level"
        elif not v0 > 0:
            listed, note = "", "trend found, not listed: starting value is not positive"
        elif round(actual, 1) == 0:
            listed, note = "", "trend found, not listed: actual change rounds to 0.0%"
        elif (actual > 0) != (now.trend == "increasing"):
            listed, note = "", "trend found, not listed: actual change points the other way"
        else:
            listed, note = ("up" if now.trend == "increasing" else "down"), "listed"
        row.update(
            trend_readings=w + 1, trend_result=now.trend, trend_p=float(now.p), trend_tau=float(now.Tau),
            sen_slope_per_period=float(now.slope),
            sa_change_over_window=float(np.expm1(sen_total) * 100) if kind == "log" else float(sen_total),
            sa_change_unit="%" if kind == "log" else item.unit,
            window_start_value=v0, window_end_value=v1, actual_change_pct=actual,
            trend_one_period_earlier=before.trend, long_run_trend=long_run.trend, long_run_p=float(long_run.p),
            trend_listed=listed, trend_note=note,
        )
        result.left_out = now.trend != "no trend" and not listed
        if listed:
            result.trend = dict(
                side=listed, actual=actual, from_value=v0, new=bool(before.trend != now.trend),
                against_long_run=bool(long_run.trend not in (now.trend, "no trend")),
            )

    # ---- 2  regimes: the notebook's two detectors, the same input for both -----------------
    floor = 0.01 if kind == "log" else 0.0001
    filtered, replaced = detectors.hampel_filter(x.to_numpy(), **detectors.HAMPEL_SETTINGS[item.freq], floor=floor)[:2]
    R, _, _ = detectors.bocd(
        detectors.scaled_changes(filtered, floor), detectors.NormalGamma(**detectors.NG_PRIOR), detectors.HAZARD[item.freq]
    )
    starts = {
        NG: [r["first"] for r in detectors.regimes_from_posterior(R, tol=BOCD_TOL, threshold=BOCD_THRESHOLD, hold=BOCD_HOLD) if r["first"]],
        PELT: detectors.pelt_starts(filtered, min_size=detectors.PELT_MIN_SIZE[item.freq]),
    }
    first_recent = n - s.regime
    for detector, found in starts.items():
        result.changepoints += [
            dict(series_id=item.id, name=item.name, frequency=item.freq, detector=detector, start=_day(x.index[i]),
                 value_at_start=float(val.iloc[i]), in_recent_window=bool(i >= first_recent))
            for i in found
        ]
    row.update(
        hampel_points_replaced=int(np.sum(replaced)),
        ng_starts_all=len(starts[NG]), ng_latest_start=_day(x.index[starts[NG][-1]]) if starts[NG] else "",
        ng_starts_recent="; ".join(_day(x.index[i]) for i in starts[NG] if i >= first_recent),
        pelt_starts_all=len(starts[PELT]), pelt_latest_start=_day(x.index[starts[PELT][-1]]) if starts[PELT] else "",
        pelt_starts_recent="; ".join(_day(x.index[i]) for i in starts[PELT] if i >= first_recent),
    )
    # How likely is a new regime?  After each reading the detector holds a probability for every
    # possible length of the current regime (row t of R).  A regime that began in the last
    # ``regime`` periods has a run length of at most ``regime``, so:
    last_row = n - 1
    p_new = float(R[last_row, :s.regime + 1].sum())               # after the latest reading
    p_new_before = float(R[last_row - 1, :s.regime].sum())        # one reading earlier, the same start dates
    by_start = detectors.start_probabilities(R, tol=BOCD_TOL)[last_row]   # probability of each start date (+/- 2 periods)
    likely = first_recent + int(np.argmax(by_start[first_recent:last_row + 1]))
    row.update(
        new_regime_probability=p_new, new_regime_probability_one_period_earlier=p_new_before,
        old_regime_probability=1 - p_new, most_likely_new_start=_day(x.index[likely]),
        most_likely_new_start_probability=float(by_start[likely]),
    )
    if p_new >= POSSIBLE_REGIME:
        change = val.pct_change() * 100
        span = n - likely
        result.regime = dict(
            probability=p_new, before=p_new_before, start=x.index[likely], start_value=float(val.iloc[likely]),
            since=round(float((val.iloc[-1] / val.iloc[likely] - 1) * 100), 1),
            drift_before=round(float(change.iloc[max(1, likely - span):likely].mean()), 2),
            drift_after=round(float(change.iloc[likely + 1:].mean()), 2), periods=int(span),
        )

    # ---- 3  outliers ------------------------------------------------------------------------
    # 3a  sharp move: the latest change in x against the changes of the previous ``history`` periods
    dx = x.diff().dropna()
    past = dx.iloc[:-1] if s.history is None else dx.iloc[-s.history - 1:-1]
    median = past.median()
    robust_sd = max(1.4826 * (past - median).abs().median(), floor)
    z = float((dx.iloc[-1] - median) / robust_sd)
    sharp = bool(abs(z) >= SHARP_MOVE_SD)
    # 3b  high / low: on the year-on-year change for series in logs, on the level otherwise
    if kind == "log":
        year_ago = x.reindex(x.index - (pd.Timedelta(weeks=52) if item.freq == "weekly" else pd.DateOffset(years=1)))
        year_ago.index = x.index
        measure, measure_name = (np.expm1(x - year_ago) * 100).dropna(), "year-on-year change"
    else:
        measure, measure_name = x, "level"
    latest, earlier = measure.iloc[-1], measure.iloc[:-1]
    as_high, as_low = earlier[earlier >= latest], earlier[earlier <= latest]
    extreme = None
    if len(measure) >= MIN_READINGS_HIGH_LOW:
        for word, beyond in (("highest", as_high), ("lowest", as_low)):
            since = beyond.index[-1] if len(beyond) else measure.index[0]
            if (measure.index[-1] - since).days >= HIGH_LOW_YEARS * 365:
                extreme = f"{word} {measure_name} since {_as_of(since, item.freq) if item.freq == 'quarterly' else since.strftime('%b %Y')}" if len(beyond) else f"{word} {measure_name} on file"
    latest_change = float(np.expm1(dx.iloc[-1]) * 100) if kind == "log" else float(dx.iloc[-1])
    row.update(
        latest_change=latest_change, latest_change_unit="%" if kind == "log" else item.unit,
        usual_change_median_x=float(median), usual_change_robust_sd_x=float(robust_sd), latest_change_x=float(dx.iloc[-1]),
        sharp_move_z=z, sharp_move=sharp, high_low_measure=measure_name, high_low_latest=float(latest),
        last_time_as_high=_day(as_high.index[-1]) if len(as_high) else "never on file",
        last_time_as_low=_day(as_low.index[-1]) if len(as_low) else "never on file",
        high_low_flag=extreme or "",
    )
    if sharp or extreme:
        result.outlier = dict(z=z, sharp=sharp, extreme=extreme, measure=measure, measure_name=measure_name,
                              latest=round(float(latest), 2))
    return result


# ---------------------------------------------------------------------------
# The page's rows


def _pct(v: float, dp: int = 1) -> str:
    return ("+" if v > 0 else MINUS if v < 0 else "") + f"{abs(v):,.{dp}f}%"


def _num(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.1f}" if abs(v) >= 100 else f"{v:,.2f}"


def _unit_text(unit: str) -> str:
    return "%" if unit == "pp" else "" if unit == "pts" else f" {unit}"


def _readings(start: float, end: float, unit: str) -> str:
    u = _unit_text(unit)
    return f"{_num(start)}{u if u == '%' else ''} {ARROW} {_num(end)}{u}"


def _as_of(ts, freq: str) -> str:
    ts = pd.Timestamp(ts)
    if freq == "quarterly":
        return f"Q{ts.quarter} {ts.year}"
    return f"{ts:%b %Y}" if freq == "monthly" else f"{ts.day} {ts:%b %Y}"


def _chart(series: pd.Series, n: int, s: Settings) -> pd.Series:
    """The last ``n`` periods on a regular grid; a period with no reading is left blank, not filled in."""
    return series.dropna().asfreq(s.grid).iloc[-n:]


def _value_text(value: float, unit: str) -> str:
    return f"{_num(value)}{_unit_text(unit)}"


#: The page's own number formats, for ``ews.ai_summary`` to quote every series in.
pct, as_of, value_text = _pct, _as_of, _value_text


def _base(a: Analysis, section: str) -> dict:
    """What every row carries: which series, its latest reading (date and value) and the reading before it.

    The change from the reading before is a percentage of that reading, except for a monthly rate of
    change, where the two readings are given and no percentage (it can sit near zero).
    """
    s, item = SETTINGS[a.item.freq], a.item
    latest, previous = float(item.value.iloc[-1]), float(item.value.iloc[-2])
    change = "" if item.kind == "rate" or not previous > 0 else _pct((latest / previous - 1) * 100)
    return dict(
        period=s.period, section=section, rank=0, series_id=item.id, series=item.name, group=item.group,
        as_of=_as_of(item.value.index[-1], item.freq), latest_value=_value_text(latest, item.unit),
        previous_as_of=_as_of(item.value.index[-2], item.freq), previous_value=_value_text(previous, item.unit),
        previous_change=change,
    )


def _window(a: Analysis, colour_from=None) -> dict:
    """The two columns beside the series name, the same in all four lists.

    The small chart is the published figure over the trend window (the last 6 months or 12 weeks), and
    the change is the percentage change of that figure over the same window: from the reading ``trend``
    readings before the latest, the one the trend test starts from.  So a series listed twice shows
    the same chart and the same change both times; what a list is about goes in the row's detail.

    A monthly rate of change (m-to-m inflation) can sit near zero, where a percentage change of it
    means nothing: such a row shows a dash.

    ``colour_from`` is the date from which the chart is drawn in colour.  ``spark_mark`` is that date's
    place in the chart, 0 for the whole chart, or -1 when the date is before the chart begins.
    """
    s, item = SETTINGS[a.item.freq], a.item
    chart = _chart(item.value, s.trend + 1, s)
    mark = 0 if colour_from is None else int(chart.index.get_indexer([pd.Timestamp(colour_from)])[0])
    latest = float(item.value.iloc[-1])
    start = float(item.value.iloc[-s.trend - 1]) if len(item.value) > s.trend else float("nan")
    if item.kind == "rate" or not start > 0:
        change, text, size = "", "—", "—"
    else:
        moved = (latest / start - 1) * 100
        change, text, size = round(moved, 1), _pct(moved), _pct(abs(moved)).lstrip("+")
    return dict(
        change=change, change_text=text, size_text=size,
        spark=";".join("" if pd.isna(v) else f"{v:.6g}" for v in chart), spark_end=_day(chart.index[-1]),
        spark_mark=mark, spark_unit=item.unit, spark_what="level",
    )


def _trend_row(a: Analysis) -> dict:
    s, item, t = SETTINGS[a.item.freq], a.item, a.trend
    tags = (["newly trending"] if t["new"] else []) + (["against long-run trend"] if t["against_long_run"] else [])
    return dict(
        _base(a, t["side"]), **_window(a), tag="|".join(tags),
        detail=f"{s.trend} {s.period}s earlier: {_value_text(t['from_value'], item.unit)}", probability="",
    )


def _regime_row(a: Analysis) -> dict:
    """Which series are listed is decided by the probability of a new regime; the detail gives the move
    since the most likely start.  For a monthly rate of change the detail gives the two readings only."""
    s, item, r = SETTINGS[a.item.freq], a.item, a.regime
    is_rate = item.kind == "rate"
    detail = f"Since {_as_of(r['start'], item.freq)}: {_readings(r['start_value'], float(item.value.iloc[-1]), item.unit)}"
    detail += "." if is_rate else f" ({_pct(r['since'])})."
    if not is_rate and np.isfinite(r["drift_before"]) and np.isfinite(r["drift_after"]):
        detail += f" Average change per {s.period} {_pct(r['drift_before'], 2)} before, {_pct(r['drift_after'], 2)} since."
    return dict(
        _base(a, "regime"), **_window(a, colour_from=r["start"]), tag="", detail=detail,
        probability=round(r["probability"], 4),
    )


def _extreme_text(o: dict) -> str:
    """The high or low as a sentence.  On a year-on-year change it leads with the figure, which the row
    shows nowhere else; on a level the latest reading is already on the row."""
    extreme = o["extreme"]
    if o["measure_name"] == "level":
        return extreme[0].upper() + extreme[1:] + "."
    return f"Year-on-year change {_pct(o['latest'])}, the {extreme.replace(' ' + o['measure_name'], '')}."


def _outlier_row(a: Analysis) -> dict:
    s, item, o = SETTINGS[a.item.freq], a.item, a.outlier
    if o["sharp"]:
        tag = "sharp move"
        detail = (f"{_readings(float(item.value.iloc[-2]), float(item.value.iloc[-1]), item.unit)} in one {s.period}, "
                  f"{abs(o['z']):.1f} robust standard deviations from its usual change.")
        if o["extreme"]:
            detail += " " + _extreme_text(o)
        colour_from = item.value.index[-2]            # the latest change
    else:
        tag = f"{HIGH_LOW_YEARS}-year " + ("high" if o["extreme"].startswith("highest") else "low")
        detail = _extreme_text(o)
        colour_from = item.value.index[-1]            # the latest reading
    return dict(_base(a, "outlier"), **_window(a, colour_from=colour_from), tag=tag, detail=detail, probability="")


FLAG_COLUMNS = (
    "period", "section", "rank", "series_id", "series", "group", "as_of", "latest_value", "previous_as_of", "previous_value",
    "previous_change", "tag", "change", "change_text", "size_text",
    "detail", "probability", "spark", "spark_end", "spark_mark", "spark_unit", "spark_what",
)


@dataclass
class Summary:
    flags: pd.DataFrame
    coverage: pd.DataFrame
    series: pd.DataFrame
    changepoints: pd.DataFrame
    #: Volatile food inflation with its compounded year-on-year rate; empty when not worked out.
    volatile_food: pd.DataFrame = field(default_factory=pd.DataFrame)


def build(items: list[Item]) -> Summary:
    """Run the checks on every series and lay out what the page lists.

    Every list is sorted by the size of the change over the trend window, largest first (in the outlier
    list, sharp moves before highs and lows); a row with no percentage goes last.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")           # the trend test and STL warn on very short or flat windows
        analyses = [analyse(item) for item in items]

    flags: list[dict] = []
    coverage: list[dict] = []
    for freq, s in SETTINGS.items():
        mine = [a for a in analyses if a.item.freq == freq]
        if not mine:
            continue
        sections: dict[str, list[dict]] = {
            "up": [_trend_row(a) for a in mine if a.trend and a.trend["side"] == "up"],
            "down": [_trend_row(a) for a in mine if a.trend and a.trend["side"] == "down"],
            "regime": [_regime_row(a) for a in mine if a.regime],
            "outlier": [_outlier_row(a) for a in mine if a.outlier],
        }
        for section, rows in sections.items():
            rows.sort(key=lambda r: (
                section == "outlier" and r["tag"] != "sharp move", r["change"] == "", -abs(r["change"] or 0), r["series_id"],
            ))
            for rank, r in enumerate(rows, 1):
                r["rank"] = rank
            flags += rows
        latest = sorted({a.item.x.index[-1] for a in mine})
        through = _as_of(latest[-1], freq) if len(latest) == 1 else f"{_as_of(latest[0], freq)} to {_as_of(latest[-1], freq)}"
        coverage.append(dict(
            period=s.period, series_checked=len(mine), latest_reading=through, newest=_as_of(latest[-1], freq),
            trend_window=f"{s.trend} {s.period}s", regime_window=f"{s.regime} {s.period}s",
            left_out_mixed_direction=sum(a.left_out for a in mine),
        ))
    return Summary(
        flags=pd.DataFrame(flags, columns=list(FLAG_COLUMNS)),
        coverage=pd.DataFrame(coverage),
        series=pd.DataFrame([a.row for a in analyses]),
        changepoints=pd.DataFrame([c for a in analyses for c in a.changepoints]),
    )


# ---------------------------------------------------------------------------
# Running it


def volatile_food_year_on_year() -> pd.DataFrame:
    """Volatile food inflation, one row a month: BI's month-on-month rate and the year-on-year rate.

    Bank Indonesia's file carries the monthly rate only.  The year-on-year rate is the twelve monthly
    rates compounded, by the dashboard's own function, so the file and the chart cannot disagree.  The
    first eleven months have no year-on-year rate.
    """
    paths.dashboard_importable()
    from dashboard import data, transform  # noqa: PLC0415 - pandas only; see paths.dashboard_importable

    components = data.load_bps_inflation().components
    if "volatile" not in components.columns:
        return pd.DataFrame(columns=["date", "month_on_month", "year_on_year"])
    monthly = components["volatile"].dropna().astype(float)
    yearly = transform.year_on_year(monthly).reindex(monthly.index)
    return pd.DataFrame({
        "date": monthly.index.strftime("%Y-%m-%d"),
        "month_on_month": monthly.round(2).to_numpy(),
        "year_on_year": yearly.round(2).to_numpy(),
    })


def from_dataset(today: dt.date) -> Summary:
    """The summary for the data under ``Dataset/`` as it stands: the Phase 1 pipeline, in memory, then the checks."""
    from . import run  # noqa: PLC0415 - keeps ``import ews.summary`` light for the tests of the pure parts

    observations = run.pipeline(today).observations
    summary = build(items_from_observations(observations) + extra_items())
    summary.volatile_food = volatile_food_year_on_year()
    return summary


def _csv(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = frame.copy()
    for column in out.columns:
        if pd.api.types.is_float_dtype(out[column]):
            out[column] = out[column].map(lambda v: "" if pd.isna(v) else f"{v:.10g}")
    out.to_csv(path, index=False, lineterminator="\n")


def write(summary: Summary, out: Path) -> None:
    _csv(summary.flags, out / "flags.csv")
    _csv(summary.coverage, out / "coverage.csv")
    _csv(summary.series, out / "series_outputs.csv")
    _csv(summary.changepoints, out / "changepoints.csv")
    if not summary.volatile_food.empty:
        _csv(summary.volatile_food, out / "volatile_food_yoy.csv")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today(),
                        help="date the pipeline's freshness check is measured against; default today")
    parser.add_argument("--out", type=Path, default=paths.SUMMARY_OUT, help="output folder; default EarlyWarning/data/summary")
    args = parser.parse_args(argv)
    try:
        summary = from_dataset(args.today)
    except ValidationStop as stop:
        stops = [f for f in stop.findings.items if f.severity == "STOP"]
        print(f"The data did not pass validation ({len(stops)} STOP). Run `python -m ews.run` for the log. Nothing written.")
        return 1
    write(summary, args.out)
    for period, rows in summary.flags.groupby("period", sort=False):
        counts = rows["section"].value_counts()
        print(f"{period}: " + ", ".join(f"{section} {int(counts.get(section, 0))}" for section in SECTIONS))
    print(f"Written: {args.out / 'flags.csv'} ({len(summary.flags)} rows, {len(summary.series)} series checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
