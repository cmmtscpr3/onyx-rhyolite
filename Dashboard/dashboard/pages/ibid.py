"""ibid vehicle auctions: how much was put up and sold, and at what listed price.

Each category opens with the lots it put into auction week by week against the
ones it sold, then a filter bar and two layers of breakdown.  The top layer is
what the vehicle is called; open one brand or model up and the layer below
shows what its condition and its age do to the price.  Only one layer is on
screen at a time, because showing every cut at once was the quickest way to
make the page unreadable.
"""

from __future__ import annotations

import streamlit as st

from .. import catalogue, charts, ui

KEY = "ibid"
#: The two answers the lots filter takes; the first is what a page opens on.
ALL_LOTS, SOLD_LOTS = "All lots", "Sold lots"


def render() -> None:
    dataset = catalogue.BY_KEY[KEY]
    bundle = ui.bundle()
    lots = bundle.lots
    ui.page_header(dataset, charts.latest_observation(bundle, dataset))

    categories = list(charts.CATEGORY_LABEL)
    for tab, category in zip(st.tabs([charts.CATEGORY_LABEL[key] for key in categories]), categories):
        with tab:
            _category(lots, category)


def _breakdown(container, label: str, specs, key: str, **kwargs) -> charts.Breakdown:
    """One of the breakdowns, picked by its label."""
    labels = [spec.label for spec in specs]
    return specs[labels.index(ui.choice(container, label, labels, key, **kwargs))]


def _filters(lots, category: str) -> tuple[charts.Breakdown, str, charts.Breakdown, bool]:
    """The one bar that scopes everything below it, read left to right.

    Four cells of equal weight: what to break the lots down by, which one of
    them to open up, what to cut that one by, and which auctions count.  The
    last is read before the second, because which brands are worth opening
    depends on it.
    """
    with st.container(border=True):
        naming, within, layer, auctions = st.columns(4, vertical_alignment="bottom")
        top = _breakdown(naming, "Break down by", charts.TOP_BREAKDOWNS, f"{KEY}:{category}:top")
        sold_only = (
            ui.choice(
                auctions,
                "Lots",
                [ALL_LOTS, SOLD_LOTS],
                f"{KEY}:{category}:sold",
                help=(
                    "Sold lots keeps only the lots ibid marks Terjual (sold) or prices in orange; All lots also counts the ones "
                    "still to be auctioned and the ones that did not sell. Everything below this bar is scoped by it."
                ),
            )
            == SOLD_LOTS
        )
        whole = charts.narrowed(lots, category, top, sold_only=sold_only)
        scope = within.selectbox(
            "Within",
            ["", *charts.drillable(whole, top)],
            format_func=lambda value: f"All {top.noun}" if not value else value,
            key=f"{KEY}:{category}:{top.key}:scope",
            help=(
                f"Open one up for the layer below it. Only {top.noun} with at least {charts.MIN_PRICED_LOTS} lots "
                "are offered, because a smaller one has nothing left to say once it is cut again."
            ),
        )
        second = _breakdown(
            layer, "then by", charts.SECOND_BREAKDOWNS, f"{KEY}:{category}:second", disabled=not scope
        )
    return top, scope, second, sold_only


def _category(lots, category: str) -> None:
    palette = ui.palette()
    ui.show_panel(charts.weekly_panel(lots, category, palette=palette), f"{KEY}:{category}:weekly")

    top, scope, second, sold_only = _filters(lots, category)
    subset = charts.narrowed(lots, category, top, scope, sold_only=sold_only)
    spec = second if scope else top
    # The statistics count every lot in scope, whichever way the Lots filter
    # is set: it scopes the charts below, not these.  A brand or model opened
    # up still narrows them, so they answer for that brand or model.
    every_lot = charts.narrowed(lots, category, top, scope, sold_only=False)
    sold = every_lot[every_lot["sold"]]
    # A lot still to be auctioned has not failed to sell: the share is of the lots whose day had passed
    # when the site was last read.
    held = every_lot[every_lot["auction_date"] < lots["first_seen"].max().normalize()]
    noun = "car" if category == "cars" else "motorcycle"
    first, other, third, fourth = st.columns(4)
    first.metric(
        "Lots Listed",
        f"{len(every_lot):,}",
        help=f"Every {noun} lot on file, including the {len(every_lot) - len(held):,} not yet auctioned when the site was last read",
    )
    other.metric(f"Number of unique {noun} plates sold", f"{sold['plate'].nunique():,}")
    third.metric(
        "Median Sold Price",
        f"Rp {sold['price_idr'].median() / 1e6:,.1f} Million" if not sold.empty else "–",
        help="The median price shown on the sold lots' cards: the listed price, not a confirmed hammer price",
    )
    fourth.metric(
        f"Percentage of {noun}s sold",
        f"{held['sold'].mean():.0%}" if not held.empty else "–",
        help=(
            "Sold lots as a percentage of the lots already auctioned when the site was last read. A lot is sold when "
            "ibid marks it Terjual (sold) or prices it in orange"
        ),
    )

    key = f"{KEY}:{category}:{top.key}:{spec.key}:{scope or 'all'}"
    ui.show_panel(charts.count_panel(subset, spec, scope=scope, palette=palette), f"{key}:lots")
    ui.show_panel(charts.price_panel(subset, spec, scope=scope, palette=palette), f"{key}:price")
