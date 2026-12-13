# Serving Layer Design - Earthquake & Seismic Activity Tracking Pipeline

Student responsible for M6: Yaşar Kaki.

## 1. The questions

The serving layer answers three questions already investigated in M4. Values in the core SQL below are bound parameters; no data value is formatted into SQL.

| # | Question | Asked how often, by whom | Rules the core query repeats |
|---|---|---|---|
| Q1 | How do event count and mean magnitude vary by fixed elevation band? | Each analysis/report refresh, by the project researchers | `ok` and `unusual_high` magnitudes; valid coordinates and elevations; UTC event clock; all returned events; fixed elevation bands; latest Type 1 location attributes |
| Q2 | How do event counts vary across complete UTC calendar days? | Weekly during monitoring and each report refresh | Same quality filters; UTC event clock; a continuous calendar; partial edge days kept and marked; latest Type 1 location attributes |
| Q3 | What is the spatial-cell-weighted mean-magnitude contrast between highland and at/below-sea-level locations? | At each milestone analysis, by the project researchers | Same quality filters and UTC clock; 10-degree spatial cells; cell means computed from additive sum/count; all cells retained; latest Type 1 location attributes |

### Q1 core query

```sql
SELECT CASE
           WHEN l.elevation <= 0 THEN 'At/below sea level'
           WHEN l.elevation <= 500 THEN 'Lowland (0-500 m)'
           ELSE 'Highland (>500 m)'
       END AS elevation_band,
       COUNT(*) AS events,
       SUM(e.magnitude) / COUNT(e.magnitude) AS mean_magnitude
FROM earthquake_events_clean AS e
JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
WHERE e.magnitude_flag IN (?, ?)
  AND l.coordinate_flag = ?
  AND l.elevation_flag = ?
GROUP BY elevation_band;
```

Parameters: `('ok', 'unusual_high', 'ok', 'ok')`.

### Q2 core query

```sql
SELECT date(e.event_time) AS utc_date, COUNT(*) AS events
FROM earthquake_events_clean AS e
JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
WHERE e.magnitude_flag IN (?, ?)
  AND l.coordinate_flag = ?
  AND l.elevation_flag = ?
  AND date(e.event_time) NOT IN (
      SELECT date(MIN(event_time)) FROM earthquake_events_clean
      UNION
      SELECT date(MAX(event_time)) FROM earthquake_events_clean
  )
GROUP BY date(e.event_time)
ORDER BY utc_date;
```

Parameters: `('ok', 'unusual_high', 'ok', 'ok')`. The serving query uses `dim_date.coverage_status = ?` with parameter `complete`; it does not infer coverage from event counts at query time.

### Q3 core query

```sql
WITH cell_means AS (
    SELECT CASE WHEN l.elevation <= 0 THEN ? ELSE ? END AS elevation_band,
           CAST(floor(l.latitude / 10.0) AS INTEGER) || '_' ||
           CAST(floor(l.longitude / 10.0) AS INTEGER) AS spatial_cell,
           SUM(e.magnitude) / COUNT(e.magnitude) AS cell_mean
    FROM earthquake_events_clean AS e
    JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
    WHERE e.magnitude_flag IN (?, ?)
      AND l.coordinate_flag = ?
      AND l.elevation_flag = ?
      AND (l.elevation <= 0 OR l.elevation > 500)
    GROUP BY elevation_band, spatial_cell
)
SELECT elevation_band, COUNT(*) AS cells, AVG(cell_mean) AS mean_of_cell_means
FROM cell_means
GROUP BY elevation_band
ORDER BY elevation_band;
```

Parameters: `('At/below sea level', 'Highland (>500 m)', 'ok', 'unusual_high', 'ok', 'ok')`.

## 2. The design

