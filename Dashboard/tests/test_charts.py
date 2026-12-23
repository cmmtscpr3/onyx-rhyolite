"""Figures and chart assembly: every default chart builds, one axis each,
colours fixed per series."""

from __future__ import annotations

import pandas as pd
import pytest

from dashboard import catalogue, charts, data, figures, theme, transform
from dashboard.transform import LEVEL, comparison


@pytest.fixture(scope="session")
def bundle(series, pihps, lots, inflation):
    return charts.Bundle(series=series, pihps=pihps, lots=lots, fingerprint=data.fingerprint(), inflation=inflation)


def test_every_default_chart_builds(bundle):
    built = charts.default_charts(bundle)
    assert [dataset.key for dataset, _ in built] == [d.key for d in catalogue.on_site()]
    assert "deposits" not in {chart.key for _, chart_list in built for chart in chart_list}  # no page shows it
    for dataset, chart_list in built:
        assert chart_list, dataset.key
        for chart in chart_list:
            figure = chart.figure
            assert figure.data, f"{dataset.key}/{chart.key} has no traces"
            assert "yaxis2" not in figure.layout, "one axis per chart"
            assert not chart.table.empty, f"{dataset.key}/{chart.key} has no table"
            if isinstance(chart, charts.Panel):
                continue  # a distribution: bars or boxes, checked in their own tests
            for trace in figure.data:
                assert any(y is not None and y == y for y in trace.y), f"{chart.key}: {trace.name} is empty"
            assert figure.layout.showlegend == (len(figure.data) >= 2)
            assert all(trace.line.width == 2 for trace in figure.data)


def test_group_chart_keeps_group_order_and_colours(bundle):
    group = catalogue.group("spip", "emoney_value")
    full = charts.group_chart(bundle.series, group)
    partial = charts.group_chart(bundle.series, group, selected=["bi_emoney.value_topup"])
    colours_full = {trace.name: trace.line.color for trace in full.figure.data}
    colours_partial = {trace.name: trace.line.color for trace in partial.figure.data}
    assert list(colours_full) == [group.label(s) for s in group.series]
    # Deselecting series does not repaint the survivors.
    assert colours_partial["Top-ups"] == colours_full["Top-ups"]
    assert full.frequency == "monthly"


def test_each_chart_compares_over_its_own_publication_interval(bundle):
    monthly = charts.group_chart(
        bundle.series, catalogue.group("consumer_survey", "confidence"), mode=comparison("monthly").label, since_year=2024
    )
    assert monthly.frequency == "monthly"
    assert monthly.figure.layout.yaxis.title.text == "% change on a month earlier"
    quarterly = charts.group_chart(
        bundle.series, catalogue.group("seki", "gdp_current"), mode=comparison("quarterly").label, since_year=2020
    )
    assert quarterly.frequency == "quarterly"
    assert quarterly.figure.layout.yaxis.title.text == "% change on a year earlier"
    weekly = charts.pihps_chart(bundle.pihps, mode=comparison("weekly").label, since_year=2025)
    assert weekly.figure.layout.yaxis.title.text == "% change on a week earlier"
    # The table under each chart stays on levels whatever the chart shows.
    assert monthly.table.loc[monthly.table["Series"].str.startswith("Consumer Confidence"), "Value"].iloc[0] == pytest.approx(118.5)


def test_a_chart_shows_levels_or_one_change_and_nothing_else(bundle):
    group = catalogue.group("spip", "emoney_value")
    assert charts.group_chart(bundle.series, group).mode == LEVEL
    assert figures.axis_title("IDR billion", LEVEL) == "IDR billion"
    # Deselecting a series must not change what the comparison means.
    frequency = charts.group_chart(bundle.series, group, selected=["bi_emoney.value_topup"]).frequency
    assert frequency == charts.group_chart(bundle.series, group).frequency == "monthly"


