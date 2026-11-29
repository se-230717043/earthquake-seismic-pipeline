"""Fetch self-healing incremental USGS snapshots and coordinate-matched elevations."""

import argparse
from datetime import datetime, timedelta, timezone
import glob
import json
import os
import sqlite3
import sys
import time

import requests
from dotenv import load_dotenv

from db import BASE_DIR, LOG_DB_PATH, format_utc, parse_run_time

load_dotenv()

RAW_DATA_DIR = os.path.join(BASE_DIR, "data", "raw")

USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/elevation"
ELEVATION_BATCH_SIZE = 100
ELEVATION_BATCH_PAUSE_SECONDS = 2.0

OVERLAP_HOURS = 2
MAX_CATCHUP_HOURS = 168
DEFAULT_INITIAL_LOOKBACK_HOURS = 24


def make_request_with_retry(url, params=None, max_retries=5, timeout=30):
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(url, params=params, timeout=timeout)
            if response.status_code in (401, 403):
                print(f"[ERROR] Auth failure ({response.status_code}) for {url}. Stopping.")
                sys.exit(1)
            if response.status_code in (429, 500, 502, 503, 504):
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else min(30, 3 * (2 ** (attempt - 1)))
                print(f"[WARN] Status {response.status_code}. Retrying in {delay:.0f}s ({attempt}/{max_retries})...")
                time.sleep(delay)
                continue
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as exc:
            print(f"[WARN] Network error on attempt {attempt}: {exc}")
            if attempt < max_retries:
                time.sleep(2 ** attempt)
    print(f"[ERROR] Failed to fetch {url} after {max_retries} attempts.")
    return None


