"""Reproduce every numeric M6 design claim without modifying the project database."""

from contextlib import redirect_stdout
from datetime import datetime, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from urllib.parse import quote

from build_serving import build_serving
from db import BASE_DIR, DB_PATH, LOG_DB_PATH
from drill_serving_validation import run_drills, serving_digest
from serving_queries import QUERY_SPECS, execute_equivalence

QUERIES = {
    name: (spec.serving_sql, spec.serving_params)
    for name, spec in QUERY_SPECS.items()
}

CANDIDATE_INDEXES = (
    "CREATE INDEX idx_candidate_fact_location ON fact_earthquake_event(location_key)",
    "CREATE INDEX idx_candidate_fact_date ON fact_earthquake_event(date_key)",
    "CREATE INDEX idx_candidate_location_band_cell ON dim_location(elevation_band, spatial_cell_10deg, location_key)",
)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def connect_readonly(path):
    encoded = quote(Path(path).resolve().as_posix(), safe="/:")
    return sqlite3.connect(f"file:{encoded}?mode=ro", uri=True)


def timed(con, sql, params=(), runs=5):
    con.execute(sql, params).fetchall()
    samples = []
    for _ in range(runs):
        started = time.perf_counter()
        con.execute(sql, params).fetchall()
        samples.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(samples)


def plan(con, sql, params=()):
    return " | ".join(row[3] for row in con.execute("EXPLAIN QUERY PLAN " + sql, params))


def quote_identifier(name):
    return '"' + name.replace('"', '""') + '"'


def rows_digest(rows):
    return hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()


def display_path(path):
    try:
        return path.relative_to(Path(BASE_DIR))
    except ValueError:
        return path


def create_candidates(con):
    started = time.perf_counter()
    for statement in CANDIDATE_INDEXES:
        con.execute(statement)
    con.commit()
    return (time.perf_counter() - started) * 1000.0


def benchmark_copy(source, factor):
    tmp = tempfile.TemporaryDirectory(prefix=f"m6-bench-{factor}x-")
    path = Path(tmp.name) / "benchmark.db"
    shutil.copy2(source, path)
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    if factor > 1:
        base_rows = con.execute("SELECT * FROM fact_earthquake_event ORDER BY event_id").fetchall()
        insert_sql = """INSERT INTO fact_earthquake_event (
            event_id, date_key, location_key, event_time_utc, magnitude_flag,
            event_count, magnitude_sum, magnitude_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"""
        for replica in range(1, factor):
            rows = [
                (f"{row[0]}#synthetic{replica:03d}", *row[1:])
                for row in base_rows
            ]
            con.executemany(insert_sql, rows)
        con.commit()
    return tmp, path, con


