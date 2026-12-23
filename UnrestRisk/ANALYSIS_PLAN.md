# Analysis plan (written before any economic series was joined to the unrest series)

**Question.** Do measures of economic pressure explain, and give early warning of, elevated unrest in Indonesia,
especially unrest about economic issues? Can that be turned into a 0–100 risk score?

**What was known when this was written.** The unrest feed had been sampled to check that it covers Indonesian protests
(headlines on six dates, plus a random sample of headlines used to design the classifier). The general history of the
period (fuel price rise of September 2022, protests of August 2025) was known. No economic series had been merged with,
plotted against or correlated with unrest. Any later departure from this plan is listed in the paper under
"Deviations from the plan".

## 1. Data

| Role | Series | Source | From | Known at the end of month t |
|---|---|---|---|---|
| Outcome | Economic-unrest rate, other-unrest rate (articles per 10,000) | GDELT 2.0 translated feed, Indonesian press | Mar 2015 | month t |
| Pressure | Headline, core, volatile food, administered inflation | BI/BPS, `Dataset/BPS-Inflation` | 2009 | month t−1 |
| Pressure | Consumer confidence and sub-indices, spending shares | BI survey, `Dataset/Consumption` | 2012 | month t−1 |
| Pressure | Rupiah per US dollar, monthly average | OECD via FRED | 1967 | month t |
| Pressure | Card, e-money, cash series | BI SPIP | 2009 | month t−2 |
| Pressure (weekly study only) | PIHPS food prices | BI, `Dataset/Food Prices` | 2019 | week t |

The last column is the **publication lag**. Every model sees only what had been published at the forecast origin.

ACLED was considered and rejected: its licence (EULA section 7, November 2026) forbids training any model on its data
without written consent, and requires a licence for government and commercial bodies.

**Unrest classification.** An article counts as unrest if its headline (URL slug) matches a protest vocabulary and no
exclusion (football, prison, traffic, foreign protests). It counts as *economic* unrest if the headline also names a
price, wage, job, tax, subsidy or livelihood grievance. Precision is measured on a hand-labelled random sample.

**Economic Pressure Index (EPI).** The mean of five z-scores, each signed so that up is worse: headline inflation y/y,
volatile food inflation y/y, administered price inflation y/y, rupiah depreciation y/y, and consumer confidence
(sign flipped). Equal weights, fixed here. z-scores use an expanding window, so no month is scaled with later data.

**Elevated unrest.** y = 1 if the economic-unrest rate in month t+1 is above the 75th percentile of the trailing 24
months ending at t (at least 12 months needed). The threshold is known at the forecast origin.

## 2. Confirmatory hypotheses (Holm correction across the four, family-wise α = 0.05)

| | Null hypothesis | Test |
|---|---|---|
| **H1 Explain** | EPI at t has no association with the economic-unrest rate in t+1, given controls | Negative binomial regression, offset log(all articles), HAC standard errors; two-sided Wald test on EPI |
| **H2 Specific** | The EPI effect on economic unrest equals its effect on other unrest | Difference of the two H1 coefficients; stationary block bootstrap, two-sided |
| **H3 Warn** | EPI adds nothing to unrest's own history in predicting next month | Granger-type regression of the log rate on 3 own lags, with and without EPI at t, t−1, t−2; HAC F test |
| **H4 Predict** | Out of sample, a classifier with economic data is no better than one with only unrest history and calendar | Difference in Brier score on rolling-origin forecasts, elastic-net logistic in both arms; stationary block bootstrap, one-sided |

Controls in H1–H3: own lagged log rate, linear trend, two annual Fourier pairs, May (Labour Day), election months,
the April–June 2020 COVID restrictions. A non-significant result is reported as "not shown", with the smallest effect
the design could have detected (power simulation).

## 3. Exploratory work (reported as such, no claims of significance)

Local projections at 0–6 months; single indicators with Benjamini–Hochberg correction; weekly food-price study from
2019; event study of fuel price rises; robustness to the outlet panel, threshold, block length, and influential months.

## 4. Interpolation and forecasting

- **Interpolation:** the April–July 2020 gap in the survey spending shares. Methods compared by hiding known 4-month
  blocks. Any method that uses later values is for description only; models use the last published value.
- **Forecasting:** the log economic-unrest rate 1–6 months ahead, with and without EPI, rolling origin, scored by MASE
  and interval coverage against naive and seasonal-naive forecasts.

## 5. Machine learning protocol

- **Unit:** month. Target: y above. First forecast origin after 48 labelled months, then one month at a time.
- **Locked test:** the last 24 target months (December 2024 – November 2026). Model choice uses only earlier
  out-of-sample months. The locked months are scored once.
- **Models:** climatology; history + calendar logistic (benchmark); elastic-net logistic; random forest; XGBoost;
  RBF support vector machine; soft-voting and stacked ensembles.
- **Tuning:** inner expanding-window split with a one-month gap, log loss, inside each outer training window.
- **Leakage checks (automated tests):** features at t do not change when all later data are deleted; publication lags are
  respected; the scaler and the tuner never see the test month; shuffled labels give AUC near 0.5.
- **Metrics:** AUPRC (primary for ranking), ROC-AUC, Brier score and skill, log loss, calibration slope,
  precision/recall/F1 at the operating threshold, with block-bootstrap 95% intervals.

## 6. Risk score and human review

- **Score** = 100 × p(1−π) / [p(1−π) + (1−p)π], where p is the calibrated probability and π the base rate in the training
  window. 50 means "no more risk than usual".
- **Bands** are set on development months only. **Human review** is triggered by the score band, disagreement between
  models, inputs outside the training range, or stale data. The value of review is measured with a risk–coverage curve.