def test_ecommerce_break_is_marked(bundle):
    dataset = catalogue.BY_KEY["ecommerce"]
    chart = charts.group_chart(bundle.series, dataset.groups[0], annotations=dataset.annotations)
    texts = [a.text for a in chart.figure.layout.annotations]
    assert "Total market rebased" in texts
    assert any(str(shape.x0).startswith("2025-04-01") for shape in chart.figure.layout.shapes)


def test_pihps_chart_defaults_and_styles(bundle):
    chart = charts.pihps_chart(bundle.pihps)
    names = [trace.name for trace in chart.figure.data]
    assert names == [charts.pihps_label(c) for c in charts.PIHPS_DEFAULT]
    assert names[0] == "Rice"
    colours, dashes = charts.pihps_styles(data.pihps_commodities(bundle.pihps))
    assert len(colours) == 31
    assert colours["Beras Kualitas Medium I"] == colours["Beras"]
    assert dashes["Beras"] == "solid" and dashes["Beras Kualitas Medium I"] != "solid"
    # Every food has a hue of its own, in both themes, and a solid line.
    rows = data.pihps_commodities(bundle.pihps)
    staples = rows.loc[rows["level"] == 1, "commodity"]
    for palette in ("light", "dark"):
        colours, dashes = charts.pihps_styles(rows, palette)
        assert len({colours[s] for s in staples}) == len(staples) and {dashes[s] for s in staples} == {"solid"}
        assert set(theme.FOODS[palette]) == set(staples)
    assert chart.figure.layout.yaxis.rangemode == "normal"  # scaled to the prices, not from 0
    beras = chart.table[chart.table["Series"] == "Rice"].iloc[0]
    assert beras["Value"] == 16350 or beras["Latest"].year >= 2026


def test_every_pihps_commodity_has_an_english_name(bundle):
    """Names are shown in English and kept in BI's Indonesian underneath, so a
    commodity BI adds must fail here rather than appear untranslated."""
    commodities = data.pihps_commodities(bundle.pihps)["commodity"]
    assert set(commodities) == set(charts.PIHPS_ENGLISH)
    english = [charts.pihps_label(c) for c in commodities]
    assert len(set(english)) == len(english)
    # A variety reads as its group plus a qualifier, so it sorts and reads with it.
    for row in data.pihps_commodities(bundle.pihps).itertuples():
        if row.level == 2:
            assert charts.pihps_label(row.commodity).startswith(charts.pihps_label(row.group) + ", ")


def test_freshness_table_marks_the_known_states(bundle):
    import datetime as dt

    table = charts.freshness_table(bundle, now=dt.date(2026, 9, 16)).set_index("key")
    assert table.loc["pihps", "Status"] == "fresh"
    assert table.loc["ojk", "Status"] == "stale"
    assert table.loc["qris", "Status"] == "manual"
    assert table.loc["ecommerce", "Status"] == "manual"
    assert table.loc["consumer_survey", "Status"] in {"fresh", "late"}
    assert table.loc["pihps", "Latest observation"] >= dt.date(2026, 9, 10)


def test_ibid_is_as_current_as_its_last_scrape(bundle):
    """Scraped every Monday and Thursday, so a missed run reads late within
    a day of the next one.  The auctions a scrape sees ahead of it do not count."""
    import dataclasses

    import pandas as pd

    ibid = catalogue.BY_KEY["ibid"]
    scraped = bundle.lots["first_seen"].max().normalize()
    assert charts.latest_observation(bundle, ibid) == scraped
    ahead = dataclasses.replace(bundle, lots=bundle.lots.assign(auction_date=scraped + pd.Timedelta(days=30)))
    assert charts.latest_observation(ahead, ibid) == scraped

    def status(days_after_the_scrape):
        now = (scraped + pd.Timedelta(days=days_after_the_scrape)).date()
        return charts.freshness_table(bundle, now=now).set_index("key").loc["ibid", "Status"]

    assert [status(days) for days in (0, 5, 6, 10, 11)] == ["fresh", "fresh", "late", "late", "stale"]


