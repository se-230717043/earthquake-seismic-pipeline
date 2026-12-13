"""Validate the M6 serving layer against the cleaned core."""

import argparse
import os
import sys

from db import DB_PATH, connect
from serving_queries import execute_equivalence

CHECK_ORDER = (
    "reconciliation",
    "exactly_once",
    "dimension_rows",
    "additive_parts",
    "additive_by_location",
    "additive_by_period",
    "query_equivalence",
)

USABLE_CORE_PARAMS = ("ok", "unusual_high", "ok", "ok")
FLOAT_TOLERANCE = 1e-9


def _usable_core_predicate(alias="e"):
    return f"""{alias}.magnitude_flag IN (?, ?)
        AND EXISTS (
            SELECT 1 FROM elevation_locations_clean AS l
            WHERE l.source_id = {alias}.location_source_id
              AND l.coordinate_flag = ? AND l.elevation_flag = ?
        )"""


def _additive_group_mismatches(con, group):
    if group == "location":
        expected_key = "e.location_source_id"
        actual_key = "l.source_id"
        actual_from = """fact_earthquake_event AS f
            JOIN dim_location AS l ON l.location_key = f.location_key"""
    elif group == "period":
        expected_key = "date(e.event_time)"
        actual_key = "d.utc_date"
        actual_from = """fact_earthquake_event AS f
            JOIN dim_date AS d ON d.date_key = f.date_key"""
    else:
        raise ValueError(group)

    sql = f"""
        WITH expected AS (
            SELECT {expected_key} AS group_key,
                   COUNT(*) AS event_count,
                   COALESCE(SUM(e.magnitude), 0.0) AS magnitude_sum,
                   COUNT(e.magnitude) AS magnitude_count
            FROM earthquake_events_clean AS e
            WHERE {_usable_core_predicate()}
            GROUP BY group_key
        ),
        actual AS (
            SELECT {actual_key} AS group_key,
                   COALESCE(SUM(f.event_count), 0) AS event_count,
                   COALESCE(SUM(f.magnitude_sum), 0.0) AS magnitude_sum,
                   COALESCE(SUM(f.magnitude_count), 0) AS magnitude_count
            FROM {actual_from}
            GROUP BY group_key
        ),
        keys AS (
            SELECT group_key FROM expected
            UNION
            SELECT group_key FROM actual
        )
        SELECT COUNT(*)
        FROM keys AS k
        LEFT JOIN expected AS e ON e.group_key = k.group_key
        LEFT JOIN actual AS a ON a.group_key = k.group_key
        WHERE e.group_key IS NULL
           OR a.group_key IS NULL
           OR e.event_count <> a.event_count
           OR ABS(e.magnitude_sum - a.magnitude_sum) > ?
           OR e.magnitude_count <> a.magnitude_count
    """
    return con.execute(sql, (*USABLE_CORE_PARAMS, FLOAT_TOLERANCE)).fetchone()[0]


