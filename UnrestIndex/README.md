# Unrest index: prepared indicators

Economic indicators for Indonesia, ready to join to a weekly unrest series. Data only: no model has been fitted.
Latest build: 25 December 2026.

| File in `data/` | One row per | Rows | Use |
|---|---|---|---|
| `indicators_weekly.csv` | week, Saturday to Friday, from 3 Jan 2015 | 625 | **Main file.** Join on `week_start` |
| `indicators_monthly.csv` | month described, from Jan 2015 | 143 | Charts and monthly checks |
| `inflation_by_province.csv` | province and month, from Jan 2024 | 1,330 | Comparison between provinces |
| `food_prices_weekly.csv` | PIHPS week, from Jan 2019 | 419 | Prices of ten foods in three market types |
| `data_dictionary.csv` | column | 128 | Meaning, unit, source, first and last value |

**Do not put ACLED files in this repository.** It is public, and ACLED's licence does not allow sharing its data.
`.gitignore` blocks files with "acled" in the name and the folder `acled/`, but keep the file outside the project.

## No figure is used before it was published

Each row of `indicators_weekly.csv` holds only what had been published by the Friday that ends the week. Figures count
as published on these days, set late on purpose:

| Figures | Count as published | Basis |
|---|---|---|
| Inflation | 5th of the next month | BPS releases in 2026 came on the 1st to the 5th |
| Consumer survey | 15th of the next month | November 2026 was already collected on 8 December |
| Exchange rate (monthly average) | 1st of the next month | The month is over |
| Cards, e-money, cash | 1st of the third month after | October 2026 card data was not out on 24 December |
| Fuel prices | 1st of the next month | Conservative: a price rise is public at once, but the source gives only the month |
| Food prices | when the PIHPS week is complete | Six days after the PIHPS date |

The `month_of_...` columns show which month each figure describes. The values are today's versions, so later
corrections by the source are included; first-published values are not available for the full period.

`indicators_monthly.csv` is different: a row holds the figures that describe that month, whenever they came out. Do not
use it for warnings without moving the columns back.

## Things to know

- `economic_pressure_index` is the Study 1 index, unchanged. Up means more pressure. Each part is compared with its own past only.
- Monthly figures repeat over about four weekly rows. There are 625 rows but only 144 different months of inflation.
- Fuel prices end in December 2024 (Pertalite) and April 2025 (Pertamax), so they cannot feed a live index.
- Food price changes start in 2019. Five weeks dated on public holidays are left out of the changes because most
  markets seem not to have reported; `FOOD_WEEKS_NOT_USED` lists them.
- Consumer survey spending shares are missing for April to July 2020. The weekly file carries the last published value
  for at most 200 days.
- Headline inflation is built from monthly changes. It is within 0.02 points of the BPS figure from February 2025 and up
  to 0.27 points away in early 2024, when BPS changed its base year.
- For February 2010 the repository holds two headline figures: 0.30% (Bank Indonesia file, used here) and -0.08%
  (`Inflasi (Y-on-Y).csv`). It affects only how later months are compared with the past.
- Province names are in English. ACLED's spelling may differ, especially for the newer Papua provinces.

## Rebuild

    pip install -r requirements.txt
    python build_indicators.py
    python -m pytest

`column_notes.csv` holds the text of the data dictionary.

Sources: BPS, Bank Indonesia, PIHPS, OECD via FRED, World Bank Global Fuel Prices Database.
