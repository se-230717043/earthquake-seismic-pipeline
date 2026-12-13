-- M6 serving star. Every object is rebuilt inside one transaction.
-- dim_date grain: one row per UTC calendar date from the first through last served event.
CREATE TABLE dim_date (
    date_key INTEGER NOT NULL PRIMARY KEY,
    utc_date TEXT NOT NULL UNIQUE,
    year INTEGER NOT NULL,
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    day INTEGER NOT NULL CHECK (day BETWEEN 1 AND 31),
    weekday_number INTEGER NOT NULL CHECK (weekday_number BETWEEN 0 AND 6),
    weekday_name TEXT NOT NULL,
    is_weekend INTEGER NOT NULL CHECK (is_weekend IN (0, 1)),
    coverage_status TEXT NOT NULL CHECK (coverage_status IN ('complete', 'partial_edge', 'unknown')),
    is_valid_day INTEGER CHECK (is_valid_day IN (0, 1) OR is_valid_day IS NULL)
) STRICT;

-- dim_location grain: one row per coordinate-derived source_id in the cleaned location entity.
CREATE TABLE dim_location (
    location_key INTEGER NOT NULL PRIMARY KEY,
    source_id TEXT NOT NULL UNIQUE,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    elevation_m REAL NOT NULL,
    elevation_band TEXT NOT NULL CHECK (
        elevation_band IN ('At/below sea level', 'Lowland (0-500 m)', 'Highland (>500 m)')
    ),
    spatial_cell_10deg TEXT NOT NULL
) STRICT;

-- fact_earthquake_event grain: one row per usable cleaned USGS earthquake event.
CREATE TABLE fact_earthquake_event (
    event_id TEXT NOT NULL PRIMARY KEY,
    date_key INTEGER NOT NULL,
    location_key INTEGER NOT NULL,
    event_time_utc TEXT NOT NULL,
    magnitude_flag TEXT NOT NULL CHECK (magnitude_flag IN ('ok', 'unusual_high')),
    event_count INTEGER NOT NULL CHECK (event_count = 1),
    magnitude_sum REAL NOT NULL,
    magnitude_count INTEGER NOT NULL CHECK (magnitude_count = 1),
    FOREIGN KEY (date_key) REFERENCES dim_date(date_key),
    FOREIGN KEY (location_key) REFERENCES dim_location(location_key)
) STRICT;
