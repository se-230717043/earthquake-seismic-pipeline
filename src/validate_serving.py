"""Validate the M6 serving layer against the cleaned core."""

import argparse
import os
import sys

from db import DB_PATH, connect

CHECK_ORDER = (
    "reconciliation",
    "exactly_once",
    "dimension_rows",
    "additive_parts",
)


def _usable_core_predicate(alias="e"):
    return f"""{alias}.magnitude_flag IN ('ok', 'unusual_high')
        AND EXISTS (
            SELECT 1 FROM elevation_locations_clean AS l
            WHERE l.source_id = {alias}.location_source_id
              AND l.coordinate_flag = 'ok' AND l.elevation_flag = 'ok'
        )"""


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
                f"SELECT COUNT(*) FROM earthquake_events_clean AS e WHERE {_usable_core_predicate()}"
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
            """).fetchone()[0]
            duplicates = con.execute("""
                SELECT COUNT(*) FROM (
                    SELECT event_id FROM fact_earthquake_event
                    GROUP BY event_id HAVING COUNT(*) <> 1
                )
            """).fetchone()[0]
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
            """).fetchone()
            agrees = fact[0] == core[0] and abs(fact[1] - core[1]) < 1e-9 and fact[2] == core[2]
            if agrees:
                print(f"PASS serving.additive_parts count={fact[0]}, magnitude_sum={fact[1]:.6f}")
            else:
                print(f"STOP serving.additive_parts fact={fact}, core={core}")
                failures += 1

        partial_days = con.execute(
            "SELECT COUNT(*) FROM dim_date WHERE coverage_status = ?", ("partial_edge",)
        ).fetchone()[0]
        empty_complete_days = con.execute("""
            SELECT COUNT(*) FROM dim_date AS d
            LEFT JOIN fact_earthquake_event AS f ON f.date_key = d.date_key
            WHERE d.coverage_status = ?
            GROUP BY d.date_key
            HAVING COUNT(f.event_id) = 0
        """, ("complete",)).fetchall()
        print(
            "WARN serving.coverage "
            f"partial_edge_days={partial_days}, empty_complete_days={len(empty_complete_days)}; rows retained and flagged"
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
