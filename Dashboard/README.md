# Dashboard

A tracker for the indicators the collectors keep under `Dataset/`: one line chart
per group of series, bucketed by the publisher and dataset each series comes
from. Streamlit is the main app; the same code writes a self-contained offline
HTML file.

```bash
pip install -r Dashboard/requirements.txt
streamlit run Dashboard/app.py                  # the app, at http://localhost:8501
python Dashboard/export_html.py                 # Dashboard/dist/indonesia-indicators.html
```

## Pages

| Section | Page | Series file(s) |
|---|---|---|
| Overview | Updatedness of the datasets in the sidebar, in its order, each marked official or exploratory | all |
| Overview | [Prototype] AI summary and update statistics: what stands out in the latest inflation and consumption data, under a short AI-written assessment | `EarlyWarning/data/summary/` |
| Food prices | PIHPS weekly food prices, 31 commodities at three market levels | `Dataset/Food Prices/PIHPS/**` |
| Inflation | BPS Inflation: headline, core, administered prices and volatile food, year-on-year and month-on-month; the province table | `Dataset/BPS-Inflation/*.csv` |
| Bank Indonesia | Payment system transactions: one tab each for SPIP's e-money, cards, and currency and BI-RTGS, then ASPI's QRIS (transcribed, monthly), one chart at a time | `bi_emoney`, `bi_card_transactions`, `bi_payment_system`, `qris_transactions` |
| Bank Indonesia | SEKI: GDP by expenditure, deposits by owner group | `bi_seki` |
| Bank Indonesia | Survei Konsumen: confidence indices, budget shares | `bi_consumer_survey` |
| OJK | SPI third-party funds (stale at source since June 2025) | `ojk_dpk` |
| Other sources | Magpie IQ e-commerce GMV | `ecommerce_gmv` |
| Other sources | ibid vehicle auctions: lots in auction and lots sold each week, then lots and listed price by brand and model, and by grade and model year within one of them | `ibid_car_data`, `ibid_motor_data` |

Every line chart shows the values as published; there is no switch to a
percentage change. A chart carries one unit and one y-axis. Under each chart a
table gives the latest value per series and its change on the previous
observation and on a year earlier, always as a percentage of the earlier value
with that value beside it, for example `+5.0% (16,350)`. A change in the
direction that signals a worse outcome is drawn in red: rises in prices,
inflation and price expectations, falls in consumption, confidence and payment
activity (the map is `WORSE_WHEN` in `dashboard/catalogue.py`; charts with no
plainly bad direction, such as money in circulation, stay uncoloured). The year-earlier
reading is found by date rather than by position (52 weeks back for weekly
data), so a period a source did not publish leaves a dash instead of being
silently compared against an older observation; none of it is seasonally
adjusted. Plotly's range
buttons (1y / 3y / 5y / All) and the slider under the x-axis zoom the time span.

