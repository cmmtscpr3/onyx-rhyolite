import sys

import numpy as np
import pandas as pd
import pytest

import build_indicators as b

TODAY = pd.Timestamp("2026-12-25")


@pytest.fixture(scope="module")
def series():
    return b.monthly_series()


@pytest.fixture(scope="module")
def prices():
    return b.food_prices(TODAY)


@pytest.fixture(scope="module")
def weekly(series, prices):
    return b.weekly_table(series, prices, TODAY)


def test_weeks_run_saturday_to_friday_without_gaps(weekly):
    assert (weekly.week_start.dt.day_name() == "Saturday").all() and (weekly.week_end.dt.day_name() == "Friday").all()
    assert (weekly.week_start.diff().dropna() == pd.Timedelta(days=7)).all()


@pytest.mark.parametrize("cut", ["2017-03-31", "2020-10-09", "2025-08-29"])
def test_later_data_never_changes_an_earlier_week(cut, series, prices, weekly):
    """Delete everything published after the cut and rebuild: weeks up to the cut must stay the same."""
    cut = pd.Timestamp(cut)
    raw = {c: (s[[b.released(m, g) <= cut for m in s.index]], g) for c, (s, g) in series.items() if not c.startswith("z_")}
    for c, sign in b.EPI_PARTS.items():
        s, g = raw[c]
        raw[f"z_{c}"] = (sign * b.expanding_z(s.loc[b.RUPIAH_Z_FROM:] if g == "fx" else s), g)
    seen = prices[prices.index + pd.Timedelta(days=6) <= cut]
    old = b.weekly_table(raw, seen, cut)
    pd.testing.assert_frame_equal(old, weekly.iloc[:len(old)][old.columns], check_dtype=False)


def test_no_figure_is_used_before_its_release_day(weekly):
    for name, group in (("inflation", "inflation"), ("rupiah", "fx"), ("survey", "survey"), ("payments", "payments")):
        used = weekly[f"month_of_{name}"]
        assert all(b.released(m, group) <= f for m, f in zip(used.dropna(), weekly.week_end[used.notna()]))


def test_headline_inflation_is_close_to_the_figure_bps_publishes(series):
    """Ours is built from monthly changes, so it differs a little while BPS's 2024 change of base year is in the window."""
    published = pd.read_csv(b.DATASET / "BPS-Inflation/provinsi_yoy_wide.csv", parse_dates=["date"]).set_index("date").INDONESIA
    gap = (published - series["inflation_headline_yoy"][0]).dropna().abs()
    assert len(gap) >= 35 and gap.max() < 0.3 and gap.loc["2025":].max() < 0.1


def test_pressure_index_equals_study_1(series):
    sys.path.insert(0, str(b.REPO / "UnrestRisk"))
    from unrest.features import economic_as_known
    study1 = economic_as_known()[0].epi.loc["2015-02":"2026-11"]
    lag = {"inflation": 1, "survey": 1, "fx": 0}
    parts = [series[c][0].shift(lag[series[c][1]], freq="MS") for c in b.Z_COLUMNS]
    ours = pd.concat(parts, axis=1).mean(axis=1, skipna=False)
    assert np.allclose(ours.reindex(study1.index), study1)


def test_provinces_all_have_a_name():
    p = b.province_table()
    assert p.province.notna().all() and p.province.nunique() == 38 and not p.duplicated(["month", "province"]).any()


def test_every_column_is_explained(series, prices, weekly):
    tables = {"indicators_weekly.csv": weekly, "indicators_monthly.csv": b.monthly_table(series),
              "inflation_by_province.csv": b.province_table(), "food_prices_weekly.csv": prices.reset_index()}
    assert b.dictionary(tables).meaning.notna().all()
