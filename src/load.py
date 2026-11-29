"""Idempotently load raw API snapshots into the M2 SQLite schema with guarded upserts."""

import argparse
import glob
import json
import os
from datetime import datetime, timezone

from db import BASE_DIR, DB_PATH, connect, parse_run_time
from locations import source_id_for_coordinates

RAW_DIR = os.path.join(BASE_DIR, "data", "raw")
SCHEMA_PATH = os.path.join(BASE_DIR, "sql", "schema.sql")


def init_db(con):
    with open(SCHEMA_PATH, "r", encoding="utf-8") as handle:
        con.executescript(handle.read())


def _upsert_location(con, latitude, longitude, elevation, retrieved_at):
    source_id = source_id_for_coordinates(latitude, longitude)
    con.execute("""
        INSERT INTO elevation_locations (source_id, latitude, longitude, elevation, retrieved_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(source_id) DO UPDATE SET
            latitude = excluded.latitude,
            longitude = excluded.longitude,
            elevation = CASE
                WHEN excluded.retrieved_at > elevation_locations.retrieved_at
                     AND excluded.elevation IS NOT NULL THEN excluded.elevation
                WHEN elevation_locations.elevation IS NULL THEN excluded.elevation
                ELSE elevation_locations.elevation
            END,
            retrieved_at = CASE
                WHEN excluded.retrieved_at > elevation_locations.retrieved_at THEN excluded.retrieved_at
                ELSE elevation_locations.retrieved_at
            END
        WHERE excluded.retrieved_at > elevation_locations.retrieved_at
           OR (elevation_locations.elevation IS NULL AND excluded.elevation IS NOT NULL)
    """, (source_id, float(latitude), float(longitude), elevation, retrieved_at))
    return source_id


def load_data(db_path=None, raw_dir=RAW_DIR, run_time_str=None):
    if os.environ.get("SIMULATE_LOAD_FAIL") == "1":
        raise RuntimeError("Simulated load failure triggered via SIMULATE_LOAD_FAIL=1")

    _ = parse_run_time(run_time_str)
    target_db = db_path or os.environ.get("PIPELINE_DB_PATH") or DB_PATH
    con = connect(target_db, must_exist=False)
    init_db(con)
    files_read_count = locations_count = events_count = quarantined_count = 0

    for filepath in sorted(glob.glob(os.path.join(raw_dir, "elevation", "*.json"))):
        files_read_count += 1
        retrieved_at = os.path.basename(filepath).replace(".json", "")
        with open(filepath, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        with con:
            if isinstance(data.get("locations"), list):
                for location in data["locations"]:
                    _upsert_location(
                        con,
                        location["latitude"],
                        location["longitude"],
                        location.get("elevation"),
                        retrieved_at,
                    )
                    locations_count += 1
            else:
                latitudes = data.get("latitude", [38.42])
                longitudes = data.get("longitude", [27.14])
                elevations = data.get("elevation", [None])
                if not isinstance(latitudes, list):
                    latitudes = [latitudes]
                if not isinstance(longitudes, list):
                    longitudes = [longitudes]
                if not isinstance(elevations, list):
                    elevations = [elevations]
                for latitude, longitude, elevation in zip(latitudes, longitudes, elevations):
                    _upsert_location(con, latitude, longitude, elevation, retrieved_at)
                    locations_count += 1

    for filepath in sorted(glob.glob(os.path.join(raw_dir, "earthquake", "*.json"))):
        files_read_count += 1
        retrieved_at = os.path.basename(filepath).replace(".json", "")
        with open(filepath, "r", encoding="utf-8") as handle:
            features = json.load(handle).get("features", [])
        for feature in features:
            props = feature.get("properties", {})
            event_id, magnitude, place = feature.get("id"), props.get("mag"), props.get("place")
            time_ms = props.get("time")
            coordinates = (feature.get("geometry") or {}).get("coordinates") or []
            longitude = coordinates[0] if len(coordinates) >= 2 else None
            latitude = coordinates[1] if len(coordinates) >= 2 else None
            event_time = (
                datetime.fromtimestamp(time_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if time_ms is not None else None
            )
            coordinate_valid = (
                latitude is not None and longitude is not None
                and -90 <= latitude <= 90 and -180 <= longitude <= 180
            )
            if not event_id or magnitude is None or not event_time or not coordinate_valid:
                with con:
                    con.execute("""
                        INSERT INTO quarantine (source_name, raw_record, reason, quarantined_at)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(source_name, raw_record, reason, quarantined_at) DO NOTHING
                    """, (
                        "USGS",
                        json.dumps(feature, sort_keys=True),
                        "Missing/invalid critical fields",
                        retrieved_at,
                    ))
                quarantined_count += 1
                continue
            with con:
                location_source_id = _upsert_location(con, latitude, longitude, None, retrieved_at)
                con.execute("""
                    INSERT INTO earthquake_events
                        (event_id, location_source_id, magnitude, place, event_time, retrieved_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(event_id, retrieved_at) DO UPDATE SET
                        location_source_id = excluded.location_source_id,
                        magnitude = excluded.magnitude,
                        place = excluded.place,
                        event_time = excluded.event_time
                    WHERE excluded.retrieved_at >= earthquake_events.retrieved_at
                """, (event_id, location_source_id, float(magnitude), place, event_time, retrieved_at))
            events_count += 1

    fk_check = con.execute("PRAGMA foreign_key_check").fetchall()
    print("================ Run Summary ================")
    print(f"files read: {files_read_count}")
    print(f"locations processed: {locations_count}")
    print(f"events processed: {events_count}")
    print(f"quarantined: {quarantined_count}")
    print(f"foreign_key_check: {'OK' if not fk_check else f'FAIL ({len(fk_check)} errors)'}")
    print("STATUS: COMPLETE")
    print("=============================================")
    con.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-time", help="Pipeline clock in ISO-8601 UTC")
    args = parser.parse_args()
    load_data(run_time_str=args.run_time)