def print_submission_evidence(db_path, log_path):
    evidence = {
        "database_available": db_path.exists(),
        "pipeline_log_available": log_path.exists(),
        "database_quick_check": None,
        "pipeline_log_quick_check": None,
        "pipeline_log_rows": 0,
        "pipeline_runs": 0,
        "m5_only_successful_runs": 0,
        "m6_successful_runs": 0,
        "successful_build_steps": 0,
    }
    print("=== SUBMISSION EVIDENCE ===")
    print(f"database_available={db_path.exists()} path={display_path(db_path)} bytes={db_path.stat().st_size if db_path.exists() else 0}")
    print(f"pipeline_log_available={log_path.exists()} path={display_path(log_path)} bytes={log_path.stat().st_size if log_path.exists() else 0}")
    if db_path.exists():
        con = connect_readonly(db_path)
        evidence["database_quick_check"] = con.execute("PRAGMA quick_check").fetchone()[0]
        con.close()
    if log_path.exists():
        con = connect_readonly(log_path)
        evidence["pipeline_log_quick_check"] = con.execute("PRAGMA quick_check").fetchone()[0]
        evidence["pipeline_log_rows"] = con.execute("SELECT COUNT(*) FROM pipeline_run").fetchone()[0]
        evidence["pipeline_runs"] = con.execute("SELECT COUNT(DISTINCT run_id) FROM pipeline_run").fetchone()[0]
        evidence["successful_build_steps"] = con.execute(
            "SELECT COUNT(*) FROM pipeline_run WHERE step = ? AND exit_code = ?",
            ("src/build_serving.py", 0),
        ).fetchone()[0]
        evidence["m5_only_successful_runs"] = con.execute("""
            SELECT COUNT(*) FROM (
                SELECT run_id
                FROM pipeline_run
                GROUP BY run_id
                HAVING SUM(CASE WHEN step = ? THEN 1 ELSE 0 END) = 0
                   AND SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
                   AND SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
                   AND SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
            )
        """, ("src/build_serving.py", "src/load.py", 0, "src/clean.py", 0, "src/validate.py", 0)).fetchone()[0]
        evidence["m6_successful_runs"] = con.execute("""
            SELECT COUNT(*) FROM (
                SELECT run_id
                FROM pipeline_run
                GROUP BY run_id
                HAVING SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
                   AND SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
                   AND SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
                   AND SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
                   AND SUM(CASE WHEN step = ? AND exit_code = ? THEN 1 ELSE 0 END) = 1
            )
        """, (
            "src/load.py", 0,
            "src/clean.py", 0,
            "src/build_serving.py", 0,
            "src/validate_serving.py", 0,
            "src/validate.py", 0,
        )).fetchone()[0]
        con.close()
    for key in (
        "database_quick_check", "pipeline_log_quick_check", "pipeline_log_rows",
        "pipeline_runs", "m5_only_successful_runs", "m6_successful_runs",
        "successful_build_steps",
    ):
        print(f"{key}={evidence[key]}")
    return evidence


def print_raw_history_evidence():
    earthquake_files = sorted((Path(BASE_DIR) / "data" / "raw" / "earthquake").glob("*.json"))
    elevation_files = sorted((Path(BASE_DIR) / "data" / "raw" / "elevation").glob("*.json"))
    snapshots = [json.loads(path.read_text(encoding="utf-8")) for path in earthquake_files]
    total_pairs = 0
    total_shared = 0
    magnitude_changes = 0
    place_changes = 0
    coordinate_changes = 0
    for before, after in zip(snapshots, snapshots[1:]):
        total_pairs += 1
        old = {feature.get("id"): feature for feature in before.get("features", [])}
        for feature in after.get("features", []):
            event_id = feature.get("id")
            if event_id not in old:
                continue
            total_shared += 1
            previous = old[event_id]
            if previous.get("properties", {}).get("mag") != feature.get("properties", {}).get("mag"):
                magnitude_changes += 1
            if previous.get("properties", {}).get("place") != feature.get("properties", {}).get("place"):
                place_changes += 1
            if previous.get("geometry", {}).get("coordinates", [])[:2] != feature.get("geometry", {}).get("coordinates", [])[:2]:
                coordinate_changes += 1
    print("=== RAW HISTORY EVIDENCE ===")
    print(
        f"earthquake_snapshots={len(earthquake_files)} elevation_snapshots={len(elevation_files)} "
        f"comparable_snapshot_pairs={total_pairs} shared_event_comparisons={total_shared}"
    )
    print(
        f"magnitude_changes={magnitude_changes} place_changes={place_changes} "
        f"coordinate_changes={coordinate_changes}"
    )
    if snapshots:
        features = snapshots[-1].get("features", [])
        ids = [feature.get("id") for feature in features]
        places = [feature.get("properties", {}).get("place") for feature in features]
        non_null_places = [value for value in places if value is not None]
        magnitudes = [feature.get("properties", {}).get("mag") for feature in features]
        numeric_magnitudes = [value for value in magnitudes if isinstance(value, (int, float))]
        print(
            f"latest_earthquake_records={len(features)} distinct_event_ids={len(set(ids))} "
            f"distinct_non_null_places={len(set(non_null_places))} place_nulls={len(places) - len(non_null_places)} "
            f"magnitude_min={min(numeric_magnitudes)} "
            f"magnitude_max={max(numeric_magnitudes)}"
        )