def test_colour_map_never_generates_a_ninth_hue():
    ids = [f"s{i}" for i in range(11)]
    colours = theme.colour_map(ids)
    assert len(set(colours[s] for s in ids[:8])) == 8
    assert colours["s8"] == colours["s9"] == theme.CHROME["light"]["muted"]
    dashes = theme.dash_map(ids)
    assert dashes["s0"] == "solid" and dashes["s8"] != dashes["s9"]


def test_precision_follows_magnitude():
    import pandas as pd

    big = pd.DataFrame({"a": [1500.0, 2500.0]})
    small = pd.DataFrame({"a": [1.5, 2.5]})
    assert figures.precision(big, "IDR billion") == 0
    assert figures.precision(small, "IDR billion") == 2
    assert figures.precision(big, "index") == 1
    assert figures.precision(big, "IDR billion", comparison("monthly").label) == 1


def test_breakdowns_label_every_lot_they_can_place(bundle):
    cars = charts.lots_subset(bundle.lots, "cars")
    by = charts.BY_BREAKDOWN
    assert len(charts.labelled(cars, by["brand"])) == len(cars)
    assert charts.labelled(cars, by["model"]).iloc[0].count(" ") >= 1
    # Ungraded lots are named, not dropped, and years read as plain years.
    assert charts.UNGRADED in set(charts.labelled(cars, by["grade"]))
    assert charts.labelled(cars, by["year"]).str.fullmatch(r"\d{4}").all()


def test_counts_rank_names_and_keep_an_ordered_scale_in_order(bundle):
    by = charts.BY_BREAKDOWN
    brands = charts.counts(charts.lots_subset(bundle.lots, "cars"), by["brand"])
    assert list(brands["label"][:2]) == ["TOYOTA", "DAIHATSU"]
    assert brands["lots"].is_monotonic_decreasing
    assert brands["lots"].sum() == len(charts.lots_subset(bundle.lots, "cars"))
    assert brands["share"].sum() == pytest.approx(100.0)
    models = charts.counts(charts.lots_subset(bundle.lots, "cars"), by["model"])
    assert models["label"].iloc[0] == "TOYOTA AVANZA"
    assert charts.counts(charts.lots_subset(bundle.lots, "motorcycles"), by["model"])["label"].iloc[0] == "HONDA BEAT"
    # Grades keep ibid's own order, best first and ungraded last, however many sold.
    grades = charts.counts(charts.lots_subset(bundle.lots, "cars"), by["grade"])
    assert list(grades["label"]) == ["A", "B", "C", "D", "E", charts.UNGRADED]
    years = charts.counts(charts.lots_subset(bundle.lots, "cars"), by["year"])
    assert years["label"].is_monotonic_increasing
    # Unsold lots are in scope only when asked for.
    assert charts.counts(charts.lots_subset(bundle.lots, "cars", sold_only=False), by["brand"])["lots"].sum() > brands["lots"].sum()


def test_price_ranges_are_quartiles_and_true_extremes(bundle):
    by = charts.BY_BREAKDOWN
    cars = charts.lots_subset(bundle.lots, "cars")
    models = charts.price_ranges(cars, by["model"])
    assert len(models) == charts.TOP_SHOWN
    # Names run most lots first, the order the chart of lots above uses, so the
    # two read down the side together rather than each in an order of its own.
    assert models["lots"].is_monotonic_decreasing
    assert list(models["label"]) == list(charts.counts(cars, by["model"])["label"].head(charts.TOP_SHOWN))
    for row in models.itertuples(index=False):
        assert row.minimum <= row.p5 <= row.p25 <= row.median <= row.p75 <= row.p95 <= row.maximum
        assert row.lots >= charts.MIN_PRICED_LOTS
    assert 10 < models["median"].iloc[0] < 1000  # millions of rupiah, so a car is a two- or three-digit number
    # An ordered scale keeps its sequence and is not cut to the top rows.
    grades = charts.price_ranges(charts.lots_subset(bundle.lots, "cars"), by["grade"])
    assert list(grades["label"]) == ["A", "B", "C", "D", "E", charts.UNGRADED]
    assert grades.loc[grades["label"] == "A", "median"].iloc[0] > grades.loc[grades["label"] == "E", "median"].iloc[0]
    years = charts.price_ranges(charts.lots_subset(bundle.lots, "cars"), by["year"])
    assert years["label"].is_monotonic_increasing and len(years) > charts.TOP_SHOWN
    assert (years["lots"] >= charts.MIN_PRICED_LOTS).all()  # a year of one lot has no range worth drawing


