"""Automated pipeline runner executing ingest through the M6 serving validations."""

import argparse
from datetime import datetime, timezone
import os
import sqlite3
import subprocess
import sys
import uuid

from db import BASE_DIR, LOG_DB_PATH, format_utc, parse_run_time

LOCK_PATH = os.path.join(BASE_DIR, "data", "pipeline.lock")

STEP_TIMEOUTS = {
    "src/ingest.py": 300,
    "src/load.py": 120,
    "src/clean.py": 120,
    "src/build_serving.py": 120,
    "src/validate_serving.py": 60,
    "src/validate.py": 60,
    "src/validate_training.py": 60,
    "src/train_model.py": 120,
    "src/validate.py": 60,
}

def init_log_db(log_db_path=LOG_DB_PATH):
    os.makedirs(os.path.dirname(os.path.abspath(log_db_path)), exist_ok=True)
    con = sqlite3.connect(log_db_path)
    con.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_run (
            run_id TEXT NOT NULL,
            run_time TEXT NOT NULL,
            step TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL,
            exit_code INTEGER NOT NULL,
            detail TEXT,
            PRIMARY KEY (run_id, step)
        ) STRICT;
    """)
    con.commit()
    return con


def acquire_lock(lock_path=LOCK_PATH):
    os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
        os.close(fd)
        return True
    except FileExistsError:
        return False


def release_lock(lock_path=LOCK_PATH):
    try:
        if os.path.exists(lock_path):
            os.remove(lock_path)
    except OSError:
        pass


def extract_detail(step, output):
    """Extract compact step metrics from stdout/stderr for the run log."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if step == "src/ingest.py":
        for line in lines:
            if line.startswith("- USGS:"):
                return line[2:]
    elif step == "src/load.py":
        events = next((l for l in lines if l.startswith("events processed:")), "")
        quar = next((l for l in lines if l.startswith("quarantined:")), "")
        if events:
            return f"{events}; {quar}".strip("; ")
    elif step == "src/clean.py":
        clean_eq = next((l for l in lines if l.startswith("earthquake_events_clean:")), "")
        if clean_eq:
            return clean_eq
    elif step == "src/build_serving.py":
        rows = next((l for l in lines if l.startswith("serving rows:")), "")
        return rows or (lines[-1][:240] if lines else "No output")
    elif step == "src/validate_serving.py":
        stops = [l for l in lines if l.startswith("STOP ")]
        warns = [l for l in lines if l.startswith("WARN ")]
        if stops:
            return "; ".join(stops)
        return "; ".join(warns) if warns else "All serving checks passed"
    elif step == "src/validate.py":
        stops = [l for l in lines if l.startswith("STOP ")]
        warns = [l for l in lines if l.startswith("WARN ")]
        if stops:
            return "; ".join(stops)
        if warns:
            return "; ".join(warns)
        return "All validation checks passed"
    return lines[-1][:240] if lines else "No output"


def record_step(log_con, run_id, run_time_iso, step, started_at, finished_at, exit_code, detail):
    with log_con:
        log_con.execute("""
            INSERT INTO pipeline_run (
                run_id, run_time, step, started_at, finished_at, exit_code, detail
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (run_id, run_time_iso, step, started_at, finished_at, exit_code, detail))


def pipeline_steps(skip_ingest=False, run_time_iso=None, run_id=None):
    """Return the ordered subprocess graph; exposed for regression tests."""
    clock_args = ["--run-time", run_time_iso] if run_time_iso else []
    run_id_args = ["--run-id", run_id] if run_id else []
    steps = []
    if not skip_ingest:
        steps.append(("src/ingest.py", clock_args))
    steps.extend([
        ("src/load.py", clock_args),
        ("src/clean.py", clock_args),
        ("src/build_serving.py", clock_args),
        ("src/validate_serving.py", []),
        ("src/build_training.py", [*clock_args, *run_id_args]),
        ("src/validate_training.py", []),
        ("src/train_model.py", run_id_args),
        ("src/validate.py", clock_args),
    ])
    return steps


def run_pipeline(run_time_str=None, skip_ingest=False, db_path=None, log_db_path=LOG_DB_PATH):
    if not acquire_lock():
        print("Pipeline is already running (lock exists at data/pipeline.lock). Exiting with code 75.")
        return 75

    try:
        run_dt = parse_run_time(run_time_str)
        run_time_iso = format_utc(run_dt)
        run_id = uuid.uuid4().hex[:8]
        log_con = init_log_db(log_db_path)

        steps = pipeline_steps(skip_ingest=skip_ingest, run_time_iso=run_time_iso, run_id=run_id)

        env = os.environ.copy()
        if db_path:
            env["PIPELINE_DB_PATH"] = os.path.abspath(db_path)
        env["PIPELINE_LOG_DB_PATH"] = os.path.abspath(log_db_path)

        try:
            for step, extra_args in steps:
                timeout_sec = STEP_TIMEOUTS.get(step, 120)
                started_at = format_utc(datetime.now(timezone.utc))
                cmd = [sys.executable, os.path.join(BASE_DIR, step), *extra_args]
                try:
                    proc = subprocess.run(
                        cmd,
                        cwd=BASE_DIR,
                        capture_output=True,
                        text=True,
                        timeout=timeout_sec,
                        env=env,
                    )
                    exit_code = proc.returncode
                    combined_output = "\n".join(
                        part for part in (proc.stdout, proc.stderr) if part
                    )
                    if combined_output:
                        print(combined_output.rstrip())
                except subprocess.TimeoutExpired as exc:
                    exit_code = 124
                    out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                    err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
                    combined_output = f"{out}\n{err}\n[ERROR] Step timed out after {timeout_sec}s".strip()
                    print(combined_output)

                finished_at = format_utc(datetime.now(timezone.utc))
                detail = extract_detail(step, combined_output)
                record_step(log_con, run_id, run_time_iso, step, started_at, finished_at, exit_code, detail)

                if exit_code != 0:
                    print(f"PIPELINE FAILED at {step} (run_id={run_id}, exit_code={exit_code})")
                    return exit_code

            print(f"PIPELINE SUCCEEDED (run_id={run_id}, run_time={run_time_iso})")
            return 0
        finally:
            log_con.close()
    finally:
        release_lock()


def main():
    parser = argparse.ArgumentParser(description="Run the earthquake seismic data pipeline.")
    parser.add_argument("--run-time", help="Pipeline clock in ISO-8601 UTC (e.g. 2026-11-29T18:00Z)")
    parser.add_argument("--skip-ingest", action="store_true", help="Skip network ingestion and rebuild from raw files")
    parser.add_argument("--db-path", help="Optional override path for target SQLite database")
    args = parser.parse_args()
    sys.exit(run_pipeline(run_time_str=args.run_time, skip_ingest=args.skip_ingest, db_path=args.db_path))


if __name__ == "__main__":
    main()
