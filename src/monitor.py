"""External out-of-band health monitor reading pipeline_log.db and earthquake.db read-only."""

import argparse
from datetime import timedelta
import os
import sqlite3
import sys

from db import DB_PATH, LOG_DB_PATH, format_utc, parse_run_time

MAX_LAST_SUCCESS_AGE_HOURS = 2.0
MAX_RUN_GAP_HOURS = 2.0
GAP_LOOKBACK_DAYS = 7
MAX_DATA_FRESHNESS_HOURS = 6.0


def connect_readonly(path):
    if not os.path.exists(path):
        raise FileNotFoundError(f"Database not found for monitoring: {path}")
    uri = f"file:{os.path.abspath(path)}?mode=ro"
    return sqlite3.connect(uri, uri=True)


def run_monitor(now_str=None, db_path=None, log_db_path=None):
    now_dt = parse_run_time(now_str)
    now_iso = format_utc(now_dt)
    target_db = db_path or os.environ.get("PIPELINE_DB_PATH") or DB_PATH
    target_log = log_db_path or os.environ.get("PIPELINE_LOG_DB_PATH") or LOG_DB_PATH

    alarms = 0

    try:
        log_con = connect_readonly(target_log)
        data_con = connect_readonly(target_db)
    except FileNotFoundError as exc:
        print(f"ALARM setup: {exc}")
        return 1

    try:
        # 1. Last success check
        row = log_con.execute("""
            SELECT MAX(run_time) AS last_success,
                   ROUND((julianday(?) - julianday(MAX(run_time))) * 24.0, 2) AS hours_ago
            FROM (
                SELECT run_id, run_time
                FROM pipeline_run
                GROUP BY run_id
                HAVING COUNT(*) >= 5 AND MAX(exit_code) = 0
            )
        """, (now_iso,)).fetchone()
        last_success, hours_ago = row if row else (None, None)
        if last_success is None or hours_ago is None or hours_ago > MAX_LAST_SUCCESS_AGE_HOURS:
            print(f"ALARM last_success: latest full success={last_success} ({hours_ago}h ago > {MAX_LAST_SUCCESS_AGE_HOURS}h)")
            alarms += 1
        else:
            print(f"PASS last_success: latest full success at {last_success} ({hours_ago}h ago <= {MAX_LAST_SUCCESS_AGE_HOURS}h)")

        # 2. Gaps between consecutive runs
        since_iso = format_utc(now_dt - timedelta(days=GAP_LOOKBACK_DAYS))
        gap_rows = log_con.execute("""
            WITH runs AS (
                SELECT DISTINCT run_time
                FROM pipeline_run
                WHERE run_time >= ? AND run_time <= ?
            ),
            ordered AS (
                SELECT LAG(run_time) OVER (ORDER BY run_time) AS prev_run,
                       run_time,
                       ROUND((julianday(run_time) - julianday(LAG(run_time) OVER (ORDER BY run_time))) * 24.0, 2) AS gap_hours
                FROM runs
            )
            SELECT prev_run, run_time, gap_hours
            FROM ordered
            WHERE gap_hours > ?
            ORDER BY run_time DESC
        """, (since_iso, now_iso, MAX_RUN_GAP_HOURS)).fetchall()
        if gap_rows:
            prev_r, curr_r, gap_h = gap_rows[0]
            print(f"ALARM gaps: detected {len(gap_rows)} gap(s) > {MAX_RUN_GAP_HOURS}h (latest: {prev_r} -> {curr_r}, {gap_h}h)")
            alarms += 1
        else:
            print(f"PASS gaps: no gaps > {MAX_RUN_GAP_HOURS}h in runs since {since_iso}")

        # 3. Completeness against a calendar of hourly periods
        first_run_row = log_con.execute("SELECT MIN(run_time) FROM pipeline_run").fetchone()
        first_run_str = first_run_row[0] if first_run_row else None
        if not first_run_str:
            print("ALARM completeness: no runs recorded in pipeline_run")
            alarms += 1
        else:
            first_dt = parse_run_time(first_run_str).replace(minute=0, second=0)
            end_hour_dt = now_dt.replace(minute=0, second=0)
            missing_hours = log_con.execute("""
                WITH RECURSIVE periods(p) AS (
                    SELECT ?
                    UNION ALL
                    SELECT strftime('%Y-%m-%dT%H:%M:%SZ', p, '+1 hour')
                    FROM periods
                    WHERE p < ?
                )
                SELECT p
                FROM periods
                LEFT JOIN (
                    SELECT DISTINCT strftime('%Y-%m-%dT%H:00:00Z', run_time) AS run_hour
                    FROM pipeline_run
                    WHERE exit_code = 0
                ) r ON r.run_hour = periods.p
                WHERE r.run_hour IS NULL
            """, (format_utc(first_dt), format_utc(end_hour_dt))).fetchall()
            if missing_hours:
                sample = ", ".join(r[0] for r in missing_hours[:3])
                print(f"ALARM completeness: {len(missing_hours)} expected hourly slot(s) missing runs (e.g., {sample})")
                alarms += 1
            else:
                print(f"PASS completeness: all expected hourly slots since {format_utc(first_dt)} have successful runs")

        # 4. Freshness from --now
        fresh_row = data_con.execute("""
            SELECT MAX(event_time),
                   ROUND((julianday(?) - julianday(MAX(event_time))) * 24.0, 2)
            FROM earthquake_events_clean
            WHERE magnitude IS NOT NULL
        """, (now_iso,)).fetchone()
        latest_obs, obs_age = fresh_row if fresh_row else (None, None)
        if latest_obs is None or obs_age is None or obs_age > MAX_DATA_FRESHNESS_HOURS:
            print(f"ALARM freshness: latest earthquake event={latest_obs} ({obs_age}h old > {MAX_DATA_FRESHNESS_HOURS}h)")
            alarms += 1
        else:
            print(f"PASS freshness: latest earthquake event at {latest_obs} ({obs_age}h old <= {MAX_DATA_FRESHNESS_HOURS}h)")

    finally:
        log_con.close()
        data_con.close()

    return 1 if alarms > 0 else 0


def main():
    parser = argparse.ArgumentParser(description="External monitor for the earthquake pipeline.")
    parser.add_argument("--now", help="Reference clock in ISO-8601 UTC (default: current UTC)")
    args = parser.parse_args()
    sys.exit(run_monitor(now_str=args.now))


if __name__ == "__main__":
    main()