def test_panels_carry_a_figure_and_the_whole_table(bundle):
    by = charts.BY_BREAKDOWN
    brands = charts.count_panel(charts.lots_subset(bundle.lots, "cars"), by["brand"])
    bars = brands.figure.data[0]
    assert len(bars.y) == charts.TOP_SHOWN and bars.orientation == "h"
    assert isinstance(bars.marker.color, str)  # one hue: the bar length already carries the count
    assert not brands.figure.layout.showlegend
    # The chart is cut to the top rows; the table keeps all of them.
    assert len(brands.table) == len(charts.counts(charts.lots_subset(bundle.lots, "cars"), by["brand"]))
    assert "Brand" in brands.table.columns and "Share of lots" in brands.table.columns
    # An ordered scale runs along the bottom instead, so its sequence reads left to right.
    years = charts.count_panel(charts.lots_subset(bundle.lots, "cars"), by["year"])
    assert years.figure.data[0].orientation != "h"
    assert years.figure.layout.xaxis.type == "category"
    ranges = charts.price_ranges(charts.lots_subset(bundle.lots, "motorcycles"), by["grade"])
    prices = charts.price_panel(charts.lots_subset(bundle.lots, "motorcycles"), by["grade"])
    # One box per grade, plus the single hover layer that answers for all of them.
    assert len(prices.figure.data) == len(ranges) + 1
    assert prices.figure.layout.yaxis.title.text == charts.PRICE_UNIT  # vertical: price on the y-axis
    assert list(prices.table.columns)[:3] == ["Grade", "Lots", "Lowest"]
    # The whiskers are the 5th and 95th percentile, and say so rather than claiming to be the extremes.
    box = prices.figure.data[0]
    assert box.lowerfence[0] == pytest.approx(ranges["p5"].iloc[0])
    assert box.upperfence[0] == pytest.approx(ranges["p95"].iloc[0])
    assert box.hoverinfo == "skip"
    assert "5th to 95th" in prices.figure.data[-1].hovertemplate
    assert prices.note == ""


def test_the_export_carries_the_ibid_panels(bundle):
    built = dict((dataset.key, items) for dataset, items in charts.default_charts(bundle))
    panels = built["ibid"]
    assert [panel.title for panel in panels] == [
        "Lots in auction and lots sold each week, Cars",
        "Lots by brand, Cars",
        "Listed price by brand, Cars",
        "Lots in auction and lots sold each week, Motorcycles",
        "Lots by brand, Motorcycles",
        "Listed price by brand, Motorcycles",
    ]
    assert all(isinstance(panel, charts.Panel) for panel in panels)


def test_the_second_layer_narrows_to_one_brand_or_model(bundle):
    by = charts.BY_BREAKDOWN
    cars = charts.lots_subset(bundle.lots, "cars")
    toyota = charts.narrowed(bundle.lots, "cars", by["brand"], "TOYOTA")
    assert 0 < len(toyota) < len(cars)
    assert set(toyota["brand"]) == {"TOYOTA"}
    avanza = charts.narrowed(bundle.lots, "cars", by["model"], "TOYOTA AVANZA")
    assert set(charts.family(avanza)) == {"TOYOTA AVANZA"}
    assert len(avanza) < len(toyota)
    # No name given means the whole category, which is what the top layer shows.
    assert len(charts.narrowed(bundle.lots, "cars", by["brand"])) == len(cars)
    # Within one model, the layer below is grade or year rather than the name again.
    years = charts.counts(avanza, by["year"])
    assert years["label"].is_monotonic_increasing and len(years) > 1
    assert years["lots"].sum() == len(avanza)


