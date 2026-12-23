"""Transactionally build the M7 daily modeling table from the M6 serving star."""

import argparse
import os
import sys
import time

from db import DB_PATH, connect, parse_run_time

TRAINING_TABLE = "model_training_daily"


def build_training(db_path=None, run_time_str=None, run_id="manual"):
    """Drop and recreate model_training_daily atomically; return build metrics."""
    _ = parse_run_time(run_time_str)
    target_db = db_path or os.environ.get("PIPELINE_DB_PATH") or DB_PATH
    con = connect(target_db, must_exist=True)
    started = time.perf_counter()
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute(f'DROP TABLE IF EXISTS "{TRAINING_TABLE}"')

        con.execute("""
            -- Grain: one row per UTC calendar day (target_day) with at least one usable served event.
            CREATE TABLE model_training_daily (
                target_day TEXT NOT NULL PRIMARY KEY,
                date_key INTEGER NOT NULL UNIQUE,
                feature_day TEXT NOT NULL,
                target_event_count INTEGER NOT NULL CHECK (target_event_count >= 1),
                target_magnitude_sum REAL NOT NULL,
                target_mean_magnitude REAL NOT NULL,
                weekday_number INTEGER NOT NULL CHECK (weekday_number BETWEEN 0 AND 6),
                is_weekend INTEGER NOT NULL CHECK (is_weekend IN (0, 1)),
                coverage_status TEXT NOT NULL,
                lag_1_event_count INTEGER,
                lag_1_mean_magnitude REAL,
                roll7_event_count INTEGER NOT NULL,
                roll7_magnitude_sum REAL NOT NULL,
                roll7_days_with_events INTEGER NOT NULL,
                roll7_mean_magnitude REAL,
                built_from_run_id TEXT NOT NULL,
                FOREIGN KEY (date_key) REFERENCES dim_date(date_key)
            ) STRICT
        """)

        con.execute("""
            WITH daily AS (
                SELECT d.date_key,
                       d.utc_date,
                       d.weekday_number,
                       d.is_weekend,
                       d.coverage_status,
                       COALESCE(SUM(f.event_count), 0) AS event_count,
                       COALESCE(SUM(f.magnitude_sum), 0.0) AS magnitude_sum,
                       COALESCE(SUM(f.magnitude_count), 0) AS magnitude_count
                FROM dim_date AS d
                LEFT JOIN fact_earthquake_event AS f ON f.date_key = d.date_key
                GROUP BY d.date_key, d.utc_date, d.weekday_number, d.is_weekend, d.coverage_status
            ),
            features AS (
                SELECT cur.utc_date AS target_day,
                       cur.date_key,
                       date(cur.utc_date, '-1 day') AS feature_day,
                       cur.event_count AS target_event_count,
                       cur.magnitude_sum AS target_magnitude_sum,
                       cur.magnitude_sum / cur.magnitude_count AS target_mean_magnitude,
                       cur.weekday_number,
                       cur.is_weekend,
                       cur.coverage_status,
                       prev.event_count AS lag_1_event_count,
                       CASE
                           WHEN prev.magnitude_count > 0
                           THEN prev.magnitude_sum / prev.magnitude_count
                           ELSE NULL
                       END AS lag_1_mean_magnitude,
                       (
                           SELECT COALESCE(SUM(h.event_count), 0)
                           FROM daily AS h
                           WHERE h.utc_date BETWEEN date(cur.utc_date, '-7 day') AND date(cur.utc_date, '-1 day')
                       ) AS roll7_event_count,
                       (
                           SELECT COALESCE(SUM(h.magnitude_sum), 0.0)
                           FROM daily AS h
                           WHERE h.utc_date BETWEEN date(cur.utc_date, '-7 day') AND date(cur.utc_date, '-1 day')
                       ) AS roll7_magnitude_sum,
                       (
                           SELECT COUNT(*)
                           FROM daily AS h
                           WHERE h.utc_date BETWEEN date(cur.utc_date, '-7 day') AND date(cur.utc_date, '-1 day')
                             AND h.event_count > 0
                       ) AS roll7_days_with_events,
                       (
                           SELECT CASE
                               WHEN COALESCE(SUM(h.magnitude_count), 0) > 0
                               THEN SUM(h.magnitude_sum) / SUM(h.magnitude_count)
                               ELSE NULL
                           END
                           FROM daily AS h
                           WHERE h.utc_date BETWEEN date(cur.utc_date, '-7 day') AND date(cur.utc_date, '-1 day')
                       ) AS roll7_mean_magnitude,
                       :run_id AS built_from_run_id
                FROM daily AS cur
                LEFT JOIN daily AS prev
                    ON prev.utc_date = date(cur.utc_date, '-1 day')
                WHERE cur.event_count > 0
            )
            INSERT INTO model_training_daily (
                target_day, date_key, feature_day,
                target_event_count, target_magnitude_sum, target_mean_magnitude,
                weekday_number, is_weekend, coverage_status,
                lag_1_event_count, lag_1_mean_magnitude,
                roll7_event_count, roll7_magnitude_sum, roll7_days_with_events, roll7_mean_magnitude,
                built_from_run_id
            )
            SELECT target_day, date_key, feature_day,
                   target_event_count, target_magnitude_sum, target_mean_magnitude,
                   weekday_number, is_weekend, coverage_status,
                   lag_1_event_count, lag_1_mean_magnitude,
                   roll7_event_count, roll7_magnitude_sum, roll7_days_with_events, roll7_mean_magnitude,
                   built_from_run_id
            FROM features
            ORDER BY target_day
        """, {"run_id": run_id})

        if os.environ.get("SIMULATE_TRAINING_BUILD_FAIL") == "1":
            raise RuntimeError("Simulated training build failure before COMMIT")

        fk_errors = con.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise RuntimeError(f"Training build produced {len(fk_errors)} foreign-key error(s)")

        con.commit()
        row_count = con.execute(f'SELECT COUNT(*) FROM "{TRAINING_TABLE}"').fetchone()[0]
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        print(f"training rows: {row_count} (run_id={run_id})")
        print(f"training build: {elapsed_ms:.2f} ms; one transaction committed")
        return {"rows": row_count, "elapsed_ms": elapsed_ms}
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser(description="Build the M7 daily training table.")
    parser.add_argument("--run-time", help="Pipeline clock in ISO-8601 UTC")
    parser.add_argument("--run-id", default="manual", help="Pipeline run_id that built this table")
    args = parser.parse_args()
    try:
        build_training(run_time_str=args.run_time, run_id=args.run_id)
    except Exception as exc:
        print(f"[ERROR] training build rolled back: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())