"""Run M6 STOP and rollback drills only against temporary database copies."""

import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from db import BASE_DIR, DB_PATH


def serving_digest(path):
    con = sqlite3.connect(path)
    digest = hashlib.sha256()
    try:
        for table, order_by in (
            ("dim_date", "date_key"),
            ("dim_location", "location_key"),
            ("fact_earthquake_event", "event_id"),
        ):
            for row in con.execute(f'SELECT * FROM "{table}" ORDER BY "{order_by}"'):
                digest.update(repr(row).encode("utf-8"))
    finally:
        con.close()
    return digest.hexdigest()


def run_validator(db_copy, check):
    env = os.environ.copy()
    env["PIPELINE_DB_PATH"] = str(db_copy)
    proc = subprocess.run(
        [sys.executable, str(Path(BASE_DIR) / "src" / "validate_serving.py"), "--only", check],
        cwd=BASE_DIR,
        env=env,
        text=True,
        capture_output=True,
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def mutate(copy_path, scenario):
    con = sqlite3.connect(copy_path)
    try:
        if scenario == "reconciliation":
            con.execute("DELETE FROM fact_earthquake_event WHERE event_id = (SELECT MIN(event_id) FROM fact_earthquake_event)")
        elif scenario == "exactly_once":
            con.execute("UPDATE fact_earthquake_event SET event_id = ? WHERE event_id = (SELECT MIN(event_id) FROM fact_earthquake_event)", ("m6_drill_extra_event",))
        elif scenario == "dimension_rows":
            con.execute("PRAGMA foreign_keys = OFF")
            con.execute("UPDATE fact_earthquake_event SET location_key = ? WHERE event_id = (SELECT MIN(event_id) FROM fact_earthquake_event)", (-1,))
        elif scenario == "additive_parts":
            con.execute("UPDATE fact_earthquake_event SET magnitude_sum = magnitude_sum + ? WHERE event_id = (SELECT MIN(event_id) FROM fact_earthquake_event)", (1.0,))
        else:
            raise ValueError(scenario)
        con.commit()
    finally:
        con.close()


def main():
    source = Path(os.environ.get("PIPELINE_DB_PATH", DB_PATH)).resolve()
    if not source.exists():
        print(f"Database not found: {source}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="m6-drills-") as tmp:
        tmp_dir = Path(tmp)
        failures = 0
        for check in ("reconciliation", "exactly_once", "dimension_rows", "additive_parts"):
            copy_path = tmp_dir / f"{check}.db"
            shutil.copy2(source, copy_path)
            mutate(copy_path, check)
            exit_code, output = run_validator(copy_path, check)
            print(f"=== DRILL {check} ===")
            print(output)
            print(f"runner_exit_code={exit_code}")
            if exit_code != 1 or "STOP " not in output:
                failures += 1

        rollback_copy = tmp_dir / "rollback.db"
        shutil.copy2(source, rollback_copy)
        before = serving_digest(rollback_copy)
        env = os.environ.copy()
        env["PIPELINE_DB_PATH"] = str(rollback_copy)
        env["SIMULATE_SERVING_BUILD_FAIL"] = "1"
        proc = subprocess.run(
            [sys.executable, str(Path(BASE_DIR) / "src" / "build_serving.py"), "--run-time", "2026-11-15T16:16:20Z"],
            cwd=BASE_DIR,
            env=env,
            text=True,
            capture_output=True,
        )
        after = serving_digest(rollback_copy)
        output = (proc.stdout + proc.stderr).strip()
        print("=== DRILL transaction_rollback ===")
        print(output)
        print(f"runner_exit_code={proc.returncode}")
        print(f"serving_digest_before={before}")
        print(f"serving_digest_after={after}")
        print(f"previous_serving_preserved={before == after}")
        if proc.returncode != 1 or before != after:
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