def test_only_brands_and_models_worth_opening_are_offered(bundle):
    by = charts.BY_BREAKDOWN
    cars = charts.lots_subset(bundle.lots, "cars")
    brands = charts.drillable(cars, by["brand"])
    assert brands[0] == "TOYOTA"  # most lots first
    tally = charts.counts(cars, by["brand"]).set_index("label")["lots"]
    assert all(tally[name] >= charts.MIN_PRICED_LOTS for name in brands)
    assert set(brands) < set(tally.index)  # the long tail is left out
    assert "TOYOTA AVANZA" in charts.drillable(cars, by["model"])


def test_a_scoped_panel_names_what_it_narrowed_to(bundle):
    by = charts.BY_BREAKDOWN
    avanza = charts.narrowed(bundle.lots, "cars", by["model"], "TOYOTA AVANZA")
    panel = charts.price_panel(avanza, by["grade"], scope="TOYOTA AVANZA")
    assert panel.title == "Listed price by grade, TOYOTA AVANZA"
    assert "avanza" in panel.key and panel.unit == charts.PRICE_UNIT
    assert charts.count_panel(avanza, by["year"], scope="TOYOTA AVANZA").title == "Lots by model year, TOYOTA AVANZA"
    # Unscoped, the same builder keeps the plain title.
    assert charts.count_panel(charts.lots_subset(bundle.lots, "cars"), by["brand"]).title == "Lots by brand"


def test_a_cut_that_narrows_everything_away_says_so(bundle):
    by = charts.BY_BREAKDOWN
    empty = charts.narrowed(bundle.lots, "cars", by["brand"], "NO SUCH BRAND")
    assert empty.empty
    panel = charts.price_panel(empty, by["grade"], scope="NO SUCH BRAND")
    assert panel.table.empty
    assert [note.text for note in panel.figure.layout.annotations] == ["No grades here with 8 lots or more"]
    counted = charts.count_panel(empty, by["grade"], scope="NO SUCH BRAND")
    assert [note.text for note in counted.figure.layout.annotations] == ["No lots to count"]


def test_the_weekly_panel_pairs_lots_in_auction_with_lots_sold(bundle):
    panel = charts.weekly_panel(bundle.lots, "cars")
    assert panel.title == "Lots in auction and lots sold each week" and panel.unit == "lots"
    weekly = transform.weekly_lots(charts.lots_subset(bundle.lots, "cars", sold_only=False), reach_of=bundle.lots)
    traces = {trace.name: trace for trace in panel.figure.data}
    assert set(traces) == set(charts.WEEKLY_LABELS)
    listed, sold = traces["Lots in auction"], traces["Lots sold"]
    assert list(listed.y) == [int(n) for n in weekly["lots"]]
    assert list(sold.y) == [int(n) for n in weekly["sold"]]
    # One axis, both counts in lots, and the gap between them washed in.
    assert "yaxis2" not in panel.figure.layout
    assert listed.fill == "tonexty" and sold.fill is None
    # Sold is drawn first and lots in auction dashed over it, so the weeks where
    # the two meet still show both lines; the legend still reads the other way.
    assert [trace.name for trace in panel.figure.data] == ["Lots sold", "Lots in auction"]
    assert listed.line.dash == "dash" and sold.line.dash == "solid"
    assert panel.figure.layout.legend.traceorder == "reversed"
    assert panel.figure.layout.showlegend
    # A week a scrape saw only in part is drawn hollow, and the note says what hollow means.
    hollow = theme.CHROME["light"]["surface"]
    assert [colour == hollow for colour in listed.marker.color] == list(~weekly["complete"].astype(bool))
    assert "Hollow markers" in panel.note
    # Sold is ibid's own label, and the note names it.
    assert "Terjual (sold)" in panel.note