def find_last_successful_run_time(log_db_path):
    """Return latest successful ingest run_time from pipeline_log.db, or latest raw file timestamp."""
    if os.path.exists(log_db_path):
        try:
            con = sqlite3.connect(log_db_path)
            row = con.execute("""
                SELECT MAX(run_time)
                FROM pipeline_run
                WHERE step = 'src/ingest.py' AND exit_code = 0
            """).fetchone()
            con.close()
            if row and row[0]:
                return parse_run_time(row[0])
        except sqlite3.Error:
            pass

    raw_files = sorted(glob.glob(os.path.join(RAW_DATA_DIR, "earthquake", "*.json")))
    if raw_files:
        stem = os.path.basename(raw_files[-1]).replace(".json", "")
        try:
            return datetime.strptime(stem, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def save_raw_response(source_name, data, file_stamp):
    target_dir = os.path.join(RAW_DATA_DIR, source_name)
    os.makedirs(target_dir, exist_ok=True)
    filepath = os.path.join(target_dir, f"{file_stamp}.json")
    with open(filepath, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    return filepath


def event_coordinates(usgs_data):
    """Extract valid unique (latitude, longitude) pairs in event order."""
    coordinates = []
    seen = set()
    for feature in usgs_data.get("features", []):
        values = (feature.get("geometry") or {}).get("coordinates") or []
        if len(values) < 2:
            continue
        longitude, latitude = values[:2]
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            continue
        key = (round(float(latitude), 5), round(float(longitude), 5))
        if key not in seen:
            seen.add(key)
            coordinates.append(key)
    return coordinates


def fetch_elevations(coordinates):
    """Fetch Open-Meteo elevation for each event coordinate in bounded batches."""
    locations = []
    raw_responses = []
    request_batches = []
    for start in range(0, len(coordinates), ELEVATION_BATCH_SIZE):
        batch = coordinates[start:start + ELEVATION_BATCH_SIZE]
        params = {
            "latitude": ",".join(str(lat) for lat, _ in batch),
            "longitude": ",".join(str(lon) for _, lon in batch),
        }
        response = make_request_with_retry(OPEN_METEO_URL, params=params)
        if response is None:
            raise RuntimeError(f"Open-Meteo failed for coordinate batch beginning at {start}")
        elevations = response.get("elevation")
        if not isinstance(elevations, list) or len(elevations) != len(batch):
            raise ValueError("Open-Meteo elevation response did not match requested coordinates")
        request_batches.append(params)
        raw_responses.append(response)
        locations.extend(
            {"latitude": lat, "longitude": lon, "elevation": elevation}
            for (lat, lon), elevation in zip(batch, elevations)
        )
        if start + ELEVATION_BATCH_SIZE < len(coordinates):
            time.sleep(ELEVATION_BATCH_PAUSE_SECONDS)
    return {
        "source": "Open-Meteo Elevation API",
        "endpoint": OPEN_METEO_URL,
        "request_batches": request_batches,
        "locations": locations,
        "raw_responses": raw_responses,
    }


def main(run_time_str=None, usgs_path=None):
    if os.environ.get("SIMULATE_INGEST_FAIL") == "1":
        print("[ERROR] Simulated ingestion credential/API failure.")
        sys.exit(1)

    run_dt = parse_run_time(run_time_str)
    file_stamp = run_dt.strftime("%Y%m%dT%H%M%SZ")
    log_db_path = os.environ.get("PIPELINE_LOG_DB_PATH", LOG_DB_PATH)
    summary = []

    print("=== Starting data ingestion pipeline ===")

    if usgs_path:
        usgs_path = os.path.abspath(usgs_path)
        print(f"Reusing preserved USGS raw payload: {usgs_path}")
        with open(usgs_path, "r", encoding="utf-8") as handle:
            usgs_data = json.load(handle)
        file_stamp = os.path.basename(usgs_path).replace(".json", "")
        query_params = {"reused_file": usgs_path}
    else:
        last_success = find_last_successful_run_time(log_db_path)
        if last_success and last_success < run_dt:
            gap_hours = (run_dt - last_success).total_seconds() / 3600.0
            if gap_hours > MAX_CATCHUP_HOURS:
                print(
                    f"[WARN] Outage gap of {gap_hours:.1f}h exceeds max catch-up window "
                    f"({MAX_CATCHUP_HOURS}h). Clamping window."
                )
                start_dt = run_dt - timedelta(hours=MAX_CATCHUP_HOURS)
            else:
                start_dt = last_success - timedelta(hours=OVERLAP_HOURS)
        else:
            start_dt = run_dt - timedelta(hours=DEFAULT_INITIAL_LOOKBACK_HOURS)

        query_params = {
            "format": "geojson",
            "minmagnitude": 2.5,
            "starttime": format_utc(start_dt),
            "endtime": format_utc(run_dt),
            "orderby": "time",
            "limit": 20000,
        }
        print(f"Fetching USGS earthquake data from {query_params['starttime']} to {query_params['endtime']}...")
        usgs_data = make_request_with_retry(USGS_URL, params=query_params)

    if not usgs_data or not isinstance(usgs_data.get("features"), list):
        print("[ERROR] USGS ingestion failed or returned malformed payload.")
        sys.exit(1)

    features = usgs_data["features"]
    if len(features) == 0:
        print("[ERROR] USGS returned 0 events for requested window; failing loudly.")
        sys.exit(1)

    if usgs_path:
        summary.append(f"USGS: reused {len(features)} preserved records -> {usgs_path}")
    else:
        usgs_data["pipeline_metadata"] = {
            "endpoint": USGS_URL,
            "parameters": query_params,
            "retrieved_at_utc": file_stamp,
            "run_time_utc": format_utc(run_dt),
        }
        filepath = save_raw_response("earthquake", usgs_data, file_stamp)
        summary.append(f"USGS: {len(features)} records -> {filepath}")

    print("Fetching Open-Meteo elevation data for event coordinates...")
    coordinates = event_coordinates(usgs_data)
    meteo_data = fetch_elevations(coordinates)
    meteo_data["retrieved_at_utc"] = file_stamp
    meteo_data["run_time_utc"] = format_utc(run_dt)
    elev_path = save_raw_response("elevation", meteo_data, file_stamp)
    summary.append(f"Open-Meteo: {len(coordinates)} coordinate elevations -> {elev_path}")

    print("\n================ Run Summary ================")
    print(f"Run Time (UTC): {format_utc(run_dt)}")
    for item in summary:
        print(f"- {item}")
    print("=============================================")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-time", help="Pipeline clock in ISO-8601 UTC")
    parser.add_argument(
        "--elevations-from",
        help="Reuse a preserved USGS raw JSON and fetch only matching elevations.",
    )
    args = parser.parse_args()
    main(run_time_str=args.run_time, usgs_path=args.elevations_from)
