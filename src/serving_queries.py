"""Canonical parameterized core and serving SQL for the three M6 questions."""

from dataclasses import dataclass
import math

SEA_BAND = "At/below sea level"
LOWLAND_BAND = "Lowland (0-500 m)"
HIGHLAND_BAND = "Highland (>500 m)"


@dataclass(frozen=True)
class QuerySpec:
    core_sql: str
    core_params: tuple
    serving_sql: str
    serving_params: tuple


QUERY_SPECS = {
    "Q1 elevation-band summary": QuerySpec(
        core_sql="""
            SELECT CASE
                       WHEN l.elevation <= ? THEN ?
                       WHEN l.elevation <= ? THEN ?
                       ELSE ?
                   END AS elevation_band,
                   COUNT(*) AS events,
                   SUM(e.magnitude) AS magnitude_sum,
                   COUNT(e.magnitude) AS magnitude_count,
                   SUM(e.magnitude) / COUNT(e.magnitude) AS mean_magnitude
            FROM earthquake_events_clean AS e
            JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
            WHERE e.magnitude_flag IN (?, ?)
              AND l.coordinate_flag = ?
              AND l.elevation_flag = ?
            GROUP BY elevation_band
            ORDER BY elevation_band
        """,
        core_params=(0.0, SEA_BAND, 500.0, LOWLAND_BAND, HIGHLAND_BAND, "ok", "unusual_high", "ok", "ok"),
        serving_sql="""
            SELECT l.elevation_band,
                   SUM(f.event_count) AS events,
                   SUM(f.magnitude_sum) AS magnitude_sum,
                   SUM(f.magnitude_count) AS magnitude_count,
                   SUM(f.magnitude_sum) / SUM(f.magnitude_count) AS mean_magnitude
            FROM fact_earthquake_event AS f
            JOIN dim_location AS l ON l.location_key = f.location_key
            GROUP BY l.elevation_band
            ORDER BY l.elevation_band
        """,
        serving_params=(),
    ),
    "Q2 UTC daily counts with coverage": QuerySpec(
        core_sql="""
            WITH RECURSIVE eligible AS (
                SELECT date(e.event_time) AS utc_date, e.magnitude
                FROM earthquake_events_clean AS e
                JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
                WHERE e.magnitude_flag IN (?, ?)
                  AND l.coordinate_flag = ?
                  AND l.elevation_flag = ?
            ),
            bounds AS (
                SELECT MIN(utc_date) AS first_day, MAX(utc_date) AS last_day FROM eligible
            ),
            dates(utc_date) AS (
                SELECT first_day FROM bounds WHERE first_day IS NOT NULL
                UNION ALL
                SELECT date(utc_date, '+1 day') FROM dates, bounds
                WHERE utc_date < last_day
            ),
            daily AS (
                SELECT utc_date,
                       COUNT(*) AS events,
                       SUM(magnitude) AS magnitude_sum,
                       COUNT(magnitude) AS magnitude_count
                FROM eligible
                GROUP BY utc_date
            )
            SELECT d.utc_date,
                   CASE WHEN d.utc_date IN (b.first_day, b.last_day) THEN ? ELSE ? END AS coverage_status,
                   COALESCE(x.events, 0) AS events,
                   COALESCE(x.magnitude_sum, 0.0) AS magnitude_sum,
                   COALESCE(x.magnitude_count, 0) AS magnitude_count
            FROM dates AS d
            CROSS JOIN bounds AS b
            LEFT JOIN daily AS x ON x.utc_date = d.utc_date
            ORDER BY d.utc_date
        """,
        core_params=("ok", "unusual_high", "ok", "ok", "partial_edge", "unknown"),
        serving_sql="""
            SELECT d.utc_date,
                   d.coverage_status,
                   COALESCE(SUM(f.event_count), 0) AS events,
                   COALESCE(SUM(f.magnitude_sum), 0.0) AS magnitude_sum,
                   COALESCE(SUM(f.magnitude_count), 0) AS magnitude_count
            FROM dim_date AS d
            LEFT JOIN fact_earthquake_event AS f ON f.date_key = d.date_key
            GROUP BY d.date_key, d.utc_date, d.coverage_status
            ORDER BY d.utc_date
        """,
        serving_params=(),
    ),
    "Q3 cell-weighted contrast": QuerySpec(
        core_sql="""
            WITH cell_means AS (
                SELECT CASE
                           WHEN l.elevation <= ? THEN ?
                           WHEN l.elevation > ? THEN ?
                       END AS elevation_band,
                       CAST(floor(l.latitude / 10.0) AS INTEGER) || '_' ||
                       CAST(floor(l.longitude / 10.0) AS INTEGER) AS spatial_cell_10deg,
                       SUM(e.magnitude) / COUNT(e.magnitude) AS cell_mean
                FROM earthquake_events_clean AS e
                JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
                WHERE e.magnitude_flag IN (?, ?)
                  AND l.coordinate_flag = ?
                  AND l.elevation_flag = ?
                  AND (l.elevation <= ? OR l.elevation > ?)
                GROUP BY elevation_band, spatial_cell_10deg
            )
            SELECT elevation_band, COUNT(*) AS cells, AVG(cell_mean) AS mean_of_cell_means
            FROM cell_means
            GROUP BY elevation_band
            ORDER BY elevation_band
        """,
        core_params=(0.0, SEA_BAND, 500.0, HIGHLAND_BAND, "ok", "unusual_high", "ok", "ok", 0.0, 500.0),
        serving_sql="""
            WITH cell_means AS (
                SELECT l.elevation_band,
                       l.spatial_cell_10deg,
                       SUM(f.magnitude_sum) / SUM(f.magnitude_count) AS cell_mean
                FROM fact_earthquake_event AS f
                JOIN dim_location AS l ON l.location_key = f.location_key
                WHERE l.elevation_band IN (?, ?)
                GROUP BY l.elevation_band, l.spatial_cell_10deg
            )
            SELECT elevation_band, COUNT(*) AS cells, AVG(cell_mean) AS mean_of_cell_means
            FROM cell_means
            GROUP BY elevation_band
            ORDER BY elevation_band
        """,
        serving_params=(SEA_BAND, HIGHLAND_BAND),
    ),
}


def rows_equivalent(core_rows, serving_rows, tolerance=1e-9):
    """Compare ordered SQL results, allowing only negligible float differences."""
    if len(core_rows) != len(serving_rows):
        return False
    for core_row, serving_row in zip(core_rows, serving_rows):
        if len(core_row) != len(serving_row):
            return False
        for core_value, serving_value in zip(core_row, serving_row):
            if isinstance(core_value, float) or isinstance(serving_value, float):
                if core_value is None or serving_value is None:
                    if core_value != serving_value:
                        return False
                elif not math.isclose(float(core_value), float(serving_value), rel_tol=tolerance, abs_tol=tolerance):
                    return False
            elif core_value != serving_value:
                return False
    return True


def execute_equivalence(con):
    """Return core rows, serving rows, and equivalence for every research question."""
    results = {}
    for name, spec in QUERY_SPECS.items():
        core_rows = con.execute(spec.core_sql, spec.core_params).fetchall()
        serving_rows = con.execute(spec.serving_sql, spec.serving_params).fetchall()
        results[name] = {
            "core_rows": core_rows,
            "serving_rows": serving_rows,
            "equivalent": rows_equivalent(core_rows, serving_rows),
        }
    return results
