"""The update statistics: the three checks on made-up series, then the whole run on the real data."""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd
import pytest

from ews import paths, summary

from conftest import TODAY


def _weekly(values, *, kind="log", unit="IDR per kg", name="Test series"):
    index = pd.date_range(end="2026-11-30", periods=len(values), freq="7D")
    value = pd.Series(np.asarray(values, dtype=float), index=index)
    return summary.Item(id="test.series", name=name, group="Food prices", freq="weekly", kind=kind, unit=unit,
                        x=np.log(value) if kind == "log" else value, value=value)


def _monthly(values, *, kind="level", unit="pts"):
    index = pd.date_range(end="2026-11-01", periods=len(values), freq="MS")
    value = pd.Series(np.asarray(values, dtype=float), index=index)
    return summary.Item(id="test.monthly", name="Test monthly", group="Consumer survey", freq="monthly", kind=kind,
                        unit=unit, x=np.log(value) if kind == "log" else value, value=value)


def _noise(n, scale, seed):
    return np.random.default_rng(seed).normal(0, scale, n)


@pytest.fixture(scope="module")
def rising():
    """Four quiet years, then a steady rise of about 1% a week over the last 13 readings."""
    values = 10_000 * np.exp(_noise(220, 0.002, 0))
    values[-13:] *= np.exp(0.01 * np.arange(13))
    return summary.analyse(_weekly(values))


@pytest.fixture(scope="module")
def quiet():
    return summary.analyse(_weekly(10_000 * np.exp(_noise(220, 0.002, 1))))


def test_a_steady_rise_is_listed_with_the_change_in_the_published_figure(rising):
    row = rising.row
    assert row["trend_result"] == "increasing" and row["trend_p"] < 0.05 and row["trend_readings"] == 13
    assert rising.trend["side"] == "up" and row["trend_listed"] == "up" and row["trend_note"] == "listed"
    # The change shown is the actual change over the 12 weeks, first reading of the window to the last.
    value = rising.item.value
    assert rising.trend["actual"] == pytest.approx((value.iloc[-1] / value.iloc[-13] - 1) * 100)
    assert row["actual_change_pct"] == pytest.approx(rising.trend["actual"])
    assert 10 < rising.trend["actual"] < 15
    # It was already rising a week earlier, and the long history has no trend to run against.
    assert not rising.trend["new"]
    assert not rising.left_out


def test_a_quiet_series_is_listed_nowhere(quiet):
    assert quiet.trend is None and quiet.regime is None and quiet.outlier is None and not quiet.left_out
    assert quiet.row["trend_result"] == "no trend" and quiet.row["trend_listed"] == ""
    assert quiet.row["new_regime_probability"] < summary.POSSIBLE_REGIME
    assert quiet.row["new_regime_probability"] + quiet.row["old_regime_probability"] == pytest.approx(1.0)
    assert not quiet.row["sharp_move"] and quiet.row["high_low_flag"] == ""


def test_a_trend_the_published_figure_contradicts_is_left_out(monkeypatch):
    item = _weekly(10_000 * np.exp(-0.004 * np.arange(120)))            # the published figure falls throughout
    # ...but the adjusted series is made to rise (with a little noise, as a real one has)
    rising = pd.Series(np.linspace(0, 1, 120) + _noise(120, 0.002, 6), index=item.x.index)
    monkeypatch.setattr(summary, "_seasonally_adjusted", lambda x, s: rising)
    result = summary.analyse(item)
    assert result.row["trend_result"] == "increasing"
    assert result.trend is None and result.left_out
    assert result.row["trend_note"] == "trend found, not listed: actual change points the other way"


def test_a_change_of_direction_is_a_possible_new_regime(rising, quiet):
    regime = rising.regime
    assert regime is not None and regime["probability"] >= 0.9
    # The most likely start is where the rise begins, within the detector's two periods of slack.
    assert abs((rising.item.x.index[-13] - regime["start"]).days) <= 4 * 7
    assert regime["since"] > 8 and regime["drift_after"] > regime["drift_before"]
    assert rising.row["most_likely_new_start"] == str(regime["start"].date())
    # The same question one reading earlier is answered too, so the page can say what the new reading did.
    assert 0 <= rising.row["new_regime_probability_one_period_earlier"] <= 1
    assert quiet.regime is None