```mermaid
erDiagram
    dim_date ||--o{ fact_earthquake_event : "date_key"
    dim_location ||--o{ fact_earthquake_event : "location_key"
    dim_date {
        int date_key PK
        text utc_date UK
        int year
        int month
        int day
        int weekday_number
        text weekday_name
        int is_weekend
        text coverage_status
        int is_valid_day
    }
    dim_location {
        int location_key PK
        text source_id UK
        real latitude
        real longitude
        real elevation_m
        text elevation_band
        text spatial_cell_10deg
    }
    fact_earthquake_event {
        text event_id PK
        int date_key FK
        int location_key FK
        text event_time_utc
        text magnitude_flag
        int event_count
        real magnitude_sum
        int magnitude_count
    }
```

| Table | Grain (one sentence) | Built from | Rebuilt |
|---|---|---|---|
| `fact_earthquake_event` | One row per usable cleaned USGS earthquake event. | `earthquake_events_clean`, joined to a valid `dim_location` | Every pipeline run, in one transaction |
| `dim_location` | One row per coordinate-derived `source_id` in the cleaned location entity. | `elevation_locations_clean` with valid coordinate/elevation flags | Every pipeline run, in the same transaction |
| `dim_date` | One row per UTC calendar date from the first through last served event. | Recursive CTE over the usable cleaned event range | Every pipeline run, in the same transaction |

| Column | Table | Classification | Stored with / reason |
|---|---|---|---|
| `event_count` | `fact_earthquake_event` | Additive across every dimension | Literal `1` |
| `magnitude_sum` | `fact_earthquake_event` | Additive across every dimension | Event magnitude at event grain |
| `magnitude_count` | `fact_earthquake_event` | Additive across every dimension | Literal `1`; mean is always recomputed as `SUM(magnitude_sum) / SUM(magnitude_count)` |
| Mean magnitude | Query result only | Non-additive | Not stored; reconstructed from sum and count |
| `elevation_m` | `dim_location` | Non-additive descriptive attribute | Never summed; used for slicing and relationships |

Rules applied once in `src/build_serving.py`:

- Quality: magnitudes flagged `ok` or scientifically valid `unusual_high`; locations must have `coordinate_flag = 'ok'` and `elevation_flag = 'ok'`. Invalid rows are not silently lost: the STOP reconciliation check defines and reports the exact eligible core population.
- Clock: `event_time` is parsed and keyed in UTC. USGS supplies UTC, the study is global, and no timezone polygon/source exists to derive a defensible local civil date. Applying Turkey time or a fixed offset would misdate global events.
- Coverage: the recursive date dimension includes every UTC date in the observed range. The first and last dates are retained as `partial_edge` with `is_valid_day = 0`; internal dates are `complete`. Q2 asks specifically for complete days and filters the flag, while other questions retain edge events.
- Calendar: weekday and weekend fields are computed once from the continuous UTC calendar. Holidays and seasons are omitted because a global 24.3-day snapshot has no single local holiday calendar and cannot support seasonality.
- Elevation: fixed M4 bands are computed once (`<=0`, `0-500`, `>500` metres).
- Spatial grouping: the M4 10-degree cell is computed once using mathematical floor, including negative coordinates.

The build runs after cleaning and before both validation processes in `run_pipeline.py`. It uses `BEGIN IMMEDIATE`, drops and recreates all three tables, inserts their rows, runs `foreign_key_check`, and commits only on success. `sqlite3.executescript()` is deliberately not used because it would implicitly commit the open transaction. No notebook imports or builds the serving layer.

### Star or not

A star is justified by the questions, not by convention. All three questions reuse the same event population and repeatedly slice it by two independent descriptive axes: calendar and location/elevation/spatial cell. `dim_date` supplies a continuous calendar and explicit coverage rows that do not exist in the source facts. `dim_location` applies elevation bands and spatial cells once and is conformed for Q1 and Q3. A single wide table would duplicate 1,499 coordinate attributes across events, would not represent zero-event calendar dates, and would repeat the same band/cell expressions in every query.

### Core-to-serving equivalence