def test_the_weekly_table_carries_the_share_sold(bundle):
    panel = charts.weekly_panel(bundle.lots, "motorcycles")
    weekly = transform.weekly_lots(charts.lots_subset(bundle.lots, "motorcycles", sold_only=False), reach_of=bundle.lots)
    assert list(panel.table.columns) == [
        "Auction week",
        "Lots in auction",
        "Lots sold",
        "Share sold",
    ]
    assert len(panel.table) == len(weekly)
    # The share is the one number the two lines do not give a reader directly.
    assert list(panel.table["Share sold"]) == [
        f"{sold / listed * 100:.0f}%" for listed, sold in zip(weekly["lots"], weekly["sold"])
    ]
    # Most settled weeks sold every lot, and the ones that did not are the lots
    # that left the site before a scrape could see them sold.
    whole = weekly["complete"].astype(bool).to_numpy()
    settled = panel.table[whole]
    assert (settled["Share sold"] == "100%").sum() > len(settled) / 2


def test_the_weekly_panel_survives_a_category_with_no_lots(bundle):
    empty = bundle.lots.head(0)
    panel = charts.weekly_panel(empty, "cars")
    assert [note.text for note in panel.figure.layout.annotations] == ["No auction weeks on file"]
    assert panel.table.empty and not panel.figure.layout.showlegend


# ---------------------------------------------------------------------------
# BPS inflation


ALL_EIGHT = [
    "Headline, year-on-year", "Headline, month-on-month",
    "Core, year-on-year", "Core, month-on-month",
    "Administered prices, year-on-year", "Administered prices, month-on-month",
    "Volatile food, year-on-year", "Volatile food, month-on-month",
]


def test_inflation_chart_offers_four_kinds_on_both_measures(inflation):
    # Opens on the four year-on-year rates.
    default = charts.inflation_chart(inflation)
    names = ["Headline, year-on-year", "Core, year-on-year", "Administered prices, year-on-year", "Volatile food, year-on-year"]
    assert [trace.name for trace in default.figure.data] == names
    assert list(default.table["Series"]) == names
    assert default.figure.layout.showlegend and default.unit == "percent" and default.decimals == 2
    # All eight, kind by kind.
    every = charts.inflation_chart(inflation, measures=charts.INFLATION_SERIES)
    assert [trace.name for trace in every.figure.data] == ALL_EIGHT and len(every.table) == 8
    # Each kind keeps one colour; month-on-month is the dotted line.
    traces = {trace.name: trace for trace in every.figure.data}
    for kind in ("Headline", "Core", "Administered prices", "Volatile food"):
        yearly, monthly = traces[f"{kind}, year-on-year"], traces[f"{kind}, month-on-month"]
        assert yearly.line.color == monthly.line.color and yearly.line.dash == "solid" and monthly.line.dash == "dot"
    assert len({traces[f"{kind}, year-on-year"].line.color for kind in ("Headline", "Core", "Administered prices", "Volatile food")}) == 4
    # Headline is BPS's on both measures; the components' month-on-month rates are BI's as published.
    frame = charts.inflation_frame(inflation)
    assert frame["yoy"].equals(inflation.national["yoy"].reindex(frame.index))
    assert frame.loc["2024-03-01", "core_mtm"] == pytest.approx(inflation.components.loc["2024-03-01", "core"])
    assert frame.loc["2024-03-01", "volatile_mtm"] == pytest.approx(inflation.components.loc["2024-03-01", "volatile"])
    # One line on its own, from a year: the table still keeps every month, and the colour does not move.
    one = charts.inflation_chart(inflation, measures=["core_mtm"], since_year=2024)
    assert [trace.name for trace in one.figure.data] == ["Core, month-on-month"] and not one.figure.layout.showlegend
    assert min(one.figure.data[0].x) >= pd.Timestamp("2024-01-01")
    assert one.figure.data[0].line.color == traces["Core, month-on-month"].line.color


