"""PIHPS weekly food prices: one chart, market and commodity selectable."""

from __future__ import annotations

import streamlit as st

from .. import catalogue, charts, data, ui

KEY = "pihps"


def render() -> None:
    dataset = catalogue.BY_KEY[KEY]
    bundle = ui.bundle()
    pihps = bundle.pihps
    ui.page_header(dataset, charts.latest_observation(bundle, dataset))

    rows = data.pihps_commodities(pihps)
    commodities = rows["commodity"].tolist()
    # English names on screen; BI's Indonesian ones stay the keys underneath.
    indent = {
        row.commodity: charts.pihps_label(row.commodity)
        if row.level == 1
        else f"   ↳ {charts.pihps_label(row.commodity)}"
        for row in rows.itertuples()
    }

    # One bordered bar, as on every other page: what to show along the top,
    # and the long commodity list on its own row underneath rather than
    # squeezed in beside the rest.
    with st.container(border=True):
        left, right = st.columns([6, 2], vertical_alignment="bottom")
        # "Market" is already in the control's own label, and repeating it in
        # every option pushed the last one off the end of the cell.
        market = ui.choice(
            left,
            "Market level",
            list(data.MARKETS),
            f"{KEY}:market",
            format_func=lambda name: name.replace(" Market", ""),
        )
        since = ui.since_control(right, "From", ui.years_available(pihps["week"].drop_duplicates()), f"{KEY}:since")
        chosen = st.multiselect(
            "Commodities",
            options=commodities,
            default=[c for c in charts.PIHPS_DEFAULT if c in commodities],
            format_func=lambda c: indent[c],
            key=f"{KEY}:commodities",
        )
    if not chosen:
        st.info("Pick at least one commodity.")
        return
    if len(chosen) > 8:
        st.caption("Varieties share their group's colour and differ by dash; click a legend entry to isolate one.")
    chart = charts.pihps_chart(
        pihps, market=market, commodities=chosen, since_year=since, palette=ui.palette()
    )
    ui.show_chart(chart, f"{KEY}:{market}")
