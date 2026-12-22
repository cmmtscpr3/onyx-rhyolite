"""The arithmetic between a loaded frame and a chart.

Everything here is a pure function of a wide frame (dates down, series
across) so it can be unit-tested without Streamlit or Plotly.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

#: The first "Show as" option, on every chart.
LEVEL = "Level"


@dataclass(frozen=True)
class Comparison:
    """What a chart's % change looks back to, for one publication frequency.

    The interval is the one the dataset itself is published on: a weekly
    series against the week before, a monthly one against the month before.
    Anything quarterly or rarer is compared with a year earlier, because a
    quarterly series has too few observations either side for a shorter
    comparison to say much.
    """

    #: The "Show as" option the reader picks.
    label: str
    #: How the axis and the tooltip name the interval ("a week").
    period: str
    #: How far back to look, and how far off that date an observation may sit
    #: and still count.
    offset: pd.DateOffset | pd.Timedelta
    tolerance: pd.Timedelta

    @property
    def axis(self) -> str:
        return f"% change on {self.period} earlier"


def _year(tolerance_days: int) -> Comparison:
    return Comparison("Year-on-year % change", "a year", pd.DateOffset(years=1), pd.Timedelta(days=tolerance_days))


#: One comparison per publication frequency.  Irregular data gets a wide
#: tolerance because its release months drift.
COMPARISONS: dict[str, Comparison] = {
    "weekly": Comparison("Week-on-week % change", "a week", pd.Timedelta(days=7), pd.Timedelta(days=3)),
    "monthly": Comparison("Month-on-month % change", "a month", pd.DateOffset(months=1), pd.Timedelta(days=3)),
    "quarterly": _year(3),
    "annual": _year(10),
    "irregular": _year(20),
}

#: The y-axis title of each comparison, looked up by the option's own label.
AXIS_TITLES: dict[str, str] = {compared.label: compared.axis for compared in COMPARISONS.values()}

#: How far back the latest-value table's "vs year earlier" column looks,
#: whatever the chart above it is showing.  Weekly data is compared 52 weeks
#: back so the comparison stays on the same weekday lattice.
_YEAR_BACK: dict[str, tuple[pd.DateOffset | pd.Timedelta, pd.Timedelta]] = {
    "weekly": (pd.Timedelta(days=364), pd.Timedelta(days=3)),
    "monthly": (pd.DateOffset(years=1), pd.Timedelta(days=3)),
    "quarterly": (pd.DateOffset(years=1), pd.Timedelta(days=3)),
    "annual": (pd.DateOffset(years=1), pd.Timedelta(days=10)),
    "irregular": (pd.DateOffset(years=1), pd.Timedelta(days=20)),
}

#: Units whose changes read better as differences than as percentages.
POINT_UNITS = frozenset({"percent", "index"})


def _clean(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame[~frame.index.duplicated(keep="first")].sort_index()
    frame.index = pd.DatetimeIndex(frame.index)
    return frame


def comparison(frequency: str) -> Comparison:
    """What a series of this publication frequency is compared against."""
    return COMPARISONS.get(frequency, COMPARISONS["irregular"])


def _shift_back(frame: pd.DataFrame, offset: pd.DateOffset | pd.Timedelta, tolerance: pd.Timedelta) -> pd.DataFrame:
    """Each row's value one interval earlier, aligned to the row's own date.

    By date, not by position: a period a source did not publish leaves a gap
    rather than pulling an older observation into the comparison.
    """
    frame = _clean(frame)
    if frame.empty:
        return frame.copy()
    targets = pd.DatetimeIndex(frame.index - offset)
    previous = frame.reindex(targets, method="nearest", tolerance=tolerance)
    previous.index = frame.index
    return previous


def year_earlier(frame: pd.DataFrame, frequency: str) -> pd.DataFrame:
    """Each row's value one year earlier -- the table's "vs year earlier" column."""
    offset, tolerance = _YEAR_BACK.get(frequency, _YEAR_BACK["irregular"])
    return _shift_back(frame, offset, tolerance)


def show_as(frame: pd.DataFrame, mode: str, frequency: str) -> pd.DataFrame:
    """The level as published, or the % change over the interval this frequency calls for."""
    frame = _clean(frame)
    if mode == LEVEL:
        return frame
    compared = comparison(frequency)
    return (frame / _shift_back(frame, compared.offset, compared.tolerance) - 1.0) * 100.0


def since(frame: pd.DataFrame, year: int | None) -> pd.DataFrame:
    """Rows from 1 January of ``year`` onward (all rows when ``year`` is None)."""
    if year is None or frame.empty:
        return frame
    return frame[frame.index >= pd.Timestamp(year=year, month=1, day=1)]


def latest_table(
    frame: pd.DataFrame, frequency: str, labels: Mapping[str, str], unit: str
) -> pd.DataFrame:
    """One row per series: latest date and value, its change on the previous
    observation and on a year earlier, and the two values compared against.

    Every change is a percentage of the earlier value, whatever the unit, so
    the columns read the same in every table.  ``unit`` is kept for callers
    that pass it; it no longer changes the arithmetic.
    """
    frame = _clean(frame)
    previous_year = year_earlier(frame, frequency)
    rows = []
    for column in frame.columns:
        values = frame[column].dropna()
        if values.empty:
            continue
        latest_date = values.index[-1]
        latest = float(values.iloc[-1])
        earlier = values.iloc[:-1]
        if frequency == "weekly":
            # PIHPS restarts its weeks on 1 January, so the column before can be a day old: not a week.
            earlier = earlier[earlier.index <= latest_date - pd.Timedelta(days=4)]
        prior = float(earlier.iloc[-1]) if len(earlier) else np.nan
        a_year_ago = previous_year.at[latest_date, column] if latest_date in previous_year.index else np.nan
        rows.append(
            {
                "Series": labels.get(column, column),
                "Latest": latest_date.date(),
                "Value": latest,
                "vs previous": percent_change(latest, prior),
                "vs year earlier": percent_change(latest, a_year_ago),
                "Previous": prior,
                "Year earlier": float(a_year_ago) if pd.notna(a_year_ago) else np.nan,
            }
        )
    return pd.DataFrame(rows, columns=TABLE_COLUMNS)


TABLE_COLUMNS = ["Series", "Latest", "Value", "vs previous", "vs year earlier", "Previous", "Year earlier"]


def percent_change(now: float, then: float) -> float:
    """The change from ``then`` to ``now`` as a percentage of ``then``.

    Measured against the size of ``then``, so a rise reads as a rise even from
    a negative value (a monthly inflation rate of -0.15% going to 0.68% is
    +553%, not -553%).  Nothing to compare against, or a zero, gives NaN.
    """
    if then is None or now is None or np.isnan(then) or np.isnan(now) or then == 0:
        return np.nan
    return (now - then) / abs(then) * 100.0


def change_label(unit: str) -> str:
    return "points" if unit in POINT_UNITS else "%"


def format_number(value: float, unit: str = "", decimals: int | None = None) -> str:
    """Thousands-separated, with the precision the magnitude calls for, or
    the ``decimals`` a dataset publishes to (BPS gives inflation to two)."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "–"
    if decimals is not None:
        return f"{value:,.{decimals}f}"
    magnitude = abs(value)
    if unit in POINT_UNITS or magnitude < 100:
        return f"{value:,.1f}"
    return f"{value:,.0f}"


