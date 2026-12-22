"""From loaded data and a reader's choices to a finished chart.

Nothing here imports Streamlit, so the same functions serve the app, the
offline export and the tests.  A :class:`Chart` is a figure plus the table of
latest values that sits under it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Sequence

import pandas as pd
import plotly.graph_objects as go

from . import catalogue, data, figures, theme, transform
from .catalogue import Annotation, Dataset, Group
from .transform import LEVEL


@dataclass
class Bundle:
    """Everything the tracker reads, loaded once."""

    series: pd.DataFrame
    pihps: pd.DataFrame
    lots: pd.DataFrame
    fingerprint: data.Fingerprint
    inflation: data.Inflation


def load_bundle() -> Bundle:
    return Bundle(
        series=data.load_series(),
        pihps=data.load_pihps(),
        lots=data.load_lots(),
        fingerprint=data.fingerprint(),
        inflation=data.load_bps_inflation(),
    )


@dataclass
class Chart:
    key: str
    title: str
    unit: str
    figure: go.Figure
    #: Latest value per series, always on levels whatever the chart shows.
    table: pd.DataFrame
    frequency: str = ""
    note: str = ""
    mode: str = LEVEL
    #: The sub-heading the chart's group sits under on its page.
    heading: str = ""
    #: Decimals in the table and hover, when the publisher's own precision
    #: should be kept rather than read off the magnitude.
    decimals: int | None = None
    #: ``"up"`` or ``"down"``: the direction whose change the table draws red.
    worse_when: str = ""


# ---------------------------------------------------------------------------
# Long series groups


#: The household budget share charts, whose lines run close together: hues that are far apart, and an
#: axis scaled to the values.
BUDGET_GROUPS = frozenset({"share_consumption", "share_loan_instalment", "share_saving"})
#: The five expenditure brackets, lowest first.  Neighbours on the chart get hues that are far apart; all
#: respondents, the reference, is in ink.
BUDGET_HUES = ("orange", "blue", "red", "green", "violet")


def group_colours(group: Group, palette: str = "light") -> dict[str, str]:
    """A colour per series, fixed whatever is selected."""
    if group.key not in BUDGET_GROUPS:
        return theme.colour_map(group.series, palette)
    everyone, *brackets = group.series
    hues = theme.DISTINCT[palette]
    return {everyone: theme.CHROME[palette]["primary"], **{s: hues[h] for s, h in zip(brackets, BUDGET_HUES)}}


def group_chart(
    series: pd.DataFrame,
    group: Group,
    *,
    selected: Sequence[str] | None = None,
    mode: str = LEVEL,
    since_year: int | None = None,
    annotations: Sequence[Annotation] = (),
    palette: str = "light",
    title: str | None = None,
) -> Chart:
    chosen = set(selected if selected is not None else group.shown)
    ids = [sid for sid in group.series if sid in chosen]
    frame = data.wide(series, ids)
    # The group's own frequency, not the selection's: deselecting a series
    # must not change what the y-axis means.
    frequency = data.frequency_of(series, group.series)
    shown = transform.show_as(transform.since(frame, since_year), mode, frequency)
    figure = figures.line_chart(
        shown,
        labels=group.labels,
        unit=group.unit,
        colours=group_colours(group, palette),
        fitted=group.key in BUDGET_GROUPS,
        dashes=theme.dash_map(group.series),
        mode=mode,
        markers=group.markers,
        annotations=annotations,
        palette=palette,
        title=title,
    )
    table = transform.latest_table(frame, frequency, group.labels, group.unit)
    return Chart(
        group.key,
        group.title,
        group.unit,
        figure,
        table,
        frequency,
        group.note,
        mode,
        group.heading,
        worse_when=catalogue.WORSE_WHEN.get(group.key, ""),
    )


# ---------------------------------------------------------------------------
# PIHPS

#: English names for the PIHPS commodities, for display only: the data, the
#: collector and every key stay in Bank Indonesia's Indonesian.  The ten foods
#: are named as BI's own English inflation releases name them -- "shallots",
#: "bird's eye chili", "purebred chicken eggs", "broiler chicken meat",
#: "cooking oil", "granulated sugar" -- spelt "chilli" here.  Each variety adds
#: the qualifier its Indonesian name carries, read against the PIHPS FAQ's
#: description of it; that is also why the top rice tier, "Super" on BI's
#: tables, is "premium", which is what the FAQ calls it.
PIHPS_ENGLISH: dict[str, str] = {
    "Beras": "Rice",
    "Beras Kualitas Bawah I": "Rice, low quality I",
    "Beras Kualitas Bawah II": "Rice, low quality II",
    "Beras Kualitas Medium I": "Rice, medium quality I",
    "Beras Kualitas Medium II": "Rice, medium quality II",
    "Beras Kualitas Super I": "Rice, premium quality I",
    "Beras Kualitas Super II": "Rice, premium quality II",
    "Daging Ayam": "Chicken meat",
    "Daging Ayam Ras Segar": "Chicken meat, broiler, fresh",
    "Daging Sapi": "Beef",
    "Daging Sapi Kualitas 1": "Beef, quality 1",
    "Daging Sapi Kualitas 2": "Beef, quality 2",
    "Telur Ayam": "Chicken eggs",
    "Telur Ayam Ras Segar": "Chicken eggs, purebred, fresh",
    "Bawang Merah": "Shallots",
    "Bawang Merah Ukuran Sedang": "Shallots, medium size",
    "Bawang Putih": "Garlic",
    "Bawang Putih Ukuran Sedang": "Garlic, medium size",
    "Cabai Merah": "Red chilli",
    "Cabai Merah Besar": "Red chilli, large",
    "Cabai Merah Keriting": "Red chilli, curly",
    "Cabai Rawit": "Bird's eye chilli",
    "Cabai Rawit Hijau": "Bird's eye chilli, green",
    "Cabai Rawit Merah": "Bird's eye chilli, red",
    "Minyak Goreng": "Cooking oil",
    "Minyak Goreng Curah": "Cooking oil, bulk",
    "Minyak Goreng Kemasan Bermerk 1": "Cooking oil, branded pack 1",
    "Minyak Goreng Kemasan Bermerk 2": "Cooking oil, branded pack 2",
    "Gula Pasir": "Granulated sugar",
    "Gula Pasir Kualitas Premium": "Granulated sugar, premium quality",
    "Gula Pasir Lokal": "Granulated sugar, local",
}


def pihps_label(commodity: str) -> str:
    """A commodity's English name, or BI's own for one new to the list."""
    return PIHPS_ENGLISH.get(commodity, commodity)


PIHPS_DEFAULT: tuple[str, ...] = (
    "Beras",
    "Daging Ayam",
    "Daging Sapi",
    "Telur Ayam",
    "Bawang Merah",
    "Bawang Putih",
    "Cabai Merah",
    "Cabai Rawit",
)
PIHPS_UNIT = "IDR per kg or litre"


#: Each food's hue.  The staples that share the crowded band around Rp 30,000-90,000 get the hues
#: furthest apart.
PIHPS_HUES: dict[str, str] = {
    "Beras": "blue",
    "Daging Ayam": "orange",
    "Daging Sapi": "green",
    "Telur Ayam": "gold",
    "Bawang Merah": "plum",
    "Bawang Putih": "teal",
    "Cabai Merah": "violet",
    "Cabai Rawit": "red",
    "Minyak Goreng": "brown",
    "Gula Pasir": "magenta",
}


def pihps_styles(commodities: pd.DataFrame, palette: str = "light") -> tuple[dict[str, str], dict[str, str]]:
    """Colour by commodity group, dash by variety, fixed for every selection.

    Each of the ten groups has a hue of its own (``PIHPS_HUES``).  Varieties
    take their group's hue with a distinct dash; the group row is solid.
    """
    hues = theme.DISTINCT[palette]
    groups = commodities.loc[commodities["level"] == 1, "commodity"].tolist()
    colours: dict[str, str] = {}
    dashes: dict[str, str] = {}
    variety_dashes = ("dash", "dot", "dashdot", "longdash", "longdashdot", "dash")
    for group_name in groups:
        hue = hues[PIHPS_HUES[group_name]] if group_name in PIHPS_HUES else theme.CHROME[palette]["muted"]
        colours[group_name] = hue
        dashes[group_name] = "solid"
        varieties = commodities.loc[
            (commodities["level"] == 2) & (commodities["group"] == group_name), "commodity"
        ].tolist()
        for position, variety in enumerate(varieties):
            colours[variety] = hue
            dashes[variety] = variety_dashes[position % len(variety_dashes)]
    return colours, dashes


def pihps_frame(pihps: pd.DataFrame, market: str, commodities: Sequence[str]) -> pd.DataFrame:
    subset = pihps[(pihps["market"] == market) & (pihps["commodity"].isin(commodities))]
    frame = subset.pivot_table(index="week", columns="commodity", values="price", aggfunc="first")
    order = [c for c in data.pihps_commodities(pihps)["commodity"] if c in frame.columns]
    return frame.reindex(columns=order).sort_index()


def pihps_chart(
    pihps: pd.DataFrame,
    *,
    market: str = "Traditional Market",
    commodities: Sequence[str] = PIHPS_DEFAULT,
    mode: str = LEVEL,
    since_year: int | None = None,
    palette: str = "light",
    title: str | None = None,
) -> Chart:
    rows = data.pihps_commodities(pihps)
    frame = pihps_frame(pihps, market, commodities)
    colours, dashes = pihps_styles(rows, palette)
    labels = {c: pihps_label(c) for c in frame.columns}
    shown = transform.show_as(transform.since(frame, since_year), mode, "weekly")
    figure = figures.line_chart(
        shown,
        labels=labels,
        unit=PIHPS_UNIT,
        fitted=True,
        colours=colours,
        dashes=dashes,
        mode=mode,
        palette=palette,
        title=title,
    )
    table = transform.latest_table(frame, "weekly", labels, PIHPS_UNIT)
    return Chart(
        key=f"pihps_{market}",
        title=f"{market}: weekly prices",
        unit=PIHPS_UNIT,
        figure=figure,
        table=table,
        frequency="weekly",
        note="Group rows (e.g. Rice) are Bank Indonesia's own price for the group, not an average worked out here.",
        mode=mode,
        worse_when=catalogue.WORSE_UP,
    )


# ---------------------------------------------------------------------------
# BPS inflation

INFLATION_KEY = "bps_inflation"
#: Rates in percent, so the tables report changes in points.
INFLATION_UNIT = "percent"
#: BPS publishes the rates to two decimals.
INFLATION_DECIMALS = 2
#: The four kinds of inflation the first tab draws: BPS's headline rate and Bank Indonesia's three
#: components of it.  Each kind is offered on both measures, year-on-year and month-on-month.
INFLATION_TYPES = {
    "headline": "Headline",
    "core": "Core",
    "administered": "Administered prices",
    "volatile": "Volatile food",
}
MEASURE_LABELS = {"yoy": "year-on-year", "mtm": "month-on-month"}


def inflation_series(kind: str, measure: str) -> str:
    """The id of one line: ``yoy`` and ``mtm`` for headline (the names of BPS's files), and
    ``core_yoy``, ``volatile_mtm`` and so on for the components."""
    return measure if kind == "headline" else f"{kind}_{measure}"


#: Every line the first tab offers, kind by kind, year-on-year first: the order they are listed in.
INFLATION_SERIES: tuple[str, ...] = tuple(
    inflation_series(kind, measure) for kind in INFLATION_TYPES for measure in MEASURE_LABELS
)
INFLATION_LABELS = {
    inflation_series(kind, measure): f"{name}, {word}"
    for kind, name in INFLATION_TYPES.items()
    for measure, word in MEASURE_LABELS.items()
}
#: Shown when the tab opens: the four kinds year-on-year, the rate people quote.
INFLATION_DEFAULT: tuple[str, ...] = tuple(inflation_series(kind, "yoy") for kind in INFLATION_TYPES)
#: One colour per kind; month-on-month is drawn dashed in the same colour as its year-on-year line.
INFLATION_DASHES = {inflation_series(kind, "mtm"): "dot" for kind in INFLATION_TYPES}
REGION = "Region"
MONTH_FORMAT = "%b %Y"
#: The province table's cell colours: the overview's own red and green, so
#: "worse than the national rate" reads the same way everywhere.
VERDICT_COLOUR = {1: theme.STATUS["stale"], -1: theme.STATUS["fresh"]}
#: A province level with the national rate is white, in either theme, as the table's legend says.
LEVEL_COLOUR = "#ffffff"
#: The province table's legend, drawn above it: each colour with what it means.
PROVINCE_LEGEND = (
    (VERDICT_COLOUR[1], "Red", "Province inflation rate is above the national level for the month."),
    (VERDICT_COLOUR[-1], "Green", "Province inflation rate is below the national level for the month."),
    (LEVEL_COLOUR, "White", "Same as national level for the month."),
)


def province_legend_html(palette: str = "light") -> str:
    """The province table's legend as a row of colour swatches, each with its meaning.

    The white swatch has an outline, so it shows on a white page as well as a dark one.
    """
    chrome = theme.CHROME[palette]
    items = "".join(
        '<span style="display:inline-flex;align-items:center;gap:6px;margin:0 20px 4px 0">'
        f'<span style="display:inline-block;width:14px;height:14px;border-radius:3px;background:{colour};'
        f'border:1px solid {chrome["axis"]}"></span>'
        f'<span><b>{name}:</b> {meaning}</span></span>'
        for colour, name, meaning in PROVINCE_LEGEND
    )
    return (
        f'<div style="font-family:{theme.FONT_FAMILY};font-size:0.875rem;line-height:1.4;color:{chrome["secondary"]};'
        f'display:flex;flex-wrap:wrap;margin:0 0 4px">{items}</div>'
    )


def inflation_frame(inflation: data.Inflation) -> pd.DataFrame:
    """Every line the first tab offers, one column each.

    Headline inflation is BPS's: month-on-month as published, year-on-year as published from January 2024
    and compounded from the monthly rates before that (``data.load_bps_inflation``).  Core, administered prices and
    volatile food are Bank Indonesia's components, which BI publishes month-on-month only; their
    year-on-year rates are the twelve monthly rates compounded (``transform.year_on_year``).
    """
    frame = inflation.national.reindex(columns=list(data.INFLATION_MEASURES))
    for kind in INFLATION_TYPES:
        if kind == "headline" or kind not in inflation.components.columns:
            continue
        monthly = inflation.components[kind].dropna()
        if monthly.empty:
            continue
        frame = frame.join(monthly.rename(inflation_series(kind, "mtm")), how="outer")
        frame = frame.join(transform.year_on_year(monthly).rename(inflation_series(kind, "yoy")), how="outer")
    return frame.reindex(columns=[column for column in INFLATION_SERIES if column in frame.columns])


def inflation_chart(
    inflation: data.Inflation,
    *,
    measures: Sequence[str] = INFLATION_DEFAULT,
    since_year: int | None = None,
    palette: str = "light",
    title: str | None = None,
) -> Chart:
    """Headline, core, administered prices and volatile food inflation, year-on-year and
    month-on-month, on one axis: one colour per kind, month-on-month dotted."""
    frame = inflation_frame(inflation)
    chosen = [column for column in INFLATION_SERIES if column in measures and column in frame.columns]
    palette_order = list(INFLATION_TYPES)
    kind_colour = theme.colour_map(palette_order, palette)
    colours = {
        inflation_series(kind, measure): kind_colour[kind] for kind in INFLATION_TYPES for measure in MEASURE_LABELS
    }
    figure = figures.line_chart(
        transform.since(frame[chosen], since_year),
        labels=INFLATION_LABELS,
        unit=INFLATION_UNIT,
        colours=colours,
        dashes=INFLATION_DASHES,
        mode=LEVEL,
        palette=palette,
        title=title,
        decimals=INFLATION_DECIMALS,
    )
    return Chart(
        key="Overall",
        title="Inflation",
        unit=INFLATION_UNIT,
        figure=figure,
        table=transform.latest_table(frame[chosen], "monthly", INFLATION_LABELS, INFLATION_UNIT),
        frequency="monthly",
        note="",
        decimals=INFLATION_DECIMALS,
        worse_when=catalogue.WORSE_UP,
    )


def province_table(inflation: data.Inflation, *, since_year: int | None = None) -> pd.DataFrame:
    """Year-on-year inflation by region: one row per region, one column per month.

    Indonesia is pinned to the top and the provinces follow in order of their
    latest rate, hottest first; the months run newest first, so the latest
    sits beside the name without scrolling.
    """
    frame = transform.since(inflation.provinces, since_year)
    if frame.empty:
        return pd.DataFrame(columns=[REGION])
    frame = frame.sort_index(ascending=False)
    latest = frame.iloc[0]
    provinces = [c for c in frame.columns if c != data.NATIONAL_COLUMN]
    provinces.sort(key=lambda c: (-latest[c] if pd.notna(latest[c]) else float("inf"), c))
    order = [data.NATIONAL_COLUMN, *provinces] if data.NATIONAL_COLUMN in frame.columns else provinces
    table = frame[order].T
    table.columns = [month.strftime(MONTH_FORMAT) for month in table.columns]
    table.insert(0, REGION, [data.province_label(c) for c in table.index])
    return table.reset_index(drop=True)


def province_latest_months(table: pd.DataFrame, count: int) -> list[str]:
    """The newest ``count`` month columns of :func:`province_table`."""
    return [c for c in table.columns if c != REGION][:count]


#: How a province's rate sits against Indonesia's in the same month.
ABOVE, BELOW, LEVEL_WITH = 1, -1, 0


def province_vs_national(table: pd.DataFrame) -> pd.DataFrame:
    """``ABOVE`` (1) where a province's rate exceeds Indonesia's in the same
    month, ``BELOW`` (-1) where it is under it, ``LEVEL_WITH`` (0) where they
    match or a value is missing.

    Same shape as :func:`province_table`; the region column and Indonesia's own
    row are ``LEVEL_WITH``.
    """
    months = [c for c in table.columns if c != REGION]
    verdict = pd.DataFrame(LEVEL_WITH, index=table.index, columns=table.columns)
    national = table[table[REGION] == data.province_label(data.NATIONAL_COLUMN)]
    if national.empty or not months:
        return verdict
    benchmark = national.iloc[0][months].astype(float)
    rates = table[months].astype(float)
    sign = rates.gt(benchmark, axis=1).astype(int) - rates.lt(benchmark, axis=1).astype(int)
    sign.loc[national.index] = LEVEL_WITH
    verdict[months] = sign
    return verdict


def province_cell_styles(table: pd.DataFrame) -> pd.DataFrame:
    """The CSS for each cell of :func:`province_table`, as its legend describes: red above the
    national rate for the month, green below, white when level with it (in either theme).

    Indonesia's own row, the region column and a month a province did not report are left plain.
    """
    verdict = province_vs_national(table)
    months = [c for c in table.columns if c != REGION]
    css = {v: f"background-color: {colour}; color: white" for v, colour in VERDICT_COLOUR.items()}
    css[LEVEL_WITH] = f"background-color: {LEVEL_COLOUR}; color: black"
    styles = pd.DataFrame("", index=table.index, columns=table.columns)
    reported = table[months].astype(float).notna()
    reported.loc[table[REGION] == data.province_label(data.NATIONAL_COLUMN)] = False
    styles[months] = verdict[months].map(lambda v: css.get(v, "")).where(reported, "")
    return styles


def province_panel(inflation: data.Inflation, *, palette: str = "light") -> Panel:
    """The latest month's year-on-year rate by region, ranked, for the export.

    The app shows the month-by-month table with its cells coloured; the
    offline file has no styled table, so it carries the ranking instead, in
    the same colours: red above Indonesia, green below, grey for Indonesia and for a
    province at the same rate (a white bar would vanish on the page).
    """
    table = province_table(inflation)
    months = [c for c in table.columns if c != REGION]
    month = months[0] if months else ""
    verdict = province_vs_national(table)[month] if month else pd.Series(dtype=int)
    values = table[month].astype(float) if month else pd.Series(dtype=float)
    national = table[REGION] == data.province_label(data.NATIONAL_COLUMN)
    colours = [theme.STATUS["no data"] if is_national else VERDICT_COLOUR.get(v, theme.STATUS["no data"]) for v, is_national in zip(verdict, national)]
    figure = figures.count_bar(
        list(table[REGION]),
        list(values),
        text=[transform.format_number(v, INFLATION_UNIT, INFLATION_DECIMALS) for v in values],
        hovertemplate="%{y}<br>%{x:.2f}% year-on-year<extra></extra>",
        colour=colours,
        empty="No province figures on file",
        palette=palette,
    )
    benchmark = float(values[national].iloc[0]) if national.any() and month else float("nan")
    shown = pd.DataFrame(
        {
            REGION: table[REGION],
            f"Year-on-year ({month})" if month else "Year-on-year": values.map(
                lambda v: transform.format_number(v, INFLATION_UNIT, INFLATION_DECIMALS)
            ),
            "vs Indonesia": values.map(lambda v: transform.format_change(v - benchmark, INFLATION_UNIT, INFLATION_DECIMALS)),
        }
    )
    if national.any():
        shown.loc[national, "vs Indonesia"] = ""
    return Panel(
        key="provinces",
        title=f"Year-on-year inflation by province, {month}" if month else "Year-on-year inflation by province",
        figure=figure,
        table=shown,
        note=(
            "Red: Province inflation rate is above the national level for the month. "
            "Green: Province inflation rate is below the national level for the month. "
            "Grey: Indonesia, or a province at the same rate."
        ),
        unit=INFLATION_UNIT,
    )


# ---------------------------------------------------------------------------
# ibid lots

CATEGORY_LABEL = {"cars": "Cars", "motorcycles": "Motorcycles"}


def lots_subset(lots: pd.DataFrame, category: str, *, sold_only: bool = True) -> pd.DataFrame:
    """One category's lots, narrowed to the ones that found a buyer by default."""
    subset = lots[lots["category"] == category]
    return subset[subset["sold"]] if sold_only else subset


# ---------------------------------------------------------------------------
# Freshness and defaults


def latest_observation(bundle: Bundle, dataset: Dataset, groups: Sequence[Group] | None = None) -> pd.Timestamp | None:
    """The newest date among the series the site shows, or among ``groups`` where a page shows only those.

    Not the newest date in the file: SEKI's holds monthly deposits, which have no page and run ahead
    of the quarterly GDP figures its page is about.
    """
    if dataset.key == "pihps":
        return bundle.pihps["week"].max() if not bundle.pihps.empty else None
    if dataset.key == "ibid":
        # The day of the last scrape (each one finds lots new to the file):
        # the latest auction can lie days past it.
        scraped = bundle.lots["first_seen"].max() if not bundle.lots.empty else None
        return None if pd.isna(scraped) else scraped.normalize()
    if dataset.key == INFLATION_KEY:
        return bundle.inflation.latest
    shown = groups if groups is not None else (catalogue.on_site_groups(dataset) or dataset.groups)
    ids = {series_id for group in shown for series_id in group.series}
    dates = bundle.series.loc[bundle.series["series_id"].isin(ids) & bundle.series["value"].notna(), "ref_date"]
    return dates.max() if not dates.empty else None


def freshness_table(bundle: Bundle, now: dt.date | None = None) -> pd.DataFrame:
    today = now or dt.date.today()
    rows = []
    for dataset in catalogue.DATASETS:
        latest = latest_observation(bundle, dataset)
        status, age = transform.freshness_status(latest, dataset.late_after_days, today, dataset.forced_status)
        rows.append(
            {
                "key": dataset.key,
                "Dataset": dataset.title,
                "Publisher": dataset.publisher.split(" (")[0],
                "Cadence": dataset.cadence,
                "Latest observation": latest.date() if latest is not None else None,
                "Age (days)": age,
                "Status": status,
                "Collector": dataset.collector,
            }
        )
    return pd.DataFrame(rows)


def default_charts(bundle: Bundle, palette: str = "light") -> list[tuple[Dataset, list[Chart | Panel]]]:
    """The charts of every dataset the site shows, at their default selections, for the export."""
    out: list[tuple[Dataset, list[Chart | Panel]]] = []
    for dataset in catalogue.on_site():
        if dataset.key == "pihps":
            charts = [pihps_chart(bundle.pihps, market=market, palette=palette) for market in data.MARKETS]
        elif dataset.key == "ibid":
            charts = ibid_panels(bundle.lots, TOP_BREAKDOWNS[0], palette=palette)
        elif dataset.key == INFLATION_KEY:
            charts = [
                inflation_chart(bundle.inflation, palette=palette),
                province_panel(bundle.inflation, palette=palette),
            ]
        else:
            charts = [
                group_chart(bundle.series, group, annotations=dataset.annotations, palette=palette)
                for group in catalogue.on_site_groups(dataset)
                if group.heading != "Discontinued series"
            ]
        out.append((dataset, charts))
    return out


# ---------------------------------------------------------------------------
# ibid breakdowns: what sold, and what it went for

PRICE_UNIT = "IDR million"
#: Rows drawn when the categories are names.  The table under each chart lists
#: every row, so nothing is hidden by the cut.
TOP_SHOWN = 12
#: A category with fewer lots than this has a "range" that is an accident of
#: which two vehicles happened to come up, so it is left out of the price chart.
MIN_PRICED_LOTS = 8
#: Grades as ibid awards them, best first; anything ungraded sits at the end.
GRADE_ORDER: tuple[str, ...] = ("A", "B", "C", "D", "E")
UNGRADED = "Ungraded"


@dataclass(frozen=True)
class Breakdown:
    """One way of cutting a category's lots, and how to draw it.

    Names (brand, model) are ranked by how many lots there are and read down
    the side of the chart.  An ordered scale (grade, model year) keeps its own
    order and runs along the bottom, because its sequence is the point.
    """

    key: str
    label: str
    noun: str
    #: Ranked by lots, and drawn with the names down the side.
    ranked: bool = True

    @property
    def vertical(self) -> bool:
        return not self.ranked


#: The top layer: what the vehicle is called.
TOP_BREAKDOWNS: tuple[Breakdown, ...] = (
    Breakdown("brand", "Brand", "brands"),
    Breakdown("model", "Model", "models"),
)
#: The layer below it: what that vehicle's condition and age do to its price.
SECOND_BREAKDOWNS: tuple[Breakdown, ...] = (
    Breakdown("grade", "Grade", "grades", ranked=False),
    Breakdown("year", "Model year", "model years", ranked=False),
)
BREAKDOWNS: tuple[Breakdown, ...] = TOP_BREAKDOWNS + SECOND_BREAKDOWNS
BY_BREAKDOWN: dict[str, Breakdown] = {spec.key: spec for spec in BREAKDOWNS}


@dataclass
class Panel:
    """A figure with the table that carries the same numbers, already formatted."""

    key: str
    title: str
    figure: go.Figure
    table: pd.DataFrame
    note: str = ""
    unit: str = ""
    heading: str = ""


def family(lots: pd.DataFrame) -> pd.Series:
    """``'TOYOTA AVANZA'``: the brand and the model, which is how a reader names a car."""
    return lots["brand"].str.cat(lots["model"], sep=" ").str.strip()


def labelled(lots: pd.DataFrame, spec: Breakdown) -> pd.Series:
    """The lots labelled by the chosen breakdown, dropping rows it cannot place."""
    if spec.key == "brand":
        return lots["brand"].replace("", pd.NA).dropna()
    if spec.key == "model":
        return family(lots).replace("", pd.NA).dropna()
    if spec.key == "grade":
        return lots["grade"].replace({"-": UNGRADED, "": UNGRADED})
    years = lots["model_year"].dropna()
    return years.astype(int).astype(str)


def _ordered(labels: pd.Series, spec: Breakdown) -> list[str]:
    """The categories in the order the chart draws them."""
    if spec.ranked:
        return list(labels.value_counts().index)
    seen = set(labels)
    if spec.key == "grade":
        return [grade for grade in (*GRADE_ORDER, UNGRADED) if grade in seen] + sorted(
            seen - {*GRADE_ORDER, UNGRADED}
        )
    return sorted(seen)


def narrowed(
    lots: pd.DataFrame, category: str, spec: Breakdown, value: str = "", *, sold_only: bool = True
) -> pd.DataFrame:
    """One category's lots, narrowed to a single brand or model when one is named."""
    subset = lots_subset(lots, category, sold_only=sold_only)
    if not value:
        return subset
    labels = labelled(subset, spec)
    return subset.loc[labels.index[labels == value]]


def drillable(subset: pd.DataFrame, spec: Breakdown, *, min_lots: int = MIN_PRICED_LOTS) -> list[str]:
    """The brands or models worth opening up, most lots first.

    One with only a handful of lots has nothing left to say once it is cut
    again by grade or by year, so it is not offered.
    """
    tally = labelled(subset, spec).value_counts()
    return [str(name) for name, lots in tally.items() if lots >= min_lots]


def counts(subset: pd.DataFrame, spec: Breakdown) -> pd.DataFrame:
    """Lots per category, in the breakdown's own order, with each one's share."""
    labels = labelled(subset, spec)
    tally = labels.value_counts()
    order = _ordered(labels, spec)
    return pd.DataFrame(
        {
            "label": order,
            "lots": [int(tally[name]) for name in order],
            "share": [tally[name] / max(len(labels), 1) * 100.0 for name in order],
        }
    )


def price_ranges(
    subset: pd.DataFrame,
    spec: Breakdown,
    *,
    limit: int = TOP_SHOWN,
    min_lots: int = MIN_PRICED_LOTS,
) -> pd.DataFrame:
    """The spread of listed prices within each category, in millions of rupiah.

    Quartiles, the 5th and 95th percentiles that the whiskers are drawn to, and
    the true extremes for the table.  Categories with too few lots to have a
    meaningful spread are left out, and when the categories are names only the
    ones with the most lots are kept, in that order, so that the brands and
    models read down the side in the same order as the chart of lots above;
    an ordered scale keeps all of them so the sequence is not broken by a gap.
    """
    subset = subset[subset["price_idr"].notna()]
    labels = labelled(subset, spec)
    subset = subset.loc[labels.index]
    tally = labels.value_counts()
    keep = [name for name in _ordered(labels, spec) if tally[name] >= min_lots]
    if spec.ranked:
        keep = keep[:limit]
    rows = []
    for name in keep:
        prices = subset.loc[labels == name, "price_idr"] / 1e6
        rows.append(
            {
                "label": name,
                "lots": len(prices),
                "minimum": float(prices.min()),
                "p5": float(prices.quantile(0.05)),
                "p25": float(prices.quantile(0.25)),
                "median": float(prices.median()),
                "p75": float(prices.quantile(0.75)),
                "p95": float(prices.quantile(0.95)),
                "maximum": float(prices.max()),
            }
        )
    ranges = pd.DataFrame(
        rows, columns=["label", "lots", "minimum", "p5", "p25", "median", "p75", "p95", "maximum"]
    )
    return ranges


def _titled(what: str, spec: Breakdown, scope: str) -> str:
    return f"{what} by {spec.label.lower()}" + (f", {scope}" if scope else "")


def count_panel(subset: pd.DataFrame, spec: Breakdown, *, scope: str = "", palette: str = "light") -> Panel:
    tally = counts(subset, spec)
    shown = tally.head(TOP_SHOWN) if spec.ranked else tally
    figure = figures.count_bar(
        list(shown["label"]),
        list(shown["lots"]),
        text=[f"{int(n):,}" for n in shown["lots"]],
        hovertemplate=("%{x}<br>%{y:,} lots<extra></extra>" if spec.vertical else "%{y}<br>%{x:,} lots<extra></extra>"),
        colour=theme.CATEGORICAL[palette][0],
        vertical=spec.vertical,
        empty="No lots to count",
        palette=palette,
    )
    table = pd.DataFrame(
        {
            spec.label: tally["label"],
            "Lots": tally["lots"].map(lambda n: f"{int(n):,}"),
            "Share of lots": tally["share"].map(lambda s: f"{s:.1f}%"),
        }
    )
    return Panel(
        f"lots_by_{spec.key}_{_slug(scope)}", _titled("Lots", spec, scope), figure, table,
    )


def price_panel(subset: pd.DataFrame, spec: Breakdown, *, scope: str = "", palette: str = "light") -> Panel:
    ranges = price_ranges(subset, spec)
    figure = figures.range_box(
        ranges,
        colour=theme.CATEGORICAL[palette][0],
        unit=PRICE_UNIT,
        vertical=spec.vertical,
        empty=f"No {spec.noun} here with {MIN_PRICED_LOTS} lots or more",
        palette=palette,
    )
    money = lambda value: f"{value:,.1f}"  # noqa: E731
    table = pd.DataFrame(
        {
            spec.label: ranges["label"],
            "Lots": ranges["lots"].map(lambda n: f"{int(n):,}"),
            "Lowest": ranges["minimum"].map(money),
            "5th pct": ranges["p5"].map(money),
            "25th pct": ranges["p25"].map(money),
            "Median": ranges["median"].map(money),
            "75th pct": ranges["p75"].map(money),
            "95th pct": ranges["p95"].map(money),
            "Highest": ranges["maximum"].map(money),
        }
    )
    return Panel(
        f"price_by_{spec.key}_{_slug(scope)}",
        _titled("Listed price", spec, scope),
        figure,
        table,
        "",
        PRICE_UNIT,
    )


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in text).strip("_").lower() or "all"