def test_a_sharp_move_and_a_five_year_low_are_outliers():
    values = 10_000 * np.exp(_noise(220, 0.002, 2))
    values[-1] *= 1.10                                                   # one jump of 10% in the latest week
    jumped = summary.analyse(_weekly(values))
    assert jumped.outlier["sharp"] and jumped.row["sharp_move"] and jumped.row["sharp_move_z"] > 3
    assert jumped.row["latest_change"] == pytest.approx(10, abs=1)
    # A level series at its lowest reading on file: a low, with no date to give.
    falling = summary.analyse(_monthly(np.linspace(130, 100, 72)))
    assert not falling.outlier["sharp"] and falling.outlier["extreme"] == "lowest level on file"
    assert falling.row["last_time_as_low"] == "never on file" and falling.row["high_low_measure"] == "level"
    # Back at a level last seen six years ago: a low since then.
    dipped = np.concatenate([np.full(12, 100.0), np.full(71, 120.0), [100.0]])
    low = summary.analyse(_monthly(dipped))
    assert low.outlier["extreme"] == "lowest level since Nov 2020"
    # The same reading a year ago is not a five-year low (the drop itself is still a sharp move).
    recent = np.concatenate([np.full(47, 120.0), [100.0], np.full(11, 120.0), [100.0]])
    again = summary.analyse(_monthly(recent))
    assert again.outlier["extreme"] is None and again.row["high_low_flag"] == "" and again.outlier["sharp"]
    assert again.row["last_time_as_low"] == "2025-11-01"


def test_a_monthly_rate_is_not_trend_tested_and_shows_no_percentage_change():
    rate = np.concatenate([_noise(48, 0.05, 3) + 0.3, _noise(12, 0.05, 4) - 0.3])   # m-to-m inflation that turns negative
    result = summary.analyse(_monthly(rate, kind="rate", unit="pp"))
    assert result.row["trend_result"].startswith("not tested") and result.trend is None
    assert result.regime is not None
    built = summary.build([_monthly(rate, kind="rate", unit="pp")])
    regime = built.flags[built.flags["section"] == "regime"].iloc[0]
    assert regime["change_text"] == "—" and regime["change"] == ""
    # A monthly rate can sit near zero, so its row gives the two readings and no percentage between them.
    assert regime["previous_change"] == "" and regime["previous_as_of"] == "Oct 2026"
    assert regime["latest_value"].endswith("%") and regime["previous_value"].endswith("%")
    assert "Average change" not in regime["detail"] and regime["detail"].startswith("Since ")


def test_rows_are_laid_out_for_the_page(rising):
    built = summary.build([rising.item])
    flags = built.flags
    assert list(flags.columns) == list(summary.FLAG_COLUMNS)
    up = flags[flags["section"] == "up"].iloc[0]
    assert up["period"] == "week" and up["rank"] == 1 and up["series"] == "Test series" and up["as_of"] == "30 Nov 2026"
    assert up["change_text"].startswith("+") and up["change_text"].endswith("%") and up["size_text"] == up["change_text"][1:]
    # Every row says when its latest reading is, what it is, and how it moved from the reading before.
    value = rising.item.value
    assert up["latest_value"] == f"{value.iloc[-1]:,.0f} IDR per kg" and up["previous_value"] == f"{value.iloc[-2]:,.0f} IDR per kg"
    assert up["previous_as_of"] == "23 Nov 2026"
    assert up["previous_change"] == "+" + f"{(value.iloc[-1] / value.iloc[-2] - 1) * 100:.1f}%"
    # ...and the line under it, where the trend window started.
    assert up["detail"] == f"12 weeks earlier: {value.iloc[-13]:,.0f} IDR per kg"
    # The small chart is the trend window itself: 13 readings, 12 weeks of change, all of it in colour.
    assert up["spark"].count(";") == 12 and up["spark_mark"] == 0 and up["spark_end"] == "2026-11-30"
    assert float(up["spark"].split(";")[0]) == pytest.approx(value.iloc[-13], rel=1e-5)
    assert up["change"] == pytest.approx((value.iloc[-1] / value.iloc[-13] - 1) * 100, abs=0.05)
    regime = flags[flags["section"] == "regime"].iloc[0]
    assert regime["probability"] >= 0.9 and regime["detail"].startswith("Since ") and "Average change per week" in regime["detail"]
    # The same series in another list shows the same chart and the same change; the move since the
    # regime began is a figure of its own, in the line under the name.
    assert regime["spark"] == up["spark"] and regime["change_text"] == up["change_text"]
    since = (value.iloc[-1] / value.loc[rising.regime["start"]] - 1) * 100
    assert f"({'+' if since > 0 else summary.MINUS}{abs(since):,.1f}%)" in regime["detail"]
    # The chart is coloured from the regime's start, or throughout (-1) when it began before the chart does.
    weeks_back = (value.index[-1] - rising.regime["start"]).days // 7
    assert regime["spark_mark"] == (12 - weeks_back if weeks_back <= 12 else -1)
    assert list(built.coverage["period"]) == ["week"] and built.coverage["series_checked"].iloc[0] == 1
    assert len(built.series) == 1 and built.series["series_id"].iloc[0] == "test.series"