def is_worse(change: float, worse_when: str) -> bool:
    """Whether a % change moves in the direction that signals a worse outcome.

    ``worse_when`` is ``"up"`` or ``"down"``; anything else, a missing change
    and no change at all are never worse.
    """
    if change is None or pd.isna(change) or change == 0:
        return False
    return (worse_when == "up" and change > 0) or (worse_when == "down" and change < 0)


def format_compared(change: float, earlier: float, unit: str = "", decimals: int | None = None) -> str:
    """A table's change column: the percentage, then the value it is measured from,
    as in ``+5.0% (16,350)``.  A dash when there is nothing to compare against."""
    if earlier is None or (isinstance(earlier, float) and np.isnan(earlier)):
        return "–"
    percent = "–" if change is None or (isinstance(change, float) and np.isnan(change)) else f"{change:+,.1f}%"
    return f"{percent} ({format_number(earlier, unit, decimals)})"


def format_change(value: float, unit: str, decimals: int | None = None) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "–"
    suffix = " pts" if unit in POINT_UNITS else "%"
    return f"{value:+,.{1 if decimals is None else decimals}f}{suffix}"


def freshness_status(latest, late_after_days: int | None, now: dt.date, forced: str = "") -> tuple[str, int | None]:
    """``(status, age_in_days)`` for the overview table."""
    if latest is None or pd.isna(latest):
        return ("no data", None)
    age = (pd.Timestamp(now) - pd.Timestamp(latest)).days
    if forced:
        return (forced, age)
    if late_after_days is None:
        return ("manual", age)
    if age <= late_after_days:
        return ("fresh", age)
    if age <= 2 * late_after_days:
        return ("late", age)
    return ("stale", age)