def print_determinism(db_path):
    with tempfile.TemporaryDirectory(prefix="m6-determinism-") as tmp_name:
        copy_path = Path(tmp_name) / "determinism.db"
        shutil.copy2(db_path, copy_path)
        before = serving_digest(copy_path)
        timings = []
        digests = []
        sink = io.StringIO()
        for _ in range(2):
            started = time.perf_counter()
            with redirect_stdout(sink):
                build_serving(str(copy_path), "2026-11-15T16:16:20Z")
            timings.append((time.perf_counter() - started) * 1000.0)
            digests.append(serving_digest(copy_path))
        print("=== DETERMINISTIC REBUILDS ===")
        print(f"digest_before={before}")
        print(f"digest_after_run_1={digests[0]}")
        print(f"digest_after_run_2={digests[1]}")
        print(f"deterministic={before == digests[0] == digests[1]}")
        print(f"rebuild_time_1_ms={timings[0]:.6f} rebuild_time_2_ms={timings[1]:.6f}")
        return before == digests[0] == digests[1]


def main():
    db_path = Path(os.environ.get("PIPELINE_DB_PATH", DB_PATH)).resolve()
    log_path = Path(os.environ.get("PIPELINE_LOG_DB_PATH", LOG_DB_PATH)).resolve()
    evidence = print_submission_evidence(db_path, log_path)
    if not db_path.exists():
        print(f"measure: {db_path} not found")
        return 1
    print_raw_history_evidence()
    hash_before = sha256(db_path)
    con = connect_readonly(db_path)
    print("=== DATABASE SIZE AND ROWS ===")
    print("measurement_config: timing_runs=5 synthetic_factor=100 elevation_band_breaks_m=0,500 spatial_cell_degrees=10 equivalence_tolerance=1e-9")
    print(f"SQLite {sqlite3.sqlite_version} | DB {db_path.stat().st_size / 1e6:.6f} MB")

    tables = [row[0] for row in con.execute(
        "SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE ? ORDER BY name",
        ("table", "sqlite_%"),
    )]
    counts = {}
    for table in tables:
        count = con.execute(f"SELECT COUNT(*) FROM {quote_identifier(table)}").fetchone()[0]
        counts[table] = count
        print(f"table {table}: {count} rows")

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
        "coverage: "
        f"partial_edge_days={coverage.get('partial_edge', 0)} "
        f"unknown_days={coverage.get('unknown', 0)} "
        f"proven_complete_days={coverage.get('complete', 0)} "
        f"zero_event_days={zero_event_days}"
    )

    row = con.execute("SELECT MIN(event_time_utc), MAX(event_time_utc), COUNT(*) FROM fact_earthquake_event").fetchone()
    first = datetime.fromisoformat(row[0].replace("Z", "+00:00"))
    last = datetime.fromisoformat(row[1].replace("Z", "+00:00"))
    span_days = (last - first).total_seconds() / 86400.0
    growth = row[2] / span_days if span_days > 0 else 0.0
    largest_name, largest_rows = max(counts.items(), key=lambda item: item[1])
    days_to_100x = (99 * largest_rows / growth) if growth > 0 else None
    date_100x = last + timedelta(days=days_to_100x) if days_to_100x is not None else None
    print(f"growth proxy: {growth:.6f} served event rows/day over {span_days:.6f} event-span days")
    print(f"100x: largest={largest_name} current_rows={largest_rows} days={days_to_100x:.3f} date={date_100x.date().isoformat()}")

    print("=== QUESTION RESULTS, EQUIVALENCE, PLANS, AND TIMES ===")
    equivalence = execute_equivalence(con)
    for name, (sql, params) in QUERIES.items():
        result = equivalence[name]
        print(f"{name}")
        print(f"  core_row_count={len(result['core_rows'])} serving_row_count={len(result['serving_rows'])}")
        print(f"  core_result_sha256={rows_digest(result['core_rows'])}")
        print(f"  serving_result_sha256={rows_digest(result['serving_rows'])}")
        print(f"  equivalent={result['equivalent']}")
        if name.startswith("Q2"):
            rows = result["serving_rows"]
            peak = max(rows, key=lambda item: item[2])
            print(
                f"  result_summary=first={rows[0]} last={rows[-1]} peak={peak} "
                f"total_events={sum(item[2] for item in rows)}"
            )
        else:
            print(f"  result_rows={result['serving_rows']}")
            if name.startswith("Q3"):
                by_band = {row[0]: row[2] for row in result["serving_rows"]}
                print(
                    "  highland_minus_sea="
                    f"{by_band['Highland (>500 m)'] - by_band['At/below sea level']}"
                )
        print(f"  plan: {plan(con, sql, params)}")
        print(f"  time: {timed(con, sql, params):.6f} ms (median of 5 after warm-up)")
    con.close()

    deterministic = print_determinism(db_path)

    with tempfile.TemporaryDirectory(prefix="m6-build-cost-") as tmp_name:
        no_index_path = Path(tmp_name) / "no-index.db"
        with_index_path = Path(tmp_name) / "with-index.db"
        shutil.copy2(db_path, no_index_path)
        shutil.copy2(db_path, with_index_path)
        sink = io.StringIO()
        started = time.perf_counter()
        with redirect_stdout(sink):
            build_serving(str(no_index_path), "2026-11-15T16:16:20Z")
        no_index_ms = (time.perf_counter() - started) * 1000.0
        started = time.perf_counter()
        with redirect_stdout(sink):
            build_serving(str(with_index_path), "2026-11-15T16:16:20Z")
        idx_con = sqlite3.connect(with_index_path)
        index_create_ms = create_candidates(idx_con)
        idx_con.close()
        with_index_ms = (time.perf_counter() - started) * 1000.0
        print(
            "candidate index build cost: "
            f"without={no_index_ms:.6f} ms/{no_index_path.stat().st_size} bytes; "
            f"with={with_index_ms:.6f} ms/{with_index_path.stat().st_size} bytes; "
            f"index_create={index_create_ms:.6f} ms"
        )

    bench_tmp, bench_path, bench_con = benchmark_copy(db_path, 100)
    try:
        print(f"synthetic 100x: fact_rows={bench_con.execute('SELECT COUNT(*) FROM fact_earthquake_event').fetchone()[0]} size_before_indexes={bench_path.stat().st_size} bytes")
        before = {}
        for name, (sql, params) in QUERIES.items():
            before[name] = (plan(bench_con, sql, params), timed(bench_con, sql, params))
        index_ms = create_candidates(bench_con)
        print(f"synthetic 100x candidate indexes: create={index_ms:.6f} ms size_after_indexes={bench_path.stat().st_size} bytes")
        for name, (sql, params) in QUERIES.items():
            after_plan = plan(bench_con, sql, params)
            after_time = timed(bench_con, sql, params)
            print(
                f"synthetic {name}\n"
                f"  before plan: {before[name][0]}\n  before time: {before[name][1]:.6f} ms\n"
                f"  after plan: {after_plan}\n  after time: {after_time:.6f} ms"
            )
    finally:
        bench_con.close()
        bench_tmp.cleanup()

    print("=== FAILURE DRILLS ===")
    drills_exit, _ = run_drills(db_path, stream=sys.stdout)

    hash_after = sha256(db_path)
    print("=== READ-ONLY PROOF ===")
    print(f"database_sha256_before={hash_before}")
    print(f"database_sha256_after={hash_after}")
    print(f"database_unchanged={hash_before == hash_after}")
    required_ok = (
        evidence["database_available"]
        and evidence["pipeline_log_available"]
        and evidence["database_quick_check"] == "ok"
        and evidence["pipeline_log_quick_check"] == "ok"
        and evidence["successful_build_steps"] > 0
    )
    equivalence_ok = all(result["equivalent"] for result in equivalence.values())
    return 0 if hash_before == hash_after and required_ok and equivalence_ok and deterministic and drills_exit == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
