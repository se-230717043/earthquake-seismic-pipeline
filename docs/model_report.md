# Model Report - Earthquake & Seismic Activity Tracking Pipeline

## 1. The problem card

| Row | Answer |
|---|---|
| Unit | One UTC calendar day (`target_day`) within the continuous `dim_date` range. |
| Target | Daily mean earthquake magnitude (`mean_magnitude`) for usable events (`magnitude_flag IN ('ok', 'unusual_high')` and valid location flags) occurring on `target_day`. Days with zero events are excluded from target evaluation (coverage tracked via `dim_date`). |
| Prediction time and horizon | Forecast made at `00:00 UTC` on `target_day`, looking 1 day ahead (covering `00:00–23:59 UTC` of `target_day`). |
| Known at that time | All completed UTC days strictly before `target_day` (`feature_day <= date(target_day, '-1 day')`): prior-day event count, prior-day mean magnitude (from sum/count), 7-day rolling mean/count ending yesterday, and calendar attributes (`weekday_number`, `is_weekend`) of `target_day`. Nothing from `target_day` itself is known. |
| Decision it serves | Seismic monitoring operators and researchers deciding whether expected next-day seismic severity deviates meaningfully from the normal baseline level. |
| Cost of errors | Roughly symmetric for continuous magnitude error (MAE in magnitude units), though under-predicting high-magnitude days is operationally slightly worse than over-predicting quiet days. MAE is chosen because it directly measures average error in interpretable magnitude units without letting a single cluster day dominate. |
| Baselines to beat | (1) **Level baseline:** Training-set global mean of daily `mean_magnitude`. (2) **Persistence baseline:** Yesterday's daily `mean_magnitude` (`lag_1_mean_magnitude`, falling back to training mean if yesterday had zero events). |

The target is continuous (not a rare binary event); across the 39 UTC calendar days in `dim_date`, 33 days contain at least one usable event (6 zero-event days).

## 2. The training table

* **Builder step:** `src/build_training.py` (reads from M6 serving star: `dim_date`, `fact_earthquake_event`; rebuilds `model_training_daily` inside a single `BEGIN IMMEDIATE ... COMMIT` transaction).
* **Grain:** One row per UTC calendar day (`target_day`) with at least one usable served event.
* **Rows & range:** `33` rows spanning `2026-10-22` through `2026-11-29` (`built_from_run_id=793b85f2`; build time `16.02 ms`).
* **STOP checks (`src/validate_training.py`):**
  * `PASS training.one_row_per_unit 33 unique target_day rows`
  * `PASS training.feature_time every row uses feature_day = date(target_day, '-1 day')`
  * `PASS training.valid_targets all training targets match serving layer`
* **Failure drill:** Triggered via `SIMULATE_TRAINING_BUILD_FAIL=1` before `COMMIT`, confirming rollback exits with code `1` and preserves the previous `model_training_daily` table.

## 3. Leakage audit

| Feature / Statistic | Comes from (table, column) | Becomes known at | Known by prediction time (`00:00 UTC` on `target_day`)? | Fitted on |
|---|---|---|---|---|
| `lag_1_event_count` | `fact_earthquake_event` / `dim_date` (`date(target_day, '-1 day')`) | `23:59 UTC` of `feature_day` | Yes | Not fitted |
| `lag_1_mean_magnitude` | `SUM(magnitude_sum) / SUM(magnitude_count)` on `date(target_day, '-1 day')` | `23:59 UTC` of `feature_day` | Yes | Not fitted |
| `roll7_event_count` | Rolling 7-day sum ending `date(target_day, '-1 day')` | `23:59 UTC` of `feature_day` | Yes | Not fitted |
| `roll7_mean_magnitude` | Rolling 7-day `SUM(sum)/SUM(count)` ending `date(target_day, '-1 day')` | `23:59 UTC` of `feature_day` | Yes | Not fitted |
| `weekday_number`, `is_weekend` | `dim_date` (deterministic calendar) | Always known | Yes | Not fitted |
| `SimpleImputer(median)` | Pipeline preprocessing step | Computed during fit | Yes | Training rows only (`24` rows) |
| `StandardScaler` | Pipeline preprocessing step | Computed during fit | Yes | Training rows only (`24` rows) |
| `train_level` (anomaly baseline & fallback) | `target_mean_magnitude` | Computed during fit | Yes | Training rows only (`24` rows) |
| Range guard `[min, max]` | `FEATURES` | Computed during fit | Yes | Training rows only (`24` rows) |