def run_validations(db_path=None, only=None):
    target_db = db_path or os.environ.get("PIPELINE_DB_PATH") or DB_PATH
    con = connect(target_db, must_exist=True)
    selected = set(only or CHECK_ORDER)
    unknown = selected.difference(CHECK_ORDER)
    if unknown:
        raise ValueError(f"Unknown serving check(s): {sorted(unknown)}")
    failures = 0
    try:
        if "reconciliation" in selected:
            expected = con.execute(
                f"SELECT COUNT(*) FROM earthquake_events_clean AS e WHERE {_usable_core_predicate()}",
                USABLE_CORE_PARAMS,
            ).fetchone()[0]
            actual = con.execute("SELECT COUNT(*) FROM fact_earthquake_event").fetchone()[0]
            if actual == expected:
                print(f"PASS serving.reconciliation fact rows={actual}, usable core rows={expected}")
            else:
                print(f"STOP serving.reconciliation fact rows={actual}, usable core rows={expected}")
                failures += 1

        if "exactly_once" in selected:
            mismatch = con.execute(f"""
                WITH expected AS (
                    SELECT event_id FROM earthquake_events_clean AS e
                    WHERE {_usable_core_predicate()}
                ),
                missing AS (
                    SELECT event_id FROM expected
                    EXCEPT SELECT event_id FROM fact_earthquake_event
                ),
                extra AS (
                    SELECT event_id FROM fact_earthquake_event
                    EXCEPT SELECT event_id FROM expected
                ),
                differences AS (
                    SELECT event_id FROM missing
                    UNION ALL
                    SELECT event_id FROM extra
                )
                SELECT COUNT(*) FROM differences
            """, USABLE_CORE_PARAMS).fetchone()[0]
            duplicates = con.execute("""
                SELECT COUNT(*) FROM (
                    SELECT event_id FROM fact_earthquake_event
                    GROUP BY event_id HAVING COUNT(*) <> ?
                )
            """, (1,)).fetchone()[0]
            if mismatch == 0 and duplicates == 0:
                print("PASS serving.exactly_once every usable core event appears exactly once")
            else:
                print(f"STOP serving.exactly_once mismatched_ids={mismatch}, duplicate_ids={duplicates}")
                failures += 1

        if "dimension_rows" in selected:
            missing = con.execute("""
                SELECT COUNT(*)
                FROM fact_earthquake_event AS f
                LEFT JOIN dim_date AS d ON d.date_key = f.date_key
                LEFT JOIN dim_location AS l ON l.location_key = f.location_key
                WHERE d.date_key IS NULL OR l.location_key IS NULL
            """).fetchone()[0]
            if missing == 0:
                print("PASS serving.dimension_rows every fact has date and location rows")
            else:
                print(f"STOP serving.dimension_rows orphan_facts={missing}")
                failures += 1

        if "additive_parts" in selected:
            fact = con.execute("""
                SELECT COALESCE(SUM(event_count), 0),
                       COALESCE(SUM(magnitude_sum), 0.0),
                       COALESCE(SUM(magnitude_count), 0)
                FROM fact_earthquake_event
            """).fetchone()
            core = con.execute(f"""
                SELECT COUNT(*), COALESCE(SUM(magnitude), 0.0), COUNT(magnitude)
                FROM earthquake_events_clean AS e
                WHERE {_usable_core_predicate()}
            """, USABLE_CORE_PARAMS).fetchone()
            agrees = fact[0] == core[0] and abs(fact[1] - core[1]) < FLOAT_TOLERANCE and fact[2] == core[2]
            if agrees:
                print(f"PASS serving.additive_parts count={fact[0]}, magnitude_sum={fact[1]:.6f}")
            else:
                print(f"STOP serving.additive_parts fact={fact}, core={core}")
                failures += 1

        if "additive_by_location" in selected:
            mismatches = _additive_group_mismatches(con, "location")
            if mismatches == 0:
                print("PASS serving.additive_by_location all location-level count/sum parts reconcile")
            else:
                print(f"STOP serving.additive_by_location mismatched_location_groups={mismatches}")
                failures += 1

        if "additive_by_period" in selected:
            mismatches = _additive_group_mismatches(con, "period")
            if mismatches == 0:
                print("PASS serving.additive_by_period all UTC-date count/sum parts reconcile")
            else:
                print(f"STOP serving.additive_by_period mismatched_utc_dates={mismatches}")
                failures += 1

        if "query_equivalence" in selected:
            for name, result in execute_equivalence(con).items():
                if result["equivalent"]:
                    print(f"PASS serving.query_equivalence {name} core_rows={len(result['core_rows'])}")
                else:
                    print(
                        f"STOP serving.query_equivalence {name} "
                        f"core_rows={len(result['core_rows'])} serving_rows={len(result['serving_rows'])}"
                    )
                    failures += 1

        coverage = dict(con.execute(
            "SELECT coverage_status, COUNT(*) FROM dim_date GROUP BY coverage_status"
        ).fetchall())
        zero_event_days = con.execute("""
            SELECT COUNT(*) FROM (
                SELECT d.date_key
                FROM dim_date AS d
                LEFT JOIN fact_earthquake_event AS f ON f.date_key = d.date_key
                GROUP BY d.date_key
                HAVING COUNT(f.event_id) = ?
            )
        """, (0,)).fetchone()[0]
        print(
            "WARN serving.coverage "
            f"partial_edge_days={coverage.get('partial_edge', 0)}, "
            f"unknown_days={coverage.get('unknown', 0)}, "
            f"proven_complete_days={coverage.get('complete', 0)}, "
            f"zero_event_days={zero_event_days}; rows retained and flagged"
        )
    finally:
        con.close()
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description="Validate the M6 serving layer.")
    parser.add_argument("--only", choices=CHECK_ORDER, action="append", help="Run only the named STOP check")
    args = parser.parse_args()
    try:
        return run_validations(only=args.only)
    except Exception as exc:
        print(f"STOP serving.setup {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