def test_a_missing_week_is_a_gap_in_the_chart_not_a_filled_point():
    values = 10_000 * np.exp(_noise(220, 0.002, 5))
    values[-13:] *= np.exp(0.01 * np.arange(13))
    item = _weekly(values)
    item.x, item.value = item.x.drop(item.x.index[-5]), item.value.drop(item.value.index[-5])
    built = summary.build([item])
    spark = built.flags[built.flags["section"] == "up"].iloc[0]["spark"].split(";")
    assert len(spark) == 13 and spark[-5] == "" and spark.count("") == 1


def test_names_read_as_a_person_would_say_them():
    assert summary.series_name("pihps.wholesale.06_bawang_putih") == "Garlic, wholesale"
    assert summary.series_name("pihps.traditional.08_cabai_rawit") == "Bird's eye chilli, traditional markets"
    assert summary.series_name("bi_payment_system.rtgs.value") == "RTGS value"
    assert summary.series_name("bi_emoney.some_new_series") == "bi emoney some new series"


# ---------------------------------------------------------------------------
# The whole run, on the data under Dataset/


@pytest.fixture(scope="module")
def built(obs):
    return summary.build(summary.items_from_observations(obs) + summary.extra_items())


def test_every_series_is_checked(built):
    series = built.series
    assert len(series) == 70 and series["series_id"].is_unique
    assert series["frequency"].value_counts().to_dict() == {"monthly": 40, "weekly": 30}
    assert series["group"].value_counts().to_dict() == {"Food prices": 30, "Payments": 24, "Consumer survey": 12, "Inflation": 4}
    # Only the three month-on-month inflation components are left out of the trend test.
    untested = series[series["trend_result"].str.startswith("not tested")]
    assert sorted(untested["series_id"]) == ["inflation.administered", "inflation.core", "inflation.volatile"]
    assert series["new_regime_probability"].between(0, 1).all()
    assert list(built.coverage["period"]) == ["month", "week"]
    assert list(built.coverage["series_checked"]) == [40, 30]


def checked_frequency(series, row):
    return series.loc[row["series_id"], "frequency"]