The serving Q1 returns exactly the M4 result: at/below sea level `n=1,010`, mean `3.9908217822`; highland `n=302`, mean `3.7931788079`; lowland `n=188`, mean `3.4821646296`. Q2 returns the same 23 complete dates and counts as the core query (including the peak of 135 on 2026-10-24). Q3 returns 89 at/below-sea-level cells with mean `4.4270957994` and 55 highland cells with mean `4.0311890551`, a highland-minus-sea contrast of `-0.3959067443`, matching M4.

## 3. History

| Entity | Attribute | Type 1 / 2 | Why |
|---|---|---|---|
| Date | `utc_date`, year, month, day, weekday fields, weekend flag | Type 1 deterministic | These are immutable derivations of the UTC key. Rebuilding corrects an implementation error; historical versions have no analytical meaning. |
| Date | `coverage_status`, `is_valid_day` | Type 1 deterministic | These describe the current snapshot boundary. A new full rebuild recomputes them from the served range. |
| Location | latitude, longitude | New entity on change | Coordinates are encoded in durable `source_id`; a coordinate move changes identity and receives a new location row, preventing before/after conflation. |
| Location | `elevation_m` | Type 1 | A DEM correction should update current analyses; none of the selected questions asks what elevation the API reported at an earlier retrieval. |
| Location | `elevation_band` | Type 1 derived | It follows the current elevation and fixed band rules. Keeping an old band after an elevation correction would make Q1 internally inconsistent. |
| Location | `spatial_cell_10deg` | Type 1 derived | It follows the current coordinates and fixed grid. Coordinate changes are new entities. |

`event_id`, keys, and the three fact measures are not descriptive dimension attributes. The serving layer intentionally does not carry `place`, because none of the selected questions slices by it. The clean core remains the source if a later question needs place text.

### Evidence of change

The repository contains one earthquake raw snapshot, `20261115T161620Z.json`, with 1,500 records, 1,500 distinct event IDs, 1,259 distinct place strings, and magnitudes 2.5-7.0. It contains one paired elevation snapshot with 1,499 locations and 1,499 distinct coordinates. Therefore there is no before/after pair on which to claim an observed magnitude, place, coordinate, or elevation change. The reproducible result is: **one snapshot pair; zero comparable snapshot pairs; historical change is not observable**. This is evidence for not fabricating Type 2 history, not evidence that attributes can never change.

### Type 2 versions

No Type 2 dimension is built because the three questions ask for current corrected geography and there is only one preserved snapshot. Consequently the six Type 2 mechanisms (raw-snapshot LAG/LEAD construction, half-open intervals, current sentinel, partial unique current index, beginning-of-time first version, and a declared `valid_from` error bound) are not applicable. If a future question asks how an API attribute was reported at event-analysis time, the pipeline must first preserve at least two entity snapshots and implement all six together.

### Changes of identity

A changed latitude/longitude produces a different coordinate-derived `source_id` and therefore a new location entity. Readers see the break through the new `location_key`; reports never join a moved coordinate to the old location under the same identity. Elevation or band corrections under unchanged coordinates remain Type 1 versions of that location.

## 4. Physical design

### Size and growth

The measured database is 1.310720 MB. Row counts are: `fact_earthquake_event` 1,500; `dim_location` 1,499; `dim_date` 25; raw/clean event tables 1,500 each; raw/clean location tables 1,499 each; `location_mapping` 2; both quarantine tables 0.

No multi-run M5 log was present in the checkout, so `measure.py` labels growth honestly as a proxy from the data: 1,500 served events over 24.304433 event-span days, or 61.717136 rows/day. At that rate, the largest 1,500-row table reaches 150,000 rows after 2,406.139 days from the latest event date, on 2033-06-17. This forecast assumes the observed event rate and append-oriented future collection; the latest-1,500 recovery snapshot itself is not a long-run growth study.

### Questions and plans

