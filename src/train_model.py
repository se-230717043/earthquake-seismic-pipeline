"""Train, honestly tune, evaluate, and save the M7 daily earthquake magnitude model."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from db import BASE_DIR, DB_PATH

FEATURES = [
    "lag_1_event_count",
    "lag_1_mean_magnitude",
    "roll7_event_count",
    "roll7_mean_magnitude",
    "weekday_number",
    "is_weekend",
]
TARGET = "target_mean_magnitude"
ALPHA_GRID = [0.01, 0.1, 1.0, 10.0, 100.0, 1000.0]
MODEL_NAME = "daily_magnitude_ridge"
MODELS_DIR = Path(BASE_DIR) / "models"


def make_pipeline(alpha: float) -> Pipeline:
    return Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("model", Ridge(alpha=alpha)),
    ])


def rolling_origin_splits(train_df: pd.DataFrame, min_train: int = 8, step: int = 3):
    """Expanding-window time splits strictly inside the training set."""
    n = len(train_df)
    splits = []
    start = min_train
    while start < n:
        end = min(start + step, n)
        splits.append((train_df.iloc[:start], train_df.iloc[start:end]))
        start = end
    return splits


def choose_alpha(train_df: pd.DataFrame) -> tuple[float, dict]:
    splits = rolling_origin_splits(train_df)
    scores = {}
    for alpha in ALPHA_GRID:
        fold_maes = []
        for fit_df, val_df in splits:
            level = fit_df[TARGET].mean()
            pipe = make_pipeline(alpha)
            pipe.fit(fit_df[FEATURES], fit_df[TARGET] - level)
            preds = level + pipe.predict(val_df[FEATURES])
            fold_maes.append(mean_absolute_error(val_df[TARGET], preds))
        scores[str(alpha)] = round(float(np.mean(fold_maes)), 6)
    best_alpha = float(min(scores, key=scores.get))
    return best_alpha, scores


def paired_bootstrap(test_df: pd.DataFrame, err_model, err_base, n_reps: int = 10_000, seed: int = 42):
    """Paired bootstrap of MAE(model) - MAE(baseline) resampling whole UTC days."""
    rng = np.random.default_rng(seed)
    a = np.asarray(err_model, dtype=float)
    b = np.asarray(err_base, dtype=float)
    n = len(a)
    diffs = []
    for _ in range(n_reps):
        idx = rng.integers(0, n, size=n)
        diffs.append(float(a[idx].mean() - b[idx].mean()))
    low, high = np.percentile(diffs, [2.5, 97.5])
    return round(float(a.mean() - b.mean()), 4), round(float(low), 4), round(float(high), 4)


def compute_ceiling(train_df: pd.DataFrame) -> dict:
    """Estimate lag-1 autocorrelation phi and theoretical relative MAE ceiling on training rows."""
    level = train_df[TARGET].mean()
    valid = train_df.dropna(subset=["lag_1_mean_magnitude"])
    if len(valid) < 3:
        return {"phi": None, "relative_error_ceiling": None, "note": "Insufficient consecutive days"}
    today = valid[TARGET] - level
    yesterday = valid["lag_1_mean_magnitude"] - level
    phi = float(np.corrcoef(today, yesterday)[0, 1])
    if np.isnan(phi):
        phi = 0.0
    ceiling = float(np.sqrt(max(0.0, 1.0 - phi ** 2)))
    return {
        "phi": round(phi, 4),
        "relative_error_ceiling": round(ceiling, 4),
        "rows_used": int(len(valid)),
    }


def train_and_evaluate(db_path=None, run_id="manual"):
    target_db = Path(db_path or os.environ.get("PIPELINE_DB_PATH") or DB_PATH)
    con = sqlite3.connect(f"file:{target_db.as_posix()}?mode=ro", uri=True)
    try:
        df = pd.read_sql_query(
            "SELECT * FROM model_training_daily ORDER BY target_day ASC",
            con,
        )
    finally:
        con.close()

    if len(df) < 12:
        raise RuntimeError(f"Not enough training rows ({len(df)}) for time-based split.")

    split_idx = int(len(df) * 0.75)
    train_df = df.iloc[:split_idx].copy().reset_index(drop=True)
    test_df = df.iloc[split_idx:].copy().reset_index(drop=True)

    # Baselines fitted on training rows ONLY
    train_level = float(train_df[TARGET].mean())
    base_level_train_pred = np.full(len(train_df), train_level)
    base_level_test_pred = np.full(len(test_df), train_level)

    base_pers_train_pred = train_df["lag_1_mean_magnitude"].fillna(train_level).to_numpy()
    base_pers_test_pred = test_df["lag_1_mean_magnitude"].fillna(train_level).to_numpy()

    # Tune alpha strictly on training rows via rolling origins
    best_alpha, alpha_scores = choose_alpha(train_df)

    # Fit final pipeline on all training rows (target expressed as anomaly from train_level)
    pipe = make_pipeline(best_alpha)
    pipe.fit(train_df[FEATURES], train_df[TARGET] - train_level)

    # Simple range guard on numeric features based on training min/max
    bounds = {
        col: (float(train_df[col].min()), float(train_df[col].max()))
        for col in FEATURES
        if train_df[col].notna().any()
    }
    raw_test_pred = train_level + pipe.predict(test_df[FEATURES])
    guarded_test_pred = raw_test_pred.copy()
    guard_fallbacks = 0
    for i, row in test_df.iterrows():
        out_of_range = False
        for col, (lo, hi) in bounds.items():
            val = row[col]
            if pd.notna(val) and (val < lo or val > hi):
                out_of_range = True
                break
        if out_of_range:
            guarded_test_pred[i] = train_level
            guard_fallbacks += 1

    train_pred = train_level + pipe.predict(train_df[FEATURES])

    # Metrics (MAE)
    train_mae_model = round(float(mean_absolute_error(train_df[TARGET], train_pred)), 4)
    train_mae_level = round(float(mean_absolute_error(train_df[TARGET], base_level_train_pred)), 4)
    train_mae_pers = round(float(mean_absolute_error(train_df[TARGET], base_pers_train_pred)), 4)

    test_mae_model = round(float(mean_absolute_error(test_df[TARGET], guarded_test_pred)), 4)
    test_mae_level = round(float(mean_absolute_error(test_df[TARGET], base_level_test_pred)), 4)
    test_mae_pers = round(float(mean_absolute_error(test_df[TARGET], base_pers_test_pred)), 4)

    # Choose best baseline on test for paired comparison
    if test_mae_level <= test_mae_pers:
        best_base_name = "level_training_mean"
        best_base_pred = base_level_test_pred
    else:
        best_base_name = "persistence_lag1"
        best_base_pred = base_pers_test_pred

    err_model = np.abs(test_df[TARGET].to_numpy() - guarded_test_pred)
    err_base = np.abs(test_df[TARGET].to_numpy() - best_base_pred)
    diff, ci_low, ci_high = paired_bootstrap(test_df, err_model, err_base)

    ceiling = compute_ceiling(train_df)

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    model_path = MODELS_DIR / f"{MODEL_NAME}.joblib"
    card_path = MODELS_DIR / f"{MODEL_NAME}.json"

    joblib.dump({"pipeline": pipe, "train_level": train_level, "bounds": bounds}, model_path)

    actual_run_id = str(df["built_from_run_id"].iloc[-1]) if "built_from_run_id" in df.columns else run_id
    card = {
        "target": "Daily mean earthquake magnitude (mean_magnitude) of usable events on target_day",
        "unit": "one row = one UTC calendar day with >= 1 usable earthquake event",
        "prediction_time": "00:00 UTC on target_day (1-day-ahead forecast)",
        "built_from_run_id": actual_run_id if actual_run_id != "manual" else run_id,
        "training_window": [str(train_df["target_day"].iloc[0]), str(train_df["target_day"].iloc[-1])],
        "training_rows": int(len(train_df)),
        "test_window": [str(test_df["target_day"].iloc[0]), str(test_df["target_day"].iloc[-1])],
        "test_rows": int(len(test_df)),
        "features": FEATURES,
        "model": "SimpleImputer(median) + StandardScaler + Ridge (target as anomaly from training mean)",
        "settings": {"alpha": best_alpha, "alpha_grid_mae": alpha_scores},
        "settings_chosen_by": "mean MAE across expanding-window rolling-origin folds inside training_window only",
        "baselines": {
            "level_training_mean": round(train_level, 4),
            "persistence_lag1": "previous UTC calendar day mean magnitude (fallback to training mean if missing)",
        },
        "metrics": {
            "metric": "MAE",
            "train": {
                "model": train_mae_model,
                "level_training_mean": train_mae_level,
                "persistence_lag1": train_mae_pers,
            },
            "test": {
                "model": test_mae_model,
                "level_training_mean": test_mae_level,
                "persistence_lag1": test_mae_pers,
            },
        },
        "ceiling": ceiling,
        "uncertainty": f"model - {best_base_name}, paired bootstrap over {len(test_df)} UTC test days (10,000 resamples): {diff} [{ci_low}, {ci_high}]",
        "guard": f"fall back to training mean when any feature lies outside training [min, max]; {guard_fallbacks} of {len(test_df)} test rows fell back",
        "known_limits": "Short ~39-day global snapshot with strong spatial/temporal clustering; no depth, fault-line, or local-timezone features; baseline may match or beat linear models.",
    }

    card_path.write_text(json.dumps(card, indent=2), encoding="utf-8")

    print(f"model saved: {model_path}")
    print(f"model card:  {card_path}")
    print(f"train_rows={len(train_df)} ({card['training_window'][0]}..{card['training_window'][1]})")
    print(f"test_rows={len(test_df)} ({card['test_window'][0]}..{card['test_window'][1]})")
    print(f"best_alpha={best_alpha} | test MAE: model={test_mae_model}, level={test_mae_level}, persistence={test_mae_pers}")
    print(f"ceiling: {ceiling}")
    print(f"uncertainty: {card['uncertainty']}")
    print(f"guard fallbacks: {guard_fallbacks}/{len(test_df)}")
    return card


def main():
    parser = argparse.ArgumentParser(description="Train and evaluate the M7 model.")
    parser.add_argument("--run-id", default="manual", help="Pipeline run_id")
    args = parser.parse_args()
    try:
        train_and_evaluate(run_id=args.run_id)
    except Exception as exc:
        print(f"[ERROR] train_model failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())