"""Central database connection and pipeline clock utilities."""

from datetime import datetime, timezone
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "earthquake.db")
LOG_DB_PATH = os.path.join(BASE_DIR, "data", "pipeline_log.db")


def parse_run_time(run_time_str=None):
    """Return a timezone-aware UTC datetime from an ISO-8601 string or current UTC."""
    if not run_time_str:
        return datetime.now(timezone.utc).replace(microsecond=0)
    normalized = run_time_str.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.replace(microsecond=0)


def format_utc(dt):
    """Format a UTC datetime as canonical ISO-8601 string ending in Z."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path=DB_PATH, must_exist=True):
    """Open SQLite connection with foreign keys enabled.

    Refuses to silently create an empty database when must_exist=True.
    """
    target = os.path.abspath(db_path)
    if must_exist and not os.path.exists(target):
        raise FileNotFoundError(f"Required database does not exist: {target}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    con = sqlite3.connect(target)
    con.execute("PRAGMA foreign_keys = ON;")
    return con
