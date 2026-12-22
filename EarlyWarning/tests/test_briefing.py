"""The Briefing Summary's own rules: trends in year-on-year rates, and the week-on-week food prices."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ews import briefing, summary


def _quarterly(values, seasonal):
    index = pd.date_range(end="2026-07-01", periods=len(values), freq="QS")
    s = pd.Series(values, index=index, dtype=float)
    return summary.Item(id="t", name="t", group="g", freq="quarterly", kind="level", unit="pp", x=s, value=s, seasonal=seasonal)


def test_a_year_on_year_rate_is_tested_as_published():
    # Household consumption growth, y/y: up, up, down, down.  Not a trend, whatever came before.
    rng = np.random.default_rng(1)
    values = [*(5 + rng.normal(0, 0.1, 40)), 4.90, 5.11, 5.52, 5.06, 5.04]
    a = summary.analyse(_quarterly(values, seasonal=False), briefing.SETTINGS["quarterly"])
    assert a.trend is None and a.row["trend_result"] == "no trend"


def test_the_briefing_marks_its_year_on_year_series_as_not_seasonal():
    items = {item.id: item.seasonal for item in (*briefing._items_inflation(), *briefing._items_consumption(None))}
    assert {i for i, seasonal in items.items() if not seasonal} == {i for i in items if i.endswith(("_yoy", ".y/y"))}
    assert items["food.traditional.Rice"] and items["bi_seki.constant.household_consumption.q/q"]


def _prices(pairs):
    return pd.Series({pd.Timestamp(day): float(price) for day, price in pairs}).sort_index()


def test_last_week_is_seven_days_back_over_the_turn_of_the_year():
    # 2025's weeks fall on Wednesdays, 2026's on Thursdays: 31 December and 1 January are one week.
    s = _prices([("2025-12-17", 90), ("2025-12-24", 100), ("2025-12-31", 119), ("2026-01-01", 120)])
    point = briefing._food_point({"Rice": s})["subpoints"][0]
    assert point["change"] == pytest.approx(20.0) and "from Rp 100 last week" in point["text"]
    # A week with no reading is named for what it is.
    s = _prices([("2026-01-01", 100), ("2026-01-15", 110)])
    assert "from Rp 100 2 weeks earlier" in briefing._food_point({"Rice": s})["subpoints"][0]["text"]


def test_a_staple_without_a_price_this_week_is_not_counted_as_a_move():
    full = _prices([("2026-12-10", 100), ("2026-12-17", 110)])
    point = briefing._food_point({"Rice": full, "Eggs": full.iloc[:1]})
    assert (point["up"], point["down"], point["priced"]) == (1, 0, 1)
    assert "1 of 1 staples rose" in point["text"] and "1 had no price this week" in point["text"]
    assert point["subpoints"][-1]["change"] is None and "no price for this week" in point["subpoints"][-1]["text"]