#: Auctions run Monday to Saturday: no lot on file has ever been put up on a Sunday.
AUCTION_DAYS = 6


def weekly_lots(
    lots: pd.DataFrame, date: str = "auction_date", seen: str = "first_seen", *, reach_of: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Lots per auction week, and whether every auction day of the week was scraped.

    Each scrape sees the lots ibid still lists, which is the auctions of the
    few weeks around it, so a week at the edge of what the scrapes reached
    between them is counted only in part.  Their reaches are taken together:
    two scrapes that meet cover the week they meet in, although neither
    covers it alone.  The weeks covered day by day are the ones whose totals
    can be compared with each other, and the frame says which those are
    rather than leaving a reader to trust a truncated end.

    A scrape reads every category in one go, so how far it reached is judged on
    ``reach_of``, the lots of all categories, where ``lots`` is only one of them:
    a day without a motorcycle auction is not a day that was missed.
    """
    columns = ["lots", "sold", "complete"]
    if lots.empty:
        return pd.DataFrame(columns=columns, index=pd.DatetimeIndex([], name="week"))
    weeks = lots[date].dt.to_period("W-SUN").dt.start_time
    table = lots.assign(week=weeks).groupby("week").agg(lots=(date, "size"), sold=("sold", "sum"))
    every = lots if reach_of is None else reach_of
    reach = every.groupby(every[seen].dt.tz_localize(None).dt.normalize())[date].agg(["min", "max"])
    spans = list(zip(reach["min"], reach["max"]))
    scraped = lambda day: any(low <= day <= high for low, high in spans)  # noqa: E731
    table["complete"] = [
        all(scraped(start + pd.Timedelta(days=offset)) for offset in range(AUCTION_DAYS))
        for start in pd.DatetimeIndex(table.index)
    ]
    table.index.name = "week"
    return table.sort_index()


# ---------------------------------------------------------------------------
# Rates of change


def year_on_year(monthly: pd.Series) -> pd.Series:
    """A year-on-year rate from month-on-month rates, in percent.

    Twelve monthly rates compounded: the price level rises by each month's
    rate in turn, so the year's change is the product of the twelve
    ``1 + rate`` factors, less one.  A month needs itself and the eleven
    before it, so the first eleven months have no rate, and a month missing
    at source leaves the twelve rates that would include it blank rather than
    compounding across the gap.
    """
    monthly = monthly.dropna()
    if monthly.empty:
        return monthly
    regular = monthly.reindex(pd.date_range(monthly.index.min(), monthly.index.max(), freq="MS"))
    factors = 1 + regular / 100
    compounded = factors.rolling(12, min_periods=12).apply(lambda window: window.prod(), raw=True)
    return ((compounded - 1) * 100).dropna().rename_axis(monthly.index.name)
