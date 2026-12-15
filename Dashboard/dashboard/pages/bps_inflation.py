"""BPS inflation: the rates by kind, and the province table.

Two tabs, each with its own bordered filter bar.  The first draws headline,
core, administered prices and volatile food inflation, each year-on-year and
month-on-month, together or one at a time; headline is BPS's, the other three
are Bank Indonesia's components, whose year-on-year rates are compounded from
the monthly ones.  The second gives the provinces' year-on-year rates month by
month: red where a province runs above the national rate, green where it runs
below, white where it is level, with a button per month to hide or show its
column.  The Show-as switch the other pages carry is left out, since a
percentage change of a rate says nothing.
"""

from __future__ import annotations

import streamlit as st

from .. import catalogue, charts, data, ui

KEY = charts.INFLATION_KEY
#: Rows of the province table are 35px tall in Streamlit's grid; the table
#: shows every region rather than hiding most behind an inner scrollbar.
ROW_PX = 35
HEADER_PX = 38
TABS = ("Overall", "Provinces")
#: The province table's shortcuts: show only the newest this many months.
RECENT = {"Last 6 months": 6, "Last 1 year": 12, "Last 3 years": 36, "Last 5 years": 60}


def render() -> None:
    dataset = catalogue.BY_KEY[KEY]
    bundle = ui.bundle()
    inflation = bundle.inflation
    ui.page_header(dataset, charts.latest_observation(bundle, dataset))

    headline, provinces = st.tabs(list(TABS))
    with headline:
        _headline(inflation)
    with provinces:
        _provinces(inflation)


def _headline(inflation: data.Inflation) -> None:
    st.subheader("Inflation")
    with st.container(border=True):
        left, right = st.columns([6, 2], vertical_alignment="bottom")
        measures = left.multiselect(
            "Series",
            options=list(charts.INFLATION_SERIES),
            default=list(charts.INFLATION_DEFAULT),
            format_func=lambda m: charts.INFLATION_LABELS[m],
            key=f"{KEY}:headline:series",
            help=(
                "Any of the rates on its own, or together on the one axis: each kind has one colour, "
                "month-on-month dotted. Headline inflation is BPS's. Core, administered prices and volatile food "
                "are Bank Indonesia's components, published month-on-month; their year-on-year rates are worked "
                "out here by compounding the twelve monthly rates."
            ),
        )
        since = ui.since_control(right, "From", ui.years_available(inflation.national.index), f"{KEY}:headline:since")
    if not measures:
        st.info("Pick at least one series.")
        return
    chart = charts.inflation_chart(inflation, measures=measures, since_year=since, palette=ui.palette())
    ui.show_chart(chart, f"{KEY}:headline")


def _month_key(year: int) -> str:
    return f"{KEY}:provinces:months:{year}"


def _show_months(by_year: dict[int, list[str]], shown: list[str]) -> None:
    """Set every year's buttons at once: a callback, so it runs before the buttons are drawn."""
    for year, months in by_year.items():
        st.session_state[_month_key(year)] = [month for month in months if month in shown]


def _provinces(inflation: data.Inflation) -> None:
    st.subheader("Year-on-year inflation by province")
    with st.container(border=True):
        (left,) = st.columns([2])
        since = ui.since_control(left, "From", ui.years_available(inflation.provinces.index), f"{KEY}:provinces:since")
        table = charts.province_table(inflation, since_year=since)
        by_year = charts.province_months_by_year(table)
        # One row of buttons per year, a button per month: click a month to hide or show its column.
        for year, months in by_year.items():
            key = _month_key(year)
            if key not in st.session_state or not set(st.session_state[key]) <= set(months):
                st.session_state[key] = list(months)
            st.pills(
                str(year), months, selection_mode="multi", key=key, format_func=lambda month: month[:3],
                help="Click a month to hide or show its column." if year == next(iter(by_year)) else None,
            )
        every = [month for months in by_year.values() for month in months]
        with st.container(horizontal=True):
            for label, count in RECENT.items():
                st.button(
                    label, key=f"{KEY}:provinces:last:{count}", on_click=_show_months,
                    args=(by_year, charts.province_latest_months(table, count)),
                )
            st.button("All months", key=f"{KEY}:provinces:all", on_click=_show_months, args=(by_year, every))
    if table.empty or table.shape[1] < 2:
        st.info("No province figures in this range.")
        return
    chosen = {month for year in by_year for month in st.session_state.get(_month_key(year), [])}
    shown = [column for column in table.columns if column != charts.REGION and column in chosen]
    if not shown:
        st.info("Pick at least one month.")
        return
    st.html(charts.province_legend_html(ui.palette()))
    months = [column for column in table.columns if column != charts.REGION]
    styles = charts.province_cell_styles(table)
    styled = (
        table.style.apply(lambda _: styles, axis=None)
        .format(f"{{:.{charts.INFLATION_DECIMALS}f}}", subset=months, na_rep="–")
    )
    st.dataframe(
        styled,
        hide_index=True,
        width="stretch",
        height=HEADER_PX + ROW_PX * len(table),
        column_config={charts.REGION: st.column_config.TextColumn(charts.REGION, pinned=True)},
        column_order=[charts.REGION, *shown],
        key=f"{KEY}:provinces:table",
    )