def test_year_on_year_compounds_twelve_monthly_rates():
    index = pd.date_range("2020-01-01", periods=14, freq="MS", name="date")
    steady = transform.year_on_year(pd.Series(1.0, index=index))
    # One percent a month for a year is 12.68%, not 12%; the first eleven months have no rate.
    assert steady.index[0] == pd.Timestamp("2020-12-01") and len(steady) == 3
    assert steady.iloc[0] == pytest.approx((1.01 ** 12 - 1) * 100)
    # Falls and rises offset as price levels do: +10% then -10% leaves prices 1% lower.
    swing = transform.year_on_year(pd.Series([10.0, -10.0] + [0.0] * 10, index=index[:12]))
    assert swing.iloc[0] == pytest.approx(-1.0)
    # A month missing at source blanks every twelve-month span that would include it.
    gap = transform.year_on_year(pd.Series(1.0, index=index).drop(index[12]))
    assert list(gap.index) == [pd.Timestamp("2020-12-01")]
    assert transform.year_on_year(pd.Series(dtype=float)).empty


def test_component_year_on_year_rates_match_the_rates_bank_indonesia_reports(inflation):
    """December rates from BI's annual reporting (recalled, not looked up for this test); the compounded
    figure is within rounding of each."""
    frame = charts.inflation_frame(inflation)
    reported = {
        "volatile_yoy": {2010: 17.74, 2013: 11.83, 2014: 10.88, 2017: 0.71, 2019: 4.30, 2020: 3.62, 2021: 3.20,
                         2022: 5.61, 2023: 6.73, 2024: 0.12},
        "core_yoy": {2019: 3.02, 2022: 3.36, 2023: 1.80, 2024: 2.26},
        "administered_yoy": {2019: 0.51, 2022: 13.34, 2023: 1.72, 2024: 0.56},
    }
    for column, rates in reported.items():
        yoy = frame[column].dropna()
        kind = column.removesuffix("_yoy")
        assert yoy.index[0] == pd.Timestamp("2009-12-01") and yoy.index[-1] == inflation.components[kind].dropna().index[-1]
        for year, rate in rates.items():
            assert yoy.loc[f"{year}-12-01"] == pytest.approx(rate, abs=0.03), (column, year)
    # The same compounding gives back the headline rate on file before BPS's published one takes over, and
    # stays within 0.3 points of the published one after that.
    headline = transform.year_on_year(inflation.national["mtm"])
    both = headline.to_frame("compounded").join(inflation.national["yoy"], how="inner").dropna()
    apart = (both["compounded"] - both["yoy"]).abs()
    before = apart.index < inflation.published_from
    assert before.sum() > 160 and apart[before].max() < 0.01 and apart[~before].max() < 0.3


def test_province_table_pins_indonesia_and_sides_each_cell_against_it(inflation):
    table = charts.province_table(inflation)
    assert table.columns[0] == "Region" and table.columns[1] == "Nov 2026" and table.columns[2] == "Oct 2026"
    assert table.shape == (39, 36)
    assert table.iloc[0]["Region"] == "Indonesia"
    rates = table.set_index("Region")["Nov 2026"]
    assert rates.iloc[1:].is_monotonic_decreasing  # hottest province first
    assert rates["Sulawesi Utara"] == pytest.approx(7.47) and rates["DKI Jakarta"] == pytest.approx(2.26)
    verdict = charts.province_vs_national(table)
    assert verdict.shape == table.shape and (verdict["Region"] == charts.LEVEL_WITH).all()
    assert (verdict.iloc[0] == charts.LEVEL_WITH).all()  # Indonesia is never above or below itself
    by_region = verdict.set_index(table["Region"])
    assert by_region.loc["Sulawesi Utara", "Nov 2026"] == charts.ABOVE
    assert by_region.loc["DKI Jakarta", "Nov 2026"] == charts.BELOW
    # Red is strictly above Indonesia's rate for that month, green strictly below.
    months = [c for c in table.columns if c != "Region"]
    rates = table[months].astype(float)
    provinces, national = rates.iloc[1:], rates.iloc[0]
    assert ((verdict[months].iloc[1:] == charts.ABOVE) == provinces.gt(national, axis=1)).all().all()
    assert ((verdict[months].iloc[1:] == charts.BELOW) == provinces.lt(national, axis=1)).all().all()
    # A province exactly on Indonesia's rate is neither red nor green (12 such cells in 2024).
    assert ((verdict[months].iloc[1:] == charts.LEVEL_WITH) == provinces.eq(national, axis=1)).all().all()
    assert (verdict[months].iloc[1:] == charts.LEVEL_WITH).sum().sum() == 12
    # The cells are styled as the legend says: red, green, and white when level; Indonesia plain.
    styles = charts.province_cell_styles(table)
    assert styles.shape == table.shape and (styles["Region"] == "").all() and (styles.iloc[0] == "").all()
    by_cell = styles[months].iloc[1:]
    assert (by_cell.eq("background-color: #ffffff; color: black") == provinces.eq(national, axis=1)).all().all()
    red = by_cell.apply(lambda column: column.str.contains(charts.VERDICT_COLOUR[charts.ABOVE]))
    green = by_cell.apply(lambda column: column.str.contains(charts.VERDICT_COLOUR[charts.BELOW]))
    assert (red == provinces.gt(national, axis=1)).all().all()
    assert (green == provinces.lt(national, axis=1)).all().all()
    since = charts.province_table(inflation, since_year=2026)
    assert all(column.endswith("2026") for column in since.columns if column != "Region")