* **Removed / excluded:** Any same-day aggregate (`target_event_count`, `target_magnitude_sum`, `coverage_status` derived from ingestion edge) is strictly excluded from `FEATURES` because it is unknown at `00:00 UTC` on `target_day`.

## 4. Baselines and evaluation design

* **Baselines (fitted on training rows only):**
  * `level_training_mean`: Constant forecast equal to the training-set mean of `target_mean_magnitude`.
  * `persistence_lag1`: Yesterday's (`date(target_day, '-1 day')`) daily mean magnitude, falling back to `level_training_mean` if yesterday had zero events.
* **Split:** Strictly chronological (no shuffling): first 75% (`24` days: `2026-10-22`–`2026-11-14`) for training; final 25% (`9` days: `2026-11-15`–`2026-11-29`) held out for the single final test evaluation.
* **Development scheme:** Expanding-window rolling-origin folds (`min_train=8`, `step=3`) strictly inside the `24`-day training period.
* **Metric:** Mean Absolute Error (**MAE**), matching the Problem Card's interpretable magnitude-unit error cost.

## 5. Models and tuning

* **Pipeline:** `SimpleImputer(strategy="median")` → `StandardScaler()` → `Ridge(alpha=alpha)` predicting the daily anomaly (`target_mean_magnitude - train_level`).
* **Tuning grid:** `alpha ∈ [0.01, 0.1, 1.0, 10.0, 100.0, 1000.0]`.
* **Selected setting:** `alpha = 100.0` (chosen by mean MAE across expanding-window rolling-origin folds inside `training_window` only; strong shrinkage toward the baseline level).
* **Range guard:** Falls back to `train_level` whenever any test feature lies outside its training `[min, max]`; **`6/9`** test rows triggered the guard fallback.

## 6. Diagnosis

With strong L2 regularization (`alpha = 100.0`) and `6/9` test rows falling back to the training mean guard, the model's test MAE (`0.2167`) is essentially tied with the level baseline (`0.2178`) and worse than persistence (`0.1682`). The primary diagnosis is **too little signal relative to daily noise and a short sample (`24` training days)**: the model correctly shrinks adjustments toward the baseline rather than overfitting.

## 7. The ceiling

* On the `23` consecutive-day training pairs, lag-1 autocorrelation of daily anomalies is **$\varphi = 0.4886$**.
* Under the AR(1) benchmark assumption, the theoretical best relative error vs. the level baseline is **$\sqrt{1 - \varphi^2} = 0.8725$** (~12.75% maximum reduction in error).
* On the test set, `persistence_lag1` captured a substantial portion of this short-term carryover (`0.1682` vs. `0.2178`), while the heavily regularized Ridge model (`0.2167`) stayed near the level baseline.

## 8. Results

| Forecast | Test MAE (`2026-11-15`..`2026-11-29`, `9` UTC days) |
|---|---:|
| **`persistence_lag1` (best baseline)** | **`0.1682`** |
| `daily_magnitude_ridge` (`alpha=100.0`, guarded: `6/9` fallbacks) | `0.2167` |
| `level_training_mean` | `0.2178` |

## 9. Uncertainty

Paired bootstrap of `MAE(model) - MAE(persistence_lag1)` resampling whole **UTC days** (`10,000` resamples; UTC days are the independent unit of forecast evaluation):

* **Difference:** **`+0.0485`**
* **95% confidence interval:** **`[-0.0765, +0.1751]`**

Because the interval includes zero, the performance difference between the Ridge model and the persistence baseline is **not statistically established** on this 9-day test window.

## 10. The model card

Saved at [`models/daily_magnitude_ridge.json`](../models/daily_magnitude_ridge.json) (artifact: `models/daily_magnitude_ridge.joblib`).

* `built_from_run_id`: `793b85f2`
* `training_window`: `["2026-10-22", "2026-11-14"]` (`24` rows)
* `test_window`: `["2026-11-15", "2026-11-29"]` (`9` rows)
* `settings`: `alpha=100.0` (chosen by rolling-origin CV inside training window only)
* `guard`: `6/9` test rows fell back to training mean

## 11. What would change the answer

Collecting a longer continuous daily series (months to years rather than 33 active days) would both reduce guard fallbacks and allow more rolling-origin folds. Adding geophysical features such as hypocenter depth (`depth_km`), tectonic plate boundary proximity, and aftershock-cluster indicators would address the missing signal that daily global averages currently cannot capture.