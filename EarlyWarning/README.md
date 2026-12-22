# Early Warning System

The plan is in [WORKPLAN.md](WORKPLAN.md), progress in [CHECKLIST.md](CHECKLIST.md), the scope in [Scope/](Scope/)
and the Phase 1 design in [DataFoundation/](DataFoundation/).

This folder also holds the **Phase 1 code** (`ews/`), which turns the collected data into clean, validated,
log-transformed datasets in `data/`, and the **update statistics** (`ews/summary.py`, `ews/ai_summary.py`) behind the
dashboard's "[Prototype] AI summary and update statistics" page.

## Scope of the code

**54 series:**

| Source | Series | Frequency |
|---|---|---|
| PIHPS food prices: 10 groups (numbered 1–10) × traditional, modern, wholesale | 30 | weekly |
| BI SPIP: `bi_card_transactions` (6), `bi_emoney` (12), `bi_payment_system` (6) | 24 | monthly |

`Dataset/` is **only read**. Nothing in this code writes there, and a test checks that.

## Install, run, test

```bash
pip install -r EarlyWarning/requirements.txt   # pandas, numpy, openpyxl, pytest; and for the summary: scipy,
                                               # statsmodels, pymannkendall, hampel, ruptures, anthropic

cd EarlyWarning
python -m ews.run                       # writes to EarlyWarning/data/
python -m ews.run --today 2026-09-30    # check freshness as of another date
python -m ews.run --out /tmp/ews        # write somewhere else
python -m ews.summary                   # the update statistics, to EarlyWarning/data/summary/ (about 25 seconds)
python -m ews.ai_summary                # the AI summary of them; needs ANTHROPIC_API_KEY when run by hand
pytest                                  # 74 tests, about 2 minutes, offline against the real Dataset/
```

The run takes about 5 seconds. It exits with code 1 if any check returns STOP.

## The pipeline

```
 Dataset/ ──► inventory.py ──► load.py ──► calendar.py ──► validate.py ──► transform.py ──► data/
              (54 series)      01_loaded   02_calendar     03_validated    04_transformed
```