def test_province_latest_months_are_the_newest_columns(inflation):
    table = charts.province_table(inflation)
    assert charts.province_latest_months(table, 3) == ["Nov 2026", "Oct 2026", "Sep 2026"]
    assert len(charts.province_latest_months(table, 60)) == 35       # never more than the file holds


def test_province_legend_shows_each_colour_with_its_meaning():
    for palette in ("light", "dark"):
        legend = charts.province_legend_html(palette)
        # In the order red, green, white, each swatch in the colour the table uses for it.
        colours = [charts.VERDICT_COLOUR[charts.ABOVE], charts.VERDICT_COLOUR[charts.BELOW], charts.LEVEL_COLOUR]
        positions = [legend.index(f"background:{colour}") for colour in colours]
        assert positions == sorted(positions)
        assert legend.index("<b>Red:</b>") < legend.index("<b>Green:</b>") < legend.index("<b>White:</b>")
        # The white swatch is outlined so it shows on a white page.
        assert legend.count(f"border:1px solid {theme.CHROME[palette]['axis']}") == 3


def test_province_panel_colours_the_bars_by_side(inflation):
    panel = charts.province_panel(inflation)
    assert panel.title.endswith("Nov 2026")
    bar = panel.figure.data[0]
    colours = dict(zip(bar.y, bar.marker.color))
    assert colours["Sulawesi Utara"] == theme.STATUS["stale"]
    assert colours["DKI Jakarta"] == theme.STATUS["fresh"]
    assert colours["Indonesia"] == theme.STATUS["no data"]
    assert "above the national level" in panel.note and "below the national level" in panel.note
    assert list(panel.table.columns) == ["Region", "Year-on-year (Nov 2026)", "vs Indonesia"]
    assert panel.table.iloc[0]["vs Indonesia"] == "" and panel.table.iloc[1]["vs Indonesia"] == "+4.46 pts"


def test_the_seki_page_is_dated_by_its_own_figures_not_the_deposits_in_the_same_file(bundle):
    seki = catalogue.BY_KEY["seki"]
    gdp, deposits = (charts.latest_observation(bundle, seki, [catalogue.group("seki", key)]) for key in ("gdp_constant", "deposits"))
    assert charts.latest_observation(bundle, seki) == gdp != deposits


def test_the_budget_share_charts_have_distinct_hues_and_a_scaled_axis(bundle):
    chart = charts.group_chart(bundle.series, catalogue.group("consumer_survey", "share_consumption"))
    colours = [trace.line.color for trace in chart.figure.data]
    assert len(set(colours)) == len(colours) == 6 and colours[0] == theme.CHROME["light"]["primary"]
    assert chart.figure.layout.yaxis.rangemode == "normal" and chart.figure.layout.showlegend
    confidence = charts.group_chart(bundle.series, catalogue.group("consumer_survey", "confidence"))
    assert confidence.figure.layout.yaxis.rangemode == "tozero"  # the other charts are untouched
