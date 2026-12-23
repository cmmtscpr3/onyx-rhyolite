# Unrest risk: does economic pressure explain and warn of unrest in Indonesia?

A pre-planned study that links the project's economic indicators to unrest reported in the Indonesian press, using
statistical tests and machine learning.

**Answer:** at national, monthly level, no link was shown. None of the four hypotheses passes the planned correction
for multiple tests, and no model reliably beats the base rate. The 0–100 score works as a calculation but **must not be
used as a warning**: at its cut-off it raised an alert in 22 of the 24 locked test months.

## Files

| Path | What it holds |
|---|---|
| `ANALYSIS_PLAN.md` | Hypotheses, tests and the locked test period, committed before any result |
| `unrest/` | The study, one file per step |
| `data/` | Daily unrest counts, outlets by year, rupiah per US dollar |
| `validation/` | 500 headlines labelled blind, and the script that scores the classifier |
| `results/`, `figures/` | Everything the paper quotes |
| `tests/` | Leakage tests, score and classifier tests |

## Run it

    pip install -r requirements.txt
    python -m unrest.ml          # H4, model comparison, risk score (4 minutes)
    python -m unrest.stats       # H1 to H3, Holm, power, forecasting (1 minute; reads H4 from the step above)
    python -m unrest.checks      # robustness and positive control (5 minutes)
    python -m unrest.figures
    python validation/evaluate.py
    python -m pytest

`unrest/fetch_gdelt.py` and `unrest/build.py` rebuild `data/unrest_daily.csv` from GDELT. The download takes hours and
is not needed to repeat the analysis.

## Second coder

The labels in `validation/sample_labelled.csv` were made by an AI assistant. For a second opinion, a person fills in
the `label` column of a copy of `validation/sample_blind.csv` without opening the other two sample files:

- `E`: protest, strike or unrest in Indonesia about prices, wages, jobs, taxes, subsidies or livelihoods
- `O`: unrest in Indonesia about something else, or with no clear reason
- `N`: anything else, including unrest abroad and events long past

Then `python validation/evaluate.py my_labels.csv` prints Cohen's kappa.

## Data terms

News data: the GDELT Project. Exchange rate: OECD via FRED. ACLED is not used, because its licence forbids training
models on it without written consent.