| Question | Plan interpretation | Median time after one warm-up (5 runs) |
|---|---|---:|
| Q1 | Scan the small fact, primary-key lookup into location, temporary B-tree for grouping | 1.033200 ms |
| Q2 | Scan the fact, primary-key lookup into date, temporary B-trees for grouping/order | 1.088400 ms |
| Q3 | Co-routine for cell means, fact scan, location primary-key lookups, temporary B-trees for both grouping levels | 1.836600 ms |

### Indexes

Production has no secondary indexes. The three questions aggregate most or all 1,500 facts, so a sequential fact scan is the appropriate plan. Primary keys and the two dimension `UNIQUE` constraints remain for identity and point lookup.

This no-index decision was tested rather than assumed. On a temporary current-size copy, a candidate set (`fact(location_key)`, `fact(date_key)`, and `location(elevation_band, spatial_cell_10deg, location_key)`) increased the rebuilt database from 1,310,720 to 1,413,120 bytes. The no-index rebuild took 32.683900 ms; rebuild plus candidates took 41.528500 ms, with 16.869000 ms spent creating indexes after inserts.

At a synthetic 100x fact size (150,000 rows), the candidates added 3,608,576 bytes and took 155.170100 ms to create. They changed plans to index searches but made every measured query slower: Q1 `151.934800 -> 617.756700 ms`, Q2 `123.707600 -> 273.574300 ms`, and Q3 `276.034400 -> 649.055300 ms`. The indexes are therefore removed. The decision should be revisited when questions add selective predicates (for example one location or a narrow date range), not merely when the table grows.

### The storage choice

SQLite is appropriate now: the measured database is 1.31 MB, the serving fact is 1,500 rows, all three queries complete in under 2 ms, and a single local pipeline writer can rebuild the star atomically. The 150,000-row synthetic benchmark remains usable without indexes (124-276 ms) and shows that adding scan-defeating indexes for non-selective aggregates is counterproductive. I would change storage when concurrent writers/readers, remote access, or a fact volume that makes full scans miss the service objective appears. For this workload that threshold is operational, not a guessed row count; PostgreSQL would be the first move for concurrency, while columnar storage would be considered for substantially larger scan-heavy history.

### Views or tables

- `fact_earthquake_event` is a table because it must be rebuilt, validated, and published atomically before readers see it.
- `dim_location` is a table because it materializes repeated band/cell rules once and is validated with the fact.
- `dim_date` is a table because it contains generated zero-event dates and explicit coverage state that a view over facts cannot preserve independently.

### `measure.py` output

The following is the complete output from a fresh `--skip-ingest` build on 2026-12-13. Timing order of magnitude is reproducible; exact timings vary by machine.

```text
SQLite 3.45.1 | DB 1.310720 MB
table dim_date: 25 rows
table dim_location: 1499 rows
table earthquake_events: 1500 rows
table earthquake_events_clean: 1500 rows
table elevation_locations: 1499 rows
table elevation_locations_clean: 1499 rows
table fact_earthquake_event: 1500 rows
table location_mapping: 2 rows
table quarantine: 0 rows
table quarantine_clean: 0 rows
growth proxy: 61.717136 served event rows/day over 24.304433 event-span days
100x: largest=earthquake_events current_rows=1500 days=2406.139 date=2033-06-17
Q1 elevation-band summary
  plan: SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY
  time: 1.033200 ms (median of 5 after warm-up)
Q2 complete-day counts
  plan: SCAN f | SEARCH d USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY | USE TEMP B-TREE FOR ORDER BY
  time: 1.088400 ms (median of 5 after warm-up)
Q3 cell-weighted contrast
  plan: CO-ROUTINE cell_means | SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY | SCAN cell_means | USE TEMP B-TREE FOR GROUP BY
  time: 1.836600 ms (median of 5 after warm-up)
candidate index build cost: without=32.683900 ms/1310720 bytes; with=41.528500 ms/1413120 bytes; index_create=16.869000 ms
synthetic 100x: fact_rows=150000 size_before_indexes=17805312 bytes
synthetic 100x candidate indexes: create=155.170100 ms size_after_indexes=21413888 bytes
synthetic Q1 elevation-band summary
  before plan: SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY
  before time: 151.934800 ms
  after plan: SCAN l USING COVERING INDEX idx_candidate_location_band_cell | SEARCH f USING INDEX idx_candidate_fact_location (location_key=?)
  after time: 617.756700 ms
synthetic Q2 complete-day counts
  before plan: SCAN f | SEARCH d USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY | USE TEMP B-TREE FOR ORDER BY
  before time: 123.707600 ms
  after plan: SCAN d | SEARCH f USING INDEX idx_candidate_fact_date (date_key=?) | USE TEMP B-TREE FOR ORDER BY
  after time: 273.574300 ms
synthetic Q3 cell-weighted contrast
  before plan: CO-ROUTINE cell_means | SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY | SCAN cell_means | USE TEMP B-TREE FOR GROUP BY
  before time: 276.034400 ms
  after plan: CO-ROUTINE cell_means | SEARCH l USING COVERING INDEX idx_candidate_location_band_cell (elevation_band=?) | SEARCH f USING INDEX idx_candidate_fact_location (location_key=?) | SCAN cell_means | USE TEMP B-TREE FOR GROUP BY
  after time: 649.055300 ms
database_sha256_before=80a06ed82715eec904ee9960cf43aa1fec845aac7e6906b315d3b54b5d6bcf2a
database_sha256_after=80a06ed82715eec904ee9960cf43aa1fec845aac7e6906b315d3b54b5d6bcf2a
database_unchanged=True
```