Every page keeps what a reader can change in **one bordered filter bar**,
directly above the charts it scopes: the pickers along the top and the series
list, which is the control that needs the width, under them. A page that shows
one chart out of several (the payment page's measures, SEKI's price basis, the
consumer survey's budget shares) puts that switch at the head of the same bar rather
than in a row of its own, and the switch then names the chart, so the heading
above the bar does not repeat it.

The BPS Inflation page reads the four CSVs uploaded by hand under
`Dataset/BPS-Inflation/` (BPS's table exports and a long file of Bank
Indonesia's disaggregation), parsed directly rather than through the
collectors' sink, and shows them on two tabs. **Overall** puts headline,
core, administered prices and volatile food inflation on one axis, each
year-on-year and month-on-month, with a multiselect to show any of the eight
lines (the four year-on-year rates are on when the tab opens). Each kind keeps
one colour and its month-on-month line is dotted. It has no Show-as switch,
since a percentage change of a rate says nothing. Headline is BPS's:
month-on-month as published, year-on-year as published from January 2024 and
compounded from the monthly rates before that. Core, administered prices and volatile food are BI's
components, which BI's file carries month-on-month only, so their
year-on-year rates are worked out by compounding the twelve monthly rates.
Volatile food's year-on-year series is also saved as
`EarlyWarning/data/summary/volatile_food_yoy.csv` by the `summary` workflow.
**Provinces** is a table that lists Indonesia and then the 38
provinces by their latest year-on-year rate, one column per month with the
newest first, and **colours a cell red when the province's inflation rate is
above the national level for that month, green when it is below, and white
when it is the same**, with a legend of the three colours above the table. A row of choices above it shows only
the last 6 months, 1 year, 3 years or 5 years, or every month (All). Values keep BPS's
two decimals. The offline export, which has no styled table, carries
the latest month's province ranking as a bar chart in the same colours.

The **[Prototype] AI summary and update statistics** page, directly under
Overview, is not a dataset's page: it lists what stands out in two halves,
**Inflation** (inflation rates and the weekly PIHPS prices) and **Consumption**
(payments and the consumer survey). Each half has four lists: series **trending up**, series **trending down**,
**possible new regimes** and **outliers to watch**, each row with the series,
its latest reading (date, value and change from the reading before) and the
line that says why it is listed. Every list has the same three columns:
**Series**, **Last 6 months** (monthly) or **Last 12 weeks** (weekly), which is
a small chart of that window, and **Change**, the percentage change over it,
largest move first. A list holding both frequencies, as the inflation half
does, gives the monthly rows and then the weekly ones a table each, under their
own header; a list shows five rows and folds the rest under *Show all*. Above them sits an
**overall assessment**, a short paragraph by Claude reading the whole picture
from every series checked (not only the listed ones), and then a short bulleted
list for each half, written from exactly those rows: each bullet is one
sentence led by its topic in bold. Nothing is worked out in
the app: `EarlyWarning/ews/summary.py` runs the checks and
`EarlyWarning/ews/ai_summary.py` writes the text, both from the `summary`
workflow after each collection, and the page reads their files. The text is
shown only when it was written from the rows on screen; otherwise the page
says it has not been written yet. See `EarlyWarning/README.md` for the checks.

The ibid page is the exception to the one-line-chart-per-group rule. Its rows
are vehicles, each at its most recent lot, not a series, so its one chart over
time is drawn from the auction dates: each tab opens on the **lots in auction
each week against the lots sold**, which is as close to a weekly sold volume as
the listings get. A lot is sold when ibid marks it Terjual (sold) or, without
that marker, prints its price in orange; Telah berakhir (auction ended) does not
count as sold. The lines part where the auctions
are still to come, where a lot did not sell, and where a lot dropped off the
site before a scrape could see it sold. A filter above the breakdowns picks
**All lots** or **Sold lots**. Weeks the scrapes did not cover day by day -- taking their
reaches together, so two scrapes that meet cover the week they meet in -- are
drawn with a hollow point and count short on both lines.

Under that come two layers of breakdown. **Brand** or **model** names the
vehicle; open one of them up in **Within** and **grade** or **model year** says
what condition and age do to its price. Only one layer is on screen at a time,
and a brand or model is offered for opening only once it has enough lots to
survive being cut again. The two charts under the bar answer the same pair of
questions of whichever cut is chosen: how many lots, and at what price. Brand
and model are ranked by lots and read down the side; grade and model year keep
their own order and run along the bottom, because their sequence is the point.
Every chart is cut to what stays readable and the table beneath it lists every
row.

The price boxes span the middle half of the lots with the median marked, and
their whiskers stop at the 5th and 95th percentile. One lot at eight times the
price of the rest is common enough here to flatten every box in the chart, so
the true cheapest and dearest sit in the table and the hover instead. A
category with fewer than eight lots is left out of the price chart, since its
range would be an accident of which two vehicles happened to come up.

A lot's title is split
into brand, model and trim on the way in: the model is the single word after
the brand, so an Avanza G and an Avanza Veloz both count as an Avanza, and the
handful of nameplates whose first word never stands alone, Gran Max, Grand
Livina, Range Rover, Santa Fe and Strada Triton, keep both words. The trim is
kept in its own column rather than folded into the model, which is what used to
split one Gran Max into four.

Line charts were chosen as the first, simplest tracker. The project's
methodology note (`docs/methodology.md` on the repository's default branch,
commit `40fa6e7`) lays out later layers: percentile heatmaps, breadth counts and
composite indices. None of that is built yet.

## Official definitions

Every chart has an **Official definitions** expander and every page an
**Official description** one, mirrored in the offline HTML. The text in them
is the publisher's own: Bank Indonesia's per-table SPIP and SEKI metadata, its
Survei Konsumen metadata and reports, its regulations, OJK's Statistik
Perbankan Indonesia and the Banking Law, the QRIS regulation, the PIHPS FAQ,
Magpie IQ's methodology page and ibid's general terms. Nothing is paraphrased:
each entry in `dashboard/definitions.py` is a verbatim quote in the language
it was published in, the publisher's own English wording where one exists,
and the document and URL it comes from. Where a publisher defines only part
of what a series shows (say, the components of an aggregate row) or nothing at
all, the entry's note says so, and a series with no entry is listed under its
chart as having no official definition rather than being given one of ours.
To add an entry, quote the document, keep the quote checkable against it, and
register it under the series id, the chart group or the dataset key.

## Keeping it updated

The app reads the files under `Dataset/` when it starts and caches them until
any file's size or modification time changes, so:

- **Streamlit Community Cloud** (recommended): at share.streamlit.io choose
  *New app*, repository `cmmtscpr3/onyx-rhyolite`, branch `main`, main file
  `Dashboard/app.py`. Community
  Cloud installs `Dashboard/requirements.txt` and redeploys on every push, so
  each dataset commit the collectors make is live within minutes. Nothing else
  to schedule.
- **Locally**: `git pull` then reload the browser tab; the sidebar shows when
  the data files last changed.

The summary page reads `EarlyWarning/data/summary/`, which the `summary`
workflow rewrites and commits after each collection, so it follows the data
the same way.

The offline file is not committed (it is several megabytes and would change
with every collection). Build it with `export_html.py`, or in the app press
**Prepare offline HTML** in the sidebar and download it. It opens with no
network connection: Plotly is embedded in the file. It holds the datasets that
have a page in the sidebar and the Briefing Summary; `catalogue.OFF_SITE_DATASETS`
and `OFF_SITE_GROUPS` name what is left out.

## Layout

```
Dashboard/
  app.py                 Streamlit entrypoint: sections and pages (st.navigation)
  export_html.py         writes the offline HTML
  requirements.txt       app dependencies (Community Cloud reads this file)
  requirements-dev.txt   + pytest
  dashboard/
    catalogue.py         the buckets: datasets, their groups of series, labels, notes
    definitions.py       the publishers' own definitions, quoted verbatim, by series, chart and dataset
    data.py              loaders, through the collectors' own readers
    transform.py         the per-frequency comparisons, latest-value tables, weekly auction counts, freshness
    figures.py           the line chart, the weekly pair, the ranked bar and the range box (Plotly)
    theme.py             palette and Plotly template
    charts.py            data + choices -> a chart with its table (no Streamlit)
    summary.py           reads the update statistics and AI summary; lays out their lists (no Streamlit)
    export.py            the offline HTML
    ui.py                Streamlit pieces shared by pages, including the filter bar
    pages/               one module per page, each with render()
  tests/                 pytest, offline, against the real Dataset/
```

`data.py` imports `collectors.sinks.long_csv`, `collectors.sinks.wide_xlsx`
and `collectors.dates` from `Collectors/`, so the dashboard reads the files
exactly as the collectors write them.

## Adding a dataset

1. If it is a long series CSV the collectors already write, add a `Dataset`
   to `catalogue.DATASETS` with one `Group` per unit of measurement (series
   ids in the order their colours should be assigned, labels, defaults).
   A file that is not a long series CSV (the PIHPS workbooks, the ibid lots,
   the BPS inflation exports) gets a loader of its own in `data.py`, a field
   on `charts.Bundle`, chart builders in `charts.py`, and a branch in
   `charts.latest_observation` and `charts.default_charts`; its `Dataset` has
   no groups.
2. Add a page module under `dashboard/pages/` (for a plain page,
   `ui.render_dataset("<key>")` is all it takes) and register it in `app.py`.
3. Add the publisher's definitions of its series to `dashboard/definitions.py`,
   quoted verbatim with their source document; the page shows them under each
   chart.
4. Run the tests: `cd Dashboard && python -m pytest`. They check that every
   catalogued series exists, that every default chart builds, that every page
   renders, and that every definition points at a catalogued series and cites
   a source.

## Tests

```bash
pip install -r Dashboard/requirements-dev.txt
cd Dashboard && python -m pytest
```

All offline. The loaders and charts are checked against the real files under
`Dataset/`, and each page is run through Streamlit's `AppTest` harness.
