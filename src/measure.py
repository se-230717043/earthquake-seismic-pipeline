"""Reproduce every M6 physical-design number without modifying the project database."""

from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import tempfile
import time
from urllib.parse import quote

from build_serving import build_serving
from db import DB_PATH

QUERIES = {
    "Q1 elevation-band summary": (
        """SELECT l.elevation_band,
                  SUM(f.event_count) AS events,
                  SUM(f.magnitude_sum) / SUM(f.magnitude_count) AS mean_magnitude
           FROM fact_earthquake_event AS f
           JOIN dim_location AS l ON l.location_key = f.location_key
           GROUP BY l.elevation_band
           ORDER BY l.elevation_band""",
        (),
    ),
    "Q2 complete-day counts": (
        """SELECT d.utc_date, SUM(f.event_count) AS events
           FROM fact_earthquake_event AS f
           JOIN dim_date AS d ON d.date_key = f.date_key
           WHERE d.coverage_status = ?
           GROUP BY d.date_key, d.utc_date
           ORDER BY d.utc_date""",
        ("complete",),
    ),
    "Q3 cell-weighted contrast": (
        """WITH cell_means AS (
               SELECT l.elevation_band, l.spatial_cell_10deg,
                      SUM(f.magnitude_sum) / SUM(f.magnitude_count) AS cell_mean
               FROM fact_earthquake_event AS f
               JOIN dim_location AS l ON l.location_key = f.location_key
               WHERE l.elevation_band IN (?, ?)
               GROUP BY l.elevation_band, l.spatial_cell_10deg
           )
           SELECT elevation_band, COUNT(*) AS cells, AVG(cell_mean) AS mean_of_cell_means
           FROM cell_means
           GROUP BY elevation_band
           ORDER BY elevation_band""",
        ("At/below sea level", "Highland (>500 m)"),
    ),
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


def main():
    db_path = Path(os.environ.get("PIPELINE_DB_PATH", DB_PATH)).resolve()
    if not db_path.exists():
        print(f"measure: {db_path} not found")
        return 1
    hash_before = sha256(db_path)
    con = connect_readonly(db_path)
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

    for name, (sql, params) in QUERIES.items():
        print(f"{name}\n  plan: {plan(con, sql, params)}\n  time: {timed(con, sql, params):.6f} ms (median of 5 after warm-up)")
    con.close()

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

    hash_after = sha256(db_path)
    print(f"database_sha256_before={hash_before}")
    print(f"database_sha256_after={hash_after}")
    print(f"database_unchanged={hash_before == hash_after}")
    return 0 if hash_before == hash_after else 1


if __name__ == "__main__":
    raise SystemExit(main())