def ibid_panels(lots: pd.DataFrame, spec: Breakdown, *, palette: str = "light") -> list[Panel]:
    """What a category's tab opens on: its weekly counts, then the top layer, over all lots as the page does."""
    out: list[Panel] = []
    for category, scope in CATEGORY_LABEL.items():
        subset = lots_subset(lots, category, sold_only=False)
        out += [
            weekly_panel(lots, category, scope=scope, palette=palette),
            count_panel(subset, spec, scope=scope, palette=palette),
            price_panel(subset, spec, scope=scope, palette=palette),
        ]
    return out


#: The two weekly counts, in the order :func:`figures.weekly_volume` draws them.
WEEKLY_LABELS: tuple[str, str] = ("Lots in auction", "Lots sold")


def weekly_panel(lots: pd.DataFrame, category: str, *, scope: str = "", palette: str = "light") -> Panel:
    """The lots ibid put up each week and, of those, the ones it sold.

    The two counts together are the weekly sold volume: the lower line is the
    lots sold (marked Terjual, or priced in orange) and the band above it the rest,
    still to be auctioned or not sold, so the week a scrape caught mid-flight
    is visibly mid-flight rather than a collapse in sales.
    """
    subset = lots_subset(lots, category, sold_only=False)
    weekly = transform.weekly_lots(subset, reach_of=lots)
    figure = figures.weekly_volume(
        weekly,
        labels=WEEKLY_LABELS,
        colours=theme.CATEGORICAL[palette][:2],
        unit="lots",
        palette=palette,
    )
    listed, sold = weekly["lots"], weekly["sold"]
    table = pd.DataFrame(
        {
            "Auction week": [week.strftime("%d %b %Y") for week in weekly.index],
            WEEKLY_LABELS[0]: [f"{int(n):,}" for n in listed],
            WEEKLY_LABELS[1]: [f"{int(n):,}" for n in sold],
            "Share sold": [f"{s / n * 100:.0f}%" if n else "–" for n, s in zip(listed, sold)],
        }
    )
    return Panel(
        f"weekly_{category}",
        "Lots in auction and lots sold each week" + (f", {scope}" if scope else ""),
        figure,
        table,
        "Lots sold are the lots ibid marks Terjual (sold) or prices in orange. Hollow markers: a week the scrapes saw only in part.",
        "lots",
    )