| Module | What it does | Output |
|---|---|---|
| `inventory.py` | Picks the 54 series and their settings from `Scope/indicator_inventory.csv` | (in memory) |
| `load.py` | Reads the files exactly as they are: PIHPS group rows (reusing the collectors' workbook reader) and the 3 SPIP CSVs | `data/steps/01_loaded.csv` |
| `validate.py`, pass 1 | Checks file structure, units, numbers and coverage, and resolves duplicate dates | (findings) |
| `calendar.py` | Fixes the dates: weekly → Monday of the ISO week, plus the Sunday week-ending date; fills gaps with empty rows; adds days in month | `data/steps/02_calendar.csv` |
| `validate.py`, pass 2 | Checks missing periods, zeros and negatives, unit switches and one-off spikes; applies `data_issues.csv`; marks provisional periods | `data/steps/03_validated.csv` |
| `transform.py` | Per-day adjustment for flows, then log for every series | `data/steps/04_transformed.csv` = `data/observations.csv` |

## Update statistics and AI summary

`ews/summary.py` looks at every series as it stands after a collection and lists the ones that stand out, with the
windows set separately for the monthly and the weekly series. The dashboard shows them in two halves: consumption
(payments and the consumer survey) and inflation (inflation rates and PIHPS food prices). It covers the 54 series of the pipeline (in logs, flows per day) plus 12
consumer-survey series and 4 inflation series, which it reads through the dashboard's loaders and analyses on their
published level.

| List | Rule |
|---|---|
| Trending up / down | Robust STL takes out the seasonal pattern, then a Mann-Kendall test (Hamed-Rao, 5%) on the last **6 months / 12 weeks**. A series is listed only if the published figure moved the same way over that window. Month-on-month inflation rates are not trend-tested. |
| Possible new regimes | Bayesian online changepoint detection (Normal-Gamma) on the Hampel-filtered series gives, after the latest reading, the probability that the series is in a regime that began in the last **12 months / 26 weeks**, against the old one continuing. Listed at **20%** or more; the line under the series name gives the readings and the move since the most likely start. |
| Outliers to watch | The latest change is at least **3 robust standard deviations** from the median change of the past **2 years**, or the latest reading is the highest or lowest in at least **2 years** (judged on the year-on-year change for series in logs, on the level otherwise). The line under the series name gives the move or the year-on-year change concerned. |

Every row, in all four lists, carries the same two things beside the series: a small chart of the published figure
over the last **6 months / 12 weeks**, and the percentage change of that figure over the same window. A series in two
lists therefore shows the same chart and the same change in both; what the list is about is in the line under the
name. A month-on-month inflation rate shows a dash for the change, since a percentage change of a rate near zero means
nothing. Every list is sorted by the size of that change, largest first (among the outliers, sharp moves before highs
and lows). The detectors (`ews/detectors.py`) are the ones from
the time-series notebook, moved into the package unchanged: the Hampel filter with its floor, BOCD with the
Normal-Gamma model, regimes read off the run-length probabilities, and PELT. Their settings, and the windows and
thresholds above, are constants at the top of `detectors.py` and `summary.py`.

`ews/ai_summary.py` then asks Claude (`claude-opus-5-5`) for an **overall assessment** and for two to four short points
on each half, inflation and consumption. The assessment is one paragraph (five to eight sentences) in the voice of an
economist briefing colleagues: inflation, then household demand, then how the two fit together, led by judgements and
argued from the pattern across series, with no more than three figures. It is written from every series checked
(`series_outputs.csv`: latest value, change on the previous reading, raw and seasonally adjusted change over the
window, change on a year earlier, trend), not only the listed rows, and judges direction on the seasonally adjusted or
year-on-year change, since the raw six-month change can be a seasonal swing. It interprets, hedged, but names no
causes that are not in the data, makes no forecast and gives no advice. The points are each a topic of a
few words over one sentence, written from the listed rows and nothing else. Every figure in the reply is checked against what the model was given before it is saved; a reply with a figure that
is not in them is sent back once and then dropped. The text records a digest of the rows it was written from, so the
dashboard never shows it beside other rows, and a run with unchanged rows and series figures calls nothing.

`python -m ews.ai_summary --briefing` asks Claude (`claude-opus-5-6`) for the text at the top of the **Briefing Summary**
page: the overall situation for inflation and for consumption, a judgement in one or two sentences, without figures, that
weighs all the datapoints and lists under that heading. Any figure and the direction
of each named indicator are checked against the briefing; after three failed drafts the page shows the rule-based
topline from `ews/briefing.py` instead. A run with unchanged figures keeps the text it has.

Both run from `.github/workflows/summary.yml` after every collection, whenever a file under `Dataset/` is changed
by hand, and whenever the checks under `EarlyWarning/ews/` are changed. The workflow signs in to the Claude API with **Workload Identity Federation**: GitHub issues the run a
short-lived identity token and the Anthropic client exchanges it for access, so no API key is stored. The workflow
carries the identifiers of the federation rule (not secrets); the rule itself, which says that runs from this
repository's `main` may sign in as a service account, is managed in the Claude Console under Workload identity. The
script asks GitHub for a fresh token for every sign-in, because a GitHub token can be used once. A rejected sign-in
only says "Authentication failed", so the run then prints what the token said about itself (`sub`, `aud`, `workflow`
and so on), which is what the rule has to match; the reason is in the Console page's history. Run by hand on a computer,
the script takes `ANTHROPIC_API_KEY` from the environment instead; with no credentials at all it says so and exits
cleanly.

| File in `data/summary/` | One row per | Use |
|---|---|---|
| `flags.csv` | listed series | **What the dashboard page shows** |
| `ai_summary.json` | (one file) | The points for each half, the model, and the digest of the `flags.csv` they describe |
| `coverage.csv` | frequency | Series checked, latest readings, windows, and how many trends were left out |
| `series_outputs.csv` | series | Every number the three checks produced, for review |
| `changepoints.csv` | confirmed regime start | Every start the Bayesian detector and PELT find over the whole history |
| `volatile_food_yoy.csv` | month | Volatile food inflation: BI's month-on-month rate and the year-on-year rate compounded from it (the product of twelve `1 + rate` factors, less one), as the dashboard's first inflation tab draws it |

## Concept notebooks (`notebooks/`)

Ideas tested in Google Colab before they become code in `ews/`. They read `data/observations.csv` from GitHub.

| Notebook | What it tests |
|---|---|
| [`hampel_anomaly_colab.ipynb`](notebooks/hampel_anomaly_colab.ipynb) | Phase 4 point outliers: a Hampel filter over all 54 series, its flags matched against the known events (hit/miss, lead time, unexplained episodes), and a comparison of settings |

## Outputs (`data/`)

| File | One row per | Use |
|---|---|---|
| `observations.csv` | series × period | **The dataset for the early warning system** |
| `quality_report.csv` | series | Health check: coverage, gaps, flags, confidence |
| `validation_log.txt` | finding | **Readable log to review after each run** |
| `validation_log.csv` | finding | The same findings, for filtering in Excel |
| `steps/*.csv` | — | Each step's output, to see exactly what changed |

**`observations.csv` columns:**

| Column | Meaning |
|---|---|
| `series_id`, `frequency`, `unit` | From the inventory |
| `ref_date` | The period: Monday of the ISO week (weekly) or the 1st of the month (monthly) |
| `week_ending` | Sunday of that week (weekly only) |
| `iso_year`, `iso_week` | ISO week number (weekly only). 2020 and 2026 have a week 53. |
| `days_in_month` | 28–31 (monthly only) |
| `source_date`, `source_file` | Where the value came from. For PIHPS, `source_date` is the original column date. |
| `raw_value` | The value as read |
| `value` | The cleaned value (blank if missing or masked) |
| `quality_flag` | `ok`, `missing`, `review`, `masked_error` or `provisional` |
| `is_provisional` | `True` for the latest 2 periods, which the sources often revise |
| `x_cal` | `value ÷ days_in_month` for flows; `value` for stocks and prices |
| `x` | `ln(x_cal)`, the transformed value |

## Why these two transformations

| Transformation | Applies to | Why |
|---|---|---|
| **Per day** (`value ÷ days in month`) | The 12 flow series (card, e-money and RTGS transaction value and volume) | Flows are monthly totals. A 31-day month carries about 10% more activity than February for no economic reason. Monthly changes in card flows move with month length (correlation 0.6–0.7); stocks don't. |
| **Log** | All 54 series | The series grow in percentage terms. After log, a change of 0.05 means about 5% in any series and any year, so prices, IDR amounts and counts share one scale. |

## Validation checks

**Severity:** STOP means no data files are written; WARN means logged for review; INFO means recorded only.

| Check | Question | Severity |
|---|---|---|
| M1 | Is every week or month present? Gaps become empty rows flagged `missing`. | INFO |
| M2 | Is any gap longer than 3 periods? | WARN |
| M3 | Is more than 5% of the series missing? | WARN |
| M4 | Is the latest value as recent as expected? (PIHPS: last Saturday's run; SPIP: month M arrives around the 15th of M+2.) | WARN |
| M5 | Is every inventory series in the files? | STOP |
| M6 | Are there series in the files we don't track? The 2 quarterly ratios are known and listed as INFO. | WARN |
| D1 | Is a date repeated with the same value? (The 2023 traditional file repeats 2024.) | INFO |
| D2 | Is a date repeated with different values? | WARN |
| D3 | Do two PIHPS dates fall in one ISO week? The later date with a price is kept. | INFO |
| D4 | Is any duplicate left after alignment? | STOP |
| Z1 | Is any value zero or negative? (Log needs positive values.) | STOP |
| Z5 | Is any value not a number? | STOP |
| U1 | Does the SPIP unit label match the inventory? | STOP |
| U2 | Is the PIHPS header still "Komoditas (Rp)"? | STOP |
| U3 | Is there a step of about ×10, ×100 or ×1000 that stays (a hidden unit change)? | WARN |
| U4 | Is there a big move that comes straight back (a likely typo)? | WARN |
| S1 | Are the 10 PIHPS groups all there, with the expected names? | STOP |
| S2 | Is every PIHPS week header a date? | STOP |
| S3 | Is every monthly date the 1st of the month? | STOP |
| I1 | Does every `data_issues.csv` row match an observation? | WARN |

## `data_issues.csv`

Your list of suspected or confirmed data errors: `series_id, ref_date, action, reason`.

- `action = review` flags the value but keeps it. `action = mask` blanks `value` (`raw_value` keeps the original).
- `series_id` may end in `*` for a group (for example, `pihps.traditional.*`).
- Weekly dates snap to the Monday of their week.

It ships with the 5 suspects from [DataFoundation/DATA_QUALITY.md](DataFoundation/DATA_QUALITY.md) as `review`. Change a row to `mask` once you've confirmed it's an error. The U4 lines in `validation_log.txt` are candidates to add.