def test_the_page_rows_follow_from_the_checks(built):
    flags, series = built.flags, built.series.set_index("series_id")
    assert set(flags["section"]) <= set(summary.SECTIONS) and set(flags["period"]) == {"month", "week"}
    for (period, section), rows in flags.groupby(["period", "section"]):
        assert list(rows["rank"]) == list(range(1, len(rows) + 1)), (period, section)
    for row in flags.to_dict("records"):
        checked = series.loc[row["series_id"]]
        if row["section"] in ("up", "down"):
            assert checked["trend_listed"] == row["section"]
            assert (row["change"] > 0) == (row["section"] == "up")
            assert row["change"] == pytest.approx(checked["actual_change_pct"], abs=0.05)
        elif row["section"] == "regime":
            assert checked["new_regime_probability"] >= summary.POSSIBLE_REGIME
            assert row["probability"] == pytest.approx(checked["new_regime_probability"], abs=1e-4)
        else:
            assert checked["sharp_move"] or checked["high_low_flag"] != ""
    # Nothing that qualifies is missing.
    listed = lambda section: set(flags.loc[flags["section"] == section, "series_id"])
    assert listed("up") | listed("down") == set(series.index[series["trend_listed"].isin(["up", "down"])])
    assert listed("regime") == set(series.index[series["new_regime_probability"] >= summary.POSSIBLE_REGIME])
    # Every list has the same two columns: the chart of the trend window and the change over it.
    for row in flags.to_dict("records"):
        checked, window = series.loc[row["series_id"]], summary.SETTINGS[checked_frequency(series, row)].trend
        assert row["spark"].count(";") == window and row["spark_what"] == "level"
        if checked["scale"] == "rate":
            assert row["change"] == "" and row["change_text"] == "—"
        else:
            assert row["change"] == pytest.approx(checked["actual_change_pct"], abs=0.05)
    # ...so a series in two lists shows one figure.
    assert (flags.groupby("series_id")["change_text"].nunique() == 1).all()
    # Every list runs from the largest move to the smallest, rows with no percentage last; among
    # the outliers, sharp moves come before highs and lows.
    for (period, section), rows in flags.groupby(["period", "section"]):
        for _, part in rows.groupby(rows["tag"] != "sharp move") if section == "outlier" else [(None, rows)]:
            blank = (part["change"] == "").tolist()
            assert blank == sorted(blank), (period, section)
            sizes = part.loc[part["change"] != "", "change"].astype(float).abs().tolist()
            assert sizes == sorted(sizes, reverse=True), (period, section)
    # Confirmed starts are recorded for both detectors.
    assert set(built.changepoints["detector"]) == {summary.NG, summary.PELT}


def test_writing_is_repeatable_and_leaves_dataset_untouched(built, tmp_path):
    def tree(root):
        digest = hashlib.sha256()
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
        return digest.hexdigest()

    before = tree(paths.DATASET)
    summary.write(built, tmp_path / "a")
    summary.write(built, tmp_path / "b")
    assert tree(paths.DATASET) == before
    names = ["flags.csv", "coverage.csv", "series_outputs.csv", "changepoints.csv"]
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == sorted(names)
    for name in names:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name
    read = pd.read_csv(tmp_path / "a" / "flags.csv", keep_default_na=False)
    assert list(read.columns) == list(summary.FLAG_COLUMNS) and len(read) == len(built.flags)


def test_the_command_writes_the_four_files(tmp_path, monkeypatch, built):
    monkeypatch.setattr(summary, "from_dataset", lambda today: built)
    assert summary.main(["--today", TODAY.isoformat(), "--out", str(tmp_path)]) == 0
    assert (tmp_path / "flags.csv").exists() and (tmp_path / "series_outputs.csv").exists()


def test_volatile_food_year_on_year_is_written_beside_the_summary(built, tmp_path):
    frame = summary.volatile_food_year_on_year()
    assert list(frame.columns) == ["date", "month_on_month", "year_on_year"]
    by_month = frame.set_index("date")
    # Twelve monthly rates compounded: nothing for the first eleven months, then every month.
    assert by_month.index[0] == "2009-01-01" and by_month["year_on_year"].first_valid_index() == "2009-12-01"
    assert by_month["year_on_year"].loc["2009-12-01":].notna().all()
    year = by_month["month_on_month"].loc["2024-01-01":"2024-12-01"]
    assert len(year) == 12
    assert by_month.loc["2024-12-01", "year_on_year"] == pytest.approx(((1 + year / 100).prod() - 1) * 100, abs=0.006)
    # Within rounding of the December rates Bank Indonesia reports.
    for month, reported in {"2010-12-01": 17.74, "2019-12-01": 4.30, "2023-12-01": 6.73, "2024-12-01": 0.12}.items():
        assert by_month.loc[month, "year_on_year"] == pytest.approx(reported, abs=0.03), month
    # Written with the other files when it has been worked out, and only then.
    summary.write(built, tmp_path / "without")
    assert not (tmp_path / "without" / "volatile_food_yoy.csv").exists()
    built.volatile_food = frame
    try:
        summary.write(built, tmp_path / "with")
    finally:
        built.volatile_food = pd.DataFrame()
    written = pd.read_csv(tmp_path / "with" / "volatile_food_yoy.csv")
    assert len(written) == len(frame) and written["year_on_year"].iloc[-1] == pytest.approx(frame["year_on_year"].iloc[-1])
    assert written["date"].iloc[-1] == frame["date"].iloc[-1]
