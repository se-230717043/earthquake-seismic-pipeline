import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from build_serving import build_serving
from clean import clean_data
from drill_serving_validation import mutate
from load import load_data
from measure import main as measure_main
from run_pipeline import pipeline_steps
from serving_queries import execute_equivalence
from validate_serving import CHECK_ORDER, run_validations


def write_fixture(raw_dir):
    (raw_dir / "earthquake").mkdir(parents=True)
    (raw_dir / "elevation").mkdir(parents=True)
    stamp = "20261115T161620Z"
    events = {
        "features": [
            {"id": "e1", "properties": {"mag": 3.0, "place": "Sea", "time": 1794650400000}, "geometry": {"coordinates": [10.0, 10.0, 5]}},
            {"id": "e2", "properties": {"mag": 4.0, "place": "Low", "time": 1794736800000}, "geometry": {"coordinates": [20.0, 20.0, 5]}},
            {"id": "e3", "properties": {"mag": 5.0, "place": "High", "time": 1794823200000}, "geometry": {"coordinates": [30.0, 30.0, 5]}},
            {"id": "e4", "properties": {"mag": 6.0, "place": "Sea 2", "time": 1794826800000}, "geometry": {"coordinates": [11.0, 11.0, 5]}},
        ]
    }
    elevations = {"locations": [
        {"latitude": 10.0, "longitude": 10.0, "elevation": 0.0},
        {"latitude": 20.0, "longitude": 20.0, "elevation": 250.0},
        {"latitude": 30.0, "longitude": 30.0, "elevation": 800.0},
        {"latitude": 11.0, "longitude": 11.0, "elevation": -5.0},
    ]}
    (raw_dir / "earthquake" / f"{stamp}.json").write_text(json.dumps(events), encoding="utf-8")
    (raw_dir / "elevation" / f"{stamp}.json").write_text(json.dumps(elevations), encoding="utf-8")


@pytest.fixture
def served_db(tmp_path):
    raw_dir = tmp_path / "raw"
    db_path = tmp_path / "earthquake.db"
    write_fixture(raw_dir)
    load_data(str(db_path), str(raw_dir), "2026-11-15T16:16:20Z")
    clean_data(str(db_path), "2026-11-15T16:16:20Z")
    build_serving(str(db_path), "2026-11-15T16:16:20Z")
    return db_path


def digest_serving(db_path):
    con = sqlite3.connect(db_path)
    digest = hashlib.sha256()
    for table, order in (("dim_date", "date_key"), ("dim_location", "location_key"), ("fact_earthquake_event", "event_id")):
        for row in con.execute(f'SELECT * FROM "{table}" ORDER BY "{order}"'):
            digest.update(repr(row).encode("utf-8"))
    con.close()
    return digest.hexdigest()


def test_serving_star_grains_additive_parts_and_coverage(served_db):
    con = sqlite3.connect(served_db)
    assert con.execute("SELECT COUNT(*) FROM fact_earthquake_event").fetchone()[0] == 4
    assert con.execute("SELECT COUNT(*) FROM dim_location").fetchone()[0] == 4
    assert con.execute("SELECT COUNT(*) FROM dim_date").fetchone()[0] == 3
    assert con.execute("SELECT SUM(event_count), SUM(magnitude_sum), SUM(magnitude_count) FROM fact_earthquake_event").fetchone() == (4, 18.0, 4)
    assert con.execute("SELECT coverage_status, COUNT(*) FROM dim_date GROUP BY coverage_status ORDER BY coverage_status").fetchall() == [("partial_edge", 2), ("unknown", 1)]
    assert con.execute("SELECT COUNT(*) FROM dim_date WHERE is_valid_day = 1").fetchone()[0] == 0
    assert all(result["equivalent"] for result in execute_equivalence(con).values())
    con.close()
    assert run_validations(str(served_db)) == 0


def test_rebuild_is_deterministic(served_db):
    before = digest_serving(served_db)
    build_serving(str(served_db), "2026-11-15T16:16:20Z")
    after = digest_serving(served_db)
    assert before == after


def test_failed_rebuild_rolls_back(served_db, monkeypatch):
    before = digest_serving(served_db)
    monkeypatch.setenv("SIMULATE_SERVING_BUILD_FAIL", "1")
    with pytest.raises(RuntimeError, match="before COMMIT"):
        build_serving(str(served_db), "2026-11-15T16:16:20Z")
    assert digest_serving(served_db) == before


@pytest.mark.parametrize("check", CHECK_ORDER)
def test_each_stop_check_detects_intentional_failure(served_db, tmp_path, check):
    copy_path = tmp_path / f"{check}.db"
    copy_path.write_bytes(served_db.read_bytes())
    mutate(copy_path, check)
    assert run_validations(str(copy_path), only=[check]) == 1


def test_measure_is_read_only(served_db, tmp_path, monkeypatch):
    log_path = tmp_path / "pipeline_log.db"
    con = sqlite3.connect(log_path)
    con.execute("""
        CREATE TABLE pipeline_run (
            run_id TEXT NOT NULL, run_time TEXT NOT NULL, step TEXT NOT NULL,
            started_at TEXT NOT NULL, finished_at TEXT NOT NULL,
            exit_code INTEGER NOT NULL, detail TEXT,
            PRIMARY KEY (run_id, step)
        ) STRICT
    """)
    con.execute(
        "INSERT INTO pipeline_run VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("test", "2026-11-15T16:16:20Z", "src/build_serving.py", "2026-11-15T16:16:20Z", "2026-11-15T16:16:21Z", 0, "test"),
    )
    con.commit()
    con.close()
    before = hashlib.sha256(served_db.read_bytes()).hexdigest()
    monkeypatch.setenv("PIPELINE_DB_PATH", str(served_db))
    monkeypatch.setenv("PIPELINE_LOG_DB_PATH", str(log_path))
    assert measure_main() == 0
    assert hashlib.sha256(served_db.read_bytes()).hexdigest() == before


def test_pipeline_orders_serving_between_clean_and_validation():
    names = [step for step, _ in pipeline_steps(skip_ingest=True, run_time_iso="2026-11-15T16:16:20Z")]
    assert names == [
        "src/load.py", "src/clean.py", "src/build_serving.py",
        "src/validate_serving.py", "src/validate.py",
    ]
