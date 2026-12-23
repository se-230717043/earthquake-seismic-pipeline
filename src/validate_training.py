"""Validate the M7 daily training table against the M6 serving layer."""

import argparse
import os
import sys

from db import DB_PATH, connect

CHECK_ORDER = (
    "valid_targets",
    "feature_time",
    "one_row_per_unit",
)
FLOAT_TOLERANCE = 1e-9


def run_validations(db_path=None, only=None):
    target_db = db_path or os.environ.get("PIPELINE_DB_PATH") or DB_PATH
    con = connect(target_db, must_exist=True)
    selected = set(only or CHECK_ORDER)
    unknown = selected.difference(CHECK_ORDER)
    if unknown:
        raise ValueError(f"Unknown training check(s): {sorted(unknown)}")
    failures = 0
    try:
        if "one_row_per_unit" in selected:
            dups = con.execute("""
                SELECT COUNT(*) FROM (
                    SELECT target_day FROM model_training_daily
                    GROUP BY target_day HAVING COUNT(*) <> 1
                )
            """).fetchone()[0]
            total = con.execute("SELECT COUNT(*) FROM model_training_daily").fetchone()[0]
            if dups == 0 and total > 0:
                print(f"PASS training.one_row_per_unit {total} unique target_day rows")
            else:
                print(f"STOP training.one_row_per_unit duplicate_days={dups}, total_rows={total}")
                failures += 1

        if "feature_time" in selected:
            bad_time = con.execute("""
                SELECT COUNT(*) FROM model_training_daily
                WHERE feature_day <> date(target_day, '-1 day')
            """).fetchone()[0]
            if bad_time == 0:
                print("PASS training.feature_time every row uses feature_day = date(target_day, '-1 day')")
            else:
                print(f"STOP training.feature_time mismatched_feature_days={bad_time}")
                failures += 1

        if "valid_targets" in selected:
            mismatches = con.execute("""
                WITH expected AS (
                    SELECT d.utc_date AS target_day,
                           SUM(f.event_count) AS event_count,
                           SUM(f.magnitude_sum) AS magnitude_sum
                    FROM dim_date AS d
                    JOIN fact_earthquake_event AS f ON f.date_key = d.date_key
                    GROUP BY d.utc_date
                ),
                keys AS (
                    SELECT target_day FROM expected
                    UNION
                    SELECT target_day FROM model_training_daily
                )
                SELECT COUNT(*)
                FROM keys AS k
                LEFT JOIN expected AS e ON e.target_day = k.target_day
                LEFT JOIN model_training_daily AS t ON t.target_day = k.target_day
                WHERE e.target_day IS NULL
                   OR t.target_day IS NULL
                   OR e.event_count <> t.target_event_count
                   OR ABS(e.magnitude_sum - t.target_magnitude_sum) > ?
            """, (FLOAT_TOLERANCE,)).fetchone()[0]
            if mismatches == 0:
                print("PASS training.valid_targets all training targets match serving layer")
            else:
                print(f"STOP training.valid_targets mismatched_target_days={mismatches}")
                failures += 1
    finally:
        con.close()
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description="Validate the M7 daily training table.")
    parser.add_argument("--only", choices=CHECK_ORDER, action="append", help="Run only the named STOP check")
    args = parser.parse_args()
    try:
        return run_validations(only=args.only)
    except Exception as exc:
        print(f"STOP training.setup {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())