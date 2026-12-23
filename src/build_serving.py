"""Transactionally rebuild the M6 serving star from the cleaned core tables."""

import argparse
import os
import sys
import time

from db import BASE_DIR, DB_PATH, connect, parse_run_time

SCHEMA_PATH = os.path.join(BASE_DIR, "sql", "serving_schema.sql")
SERVING_TABLES = ("fact_earthquake_event", "dim_location", "dim_date")


def build_serving(db_path=None, run_time_str=None):
    """Drop and recreate the serving star atomically; return build metrics."""
    _ = parse_run_time(run_time_str)
    target_db = db_path or os.environ.get("PIPELINE_DB_PATH") or DB_PATH
    con = connect(target_db, must_exist=True)
    started = time.perf_counter()
    try:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as handle:
            schema_sql = handle.read()
        con.execute("BEGIN IMMEDIATE")
        con.execute("DROP TABLE IF EXISTS model_training_daily")
        for table in SERVING_TABLES:
            con.execute(f'DROP TABLE IF EXISTS "{table}"')
        # sqlite3.executescript() commits a pending transaction implicitly.
        # Execute the three fixed DDL statements separately so DROP, CREATE,
        # INSERT, validation, and COMMIT remain one atomic unit.
        for statement in schema_sql.split(";"):
            if statement.strip():
                con.execute(statement)

        con.execute("""
            WITH RECURSIVE bounds AS (
                SELECT date(MIN(e.event_time)) AS first_day,
                       date(MAX(e.event_time)) AS last_day
                FROM earthquake_events_clean AS e
                JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
                WHERE e.magnitude_flag IN (?, ?)
                  AND l.coordinate_flag = ?
                  AND l.elevation_flag = ?
            ),
            dates(utc_date, first_day, last_day) AS (
                SELECT first_day, first_day, last_day FROM bounds
                WHERE first_day IS NOT NULL
                UNION ALL
                SELECT date(utc_date, '+1 day'), first_day, last_day
                FROM dates
                WHERE utc_date < last_day
            )
            INSERT INTO dim_date (
                date_key, utc_date, year, month, day, weekday_number,
                weekday_name, is_weekend, coverage_status, is_valid_day
            )
            SELECT CAST(strftime('%Y%m%d', utc_date) AS INTEGER),
                   utc_date,
                   CAST(strftime('%Y', utc_date) AS INTEGER),
                   CAST(strftime('%m', utc_date) AS INTEGER),
                   CAST(strftime('%d', utc_date) AS INTEGER),
                   CAST(strftime('%w', utc_date) AS INTEGER),
                   CASE strftime('%w', utc_date)
                       WHEN '0' THEN 'Sunday' WHEN '1' THEN 'Monday'
                       WHEN '2' THEN 'Tuesday' WHEN '3' THEN 'Wednesday'
                       WHEN '4' THEN 'Thursday' WHEN '5' THEN 'Friday'
                       ELSE 'Saturday' END,
                   CASE WHEN strftime('%w', utc_date) IN ('0', '6') THEN 1 ELSE 0 END,
                   CASE WHEN utc_date IN (first_day, last_day) THEN 'partial_edge' ELSE 'unknown' END,
                   CASE WHEN utc_date IN (first_day, last_day) THEN 0 ELSE NULL END
            FROM dates
        """, ("ok", "unusual_high", "ok", "ok"))

        con.execute("""
            INSERT INTO dim_location (
                location_key, source_id, latitude, longitude, elevation_m,
                elevation_band, spatial_cell_10deg
            )
            SELECT location_key,
                   source_id,
                   latitude,
                   longitude,
                   elevation,
                   CASE
                       WHEN elevation <= 0 THEN 'At/below sea level'
                       WHEN elevation <= 500 THEN 'Lowland (0-500 m)'
                       ELSE 'Highland (>500 m)'
                   END,
                   CAST(CAST(floor(latitude / 10.0) AS INTEGER) AS TEXT)
                       || '_' ||
                   CAST(CAST(floor(longitude / 10.0) AS INTEGER) AS TEXT)
            FROM elevation_locations_clean
            WHERE coordinate_flag = ? AND elevation_flag = ?
            ORDER BY location_key
        """, ("ok", "ok"))

        con.execute("""
            INSERT INTO fact_earthquake_event (
                event_id, date_key, location_key, event_time_utc,
                magnitude_flag, event_count, magnitude_sum, magnitude_count
            )
            SELECT e.event_id,
                   CAST(strftime('%Y%m%d', e.event_time) AS INTEGER),
                   d.location_key,
                   e.event_time,
                   e.magnitude_flag,
                   1,
                   e.magnitude,
                   1
            FROM earthquake_events_clean AS e
            JOIN dim_location AS d ON d.source_id = e.location_source_id
            WHERE e.magnitude_flag IN (?, ?)
            ORDER BY e.event_id
        """, ("ok", "unusual_high"))

        if os.environ.get("SIMULATE_SERVING_BUILD_FAIL") == "1":
            raise RuntimeError("Simulated serving build failure before COMMIT")

        fk_errors = con.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise RuntimeError(f"Serving build produced {len(fk_errors)} foreign-key error(s)")
        con.commit()
        counts = {
            table: con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in reversed(SERVING_TABLES)
        }
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        print(f"serving rows: {counts}")
        print(f"serving build: {elapsed_ms:.2f} ms; one transaction committed")
        print("STATUS: COMPLETE")
        return {"counts": counts, "elapsed_ms": elapsed_ms}
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser(description="Build the M6 serving layer.")
    parser.add_argument("--run-time", help="Pipeline clock in ISO-8601 UTC")
    args = parser.parse_args()
    try:
        build_serving(run_time_str=args.run_time)
    except Exception as exc:
        print(f"[ERROR] serving build rolled back: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