## 5. Validation

All checks run in `src/validate_serving.py` immediately after the build. Coverage is a WARN; all other listed checks are STOPs. Type 2 current-version validation is not applicable because no Type 2 dimension exists.

| Check | Level | Normal result | What the isolated drill changed | Actual validator output | Runner exit code |
|---|---|---|---|---|---:|
| Reconciliation | STOP | 1,500 fact rows = 1,500 usable core rows | Deleted one fact | `STOP serving.reconciliation fact rows=1499, usable core rows=1500` | 1 |
| Each record exactly once | STOP | Every eligible core `event_id` appears once | Replaced one fact ID with an extra ID while retaining row count | `STOP serving.exactly_once mismatched_ids=2, duplicate_ids=0` | 1 |
| No fact without dimensions | STOP | Every fact has date and location rows | Disabled FKs on a copy and set one `location_key=-1` | `STOP serving.dimension_rows orphan_facts=1` | 1 |
| Additive parts agree | STOP | Count 1,500 and magnitude sum 5,830.916950 | Added 1.0 to one `magnitude_sum` | `STOP serving.additive_parts fact=(1500, 5831.916950356281, 1500), core=(1500, 5830.916950356281, 1500)` | 1 |
| Coverage | WARN | Two partial edges, no empty complete dates | No destructive change; informational every run | `WARN serving.coverage partial_edge_days=2, empty_complete_days=0; rows retained and flagged` | 0 when STOPs pass |

`src/drill_serving_validation.py` created a separate temporary database for every drill. It also forced a failure after DDL/inserts but before commit. The build process exited 1, and the canonical serving digest remained `bed8495f4036235385923e56245c515dd5cb2b4e7f273f8924fac3e4875053bf` before and after, proving rollback preserved the previous serving layer.

Two successful real rebuilds produced the same digest before, after run 1, and after run 2. Their measured build times were 39.15 ms and 21.21 ms; timing differs, content does not.

## 6. What this design does not handle

This star does not answer local-civil-date, holiday, seasonal, place-text, tectonic-fault, hypocentral-depth, or historical-as-reported questions. Local dates need a timezone source and explicit daylight-saving conversion; holidays need a geography-specific calendar; historical questions need multiple preserved entity snapshots and a full Type 2 design. The current non-selective aggregates intentionally scan the fact. If future questions filter a narrow date/location range, selective indexes should be re-benchmarked first. If concurrent writes or remote consumers appear, move the serving layer to PostgreSQL before adding orchestration complexity to SQLite.
