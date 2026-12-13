# Serving Layer Design - Earthquake & Seismic Activity Tracking Pipeline

Student responsible for M6: Yaşar Kaki.

## 1. The questions

The serving layer answers three questions already investigated in M4. Values in the core SQL below are bound parameters; no data value is formatted into SQL.

| # | Question | Asked how often, by whom | Rules the core query repeats |
|---|---|---|---|
| Q1 | How do event count and mean magnitude vary by fixed elevation band? | Each analysis/report refresh, by the project researchers | `ok` and `unusual_high` magnitudes; valid coordinates and elevations; UTC event clock; all returned events; fixed elevation bands; latest Type 1 location attributes |
| Q2 | How do event counts vary across UTC calendar days, with coverage status shown? | Weekly during monitoring and each report refresh | Same quality filters; UTC event clock; a continuous calendar; edge days marked partial; all other days marked unknown unless ingestion evidence proves completeness |
| Q3 | What is the spatial-cell-weighted mean-magnitude contrast between highland and at/below-sea-level locations? | At each milestone analysis, by the project researchers | Same quality filters and UTC clock; 10-degree spatial cells; cell means computed from additive sum/count; all cells retained; latest Type 1 location attributes |

### Q1 core query

```sql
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
ORDER BY elevation_band;
```

Parameters: `(0.0, 'At/below sea level', 500.0, 'Lowland (0-500 m)', 'Highland (>500 m)', 'ok', 'unusual_high', 'ok', 'ok')`.

### Q2 core query

```sql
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
    SELECT date(utc_date, '+1 day') FROM dates, bounds WHERE utc_date < last_day
),
daily AS (
    SELECT utc_date, COUNT(*) AS events,
           SUM(magnitude) AS magnitude_sum, COUNT(magnitude) AS magnitude_count
    FROM eligible GROUP BY utc_date
)
SELECT d.utc_date,
       CASE WHEN d.utc_date IN (b.first_day, b.last_day) THEN ? ELSE ? END AS coverage_status,
       COALESCE(x.events, 0) AS events,
       COALESCE(x.magnitude_sum, 0.0) AS magnitude_sum,
       COALESCE(x.magnitude_count, 0) AS magnitude_count
FROM dates AS d
CROSS JOIN bounds AS b
LEFT JOIN daily AS x ON x.utc_date = d.utc_date
ORDER BY d.utc_date;
```

Parameters: `('ok', 'unusual_high', 'ok', 'ok', 'partial_edge', 'unknown')`. No day is filtered out. The source is a single limit-based snapshot, so it proves neither complete internal days nor zero-event days; `unknown` preserves that uncertainty.

### Q3 core query

```sql
WITH cell_means AS (
    SELECT CASE WHEN l.elevation <= ? THEN ?
                WHEN l.elevation > ? THEN ? END AS elevation_band,
           CAST(floor(l.latitude / 10.0) AS INTEGER) || '_' ||
           CAST(floor(l.longitude / 10.0) AS INTEGER) AS spatial_cell,
           SUM(e.magnitude) / COUNT(e.magnitude) AS cell_mean
    FROM earthquake_events_clean AS e
    JOIN elevation_locations_clean AS l ON l.source_id = e.location_source_id
    WHERE e.magnitude_flag IN (?, ?)
      AND l.coordinate_flag = ?
      AND l.elevation_flag = ?
      AND (l.elevation <= ? OR l.elevation > ?)
    GROUP BY elevation_band, spatial_cell
)
SELECT elevation_band, COUNT(*) AS cells, AVG(cell_mean) AS mean_of_cell_means
FROM cell_means
GROUP BY elevation_band
ORDER BY elevation_band;
```

Parameters: `(0.0, 'At/below sea level', 500.0, 'Highland (>500 m)', 'ok', 'unusual_high', 'ok', 'ok', 0.0, 500.0)`.

`src/serving_queries.py` is the executable source of truth for all six parameterized queries (core and serving). Both `validate_serving.py` and `measure.py` import these definitions, preventing documentation-only equivalence claims.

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
- Coverage: the recursive date dimension includes every UTC date in the observed range. The first and last dates are `partial_edge` with `is_valid_day = 0`. The other 23 dates are `unknown` with `is_valid_day = NULL`, because one limit-based raw snapshot cannot prove completeness. Q2 retains every date and exposes the status; no coverage filter silently removes rows.
- Calendar: weekday and weekend fields are computed once from the continuous UTC calendar. Holidays and seasons are omitted because a global 24.3-day snapshot has no single local holiday calendar and cannot support seasonality.
- Elevation: fixed M4 bands are computed once (`<=0`, `0-500`, `>500` metres).
- Spatial grouping: the M4 10-degree cell is computed once using mathematical floor, including negative coordinates.

The build runs after cleaning and before both validation processes in `run_pipeline.py`. It uses `BEGIN IMMEDIATE`, drops and recreates all three tables, inserts their rows, runs `foreign_key_check`, and commits only on success. `sqlite3.executescript()` is deliberately not used because it would implicitly commit the open transaction. No notebook imports or builds the serving layer.

### Star or not

A star is justified by the questions, not by convention. All three questions reuse the same event population and repeatedly slice it by two independent descriptive axes: calendar and location/elevation/spatial cell. `dim_date` supplies a continuous calendar and explicit coverage rows that do not exist in the source facts. `dim_location` applies elevation bands and spatial cells once and is conformed for Q1 and Q3. A single wide table would duplicate 1,499 coordinate attributes across events, would not represent zero-event calendar dates, and would repeat the same band/cell expressions in every query.

### Core-to-serving equivalence

Automatic validation executes both versions of every question and compares complete ordered result sets with a `1e-9` floating tolerance. Q1 returns identical 3-row results: at/below sea level `n=1,010`, sum `4,030.73`, mean `3.9908217822`; highland `n=302`, sum `1,145.54`, mean `3.7931788079`; lowland `n=188`, sum `654.6469503563`, mean `3.4821646296`. Q2 returns identical 25-row results with 2 partial edges, 23 unknown dates, and 1,500 total events; its peak is 135 on 2026-10-24, whose coverage remains unknown. Q3 returns identical 2-row results: 89 at/below-sea-level cells at `4.4270957994` and 55 highland cells at `4.0311890551`, a highland-minus-sea contrast of `-0.3959067443`.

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

The repository contains one earthquake raw snapshot, `20261115T161620Z.json`, with 1,500 records, 1,500 distinct event IDs, 1,259 distinct non-null place strings, 1 null place, and magnitudes 2.5-7.0. It contains one paired elevation snapshot with 1,499 locations. Therefore there are zero comparable snapshot pairs and zero shared-event comparisons; the reported zero attribute changes mean **not observable**, not “attributes never change.” Timestamped raw landing remains active in `ingest.py`, so a future second snapshot will make comparison possible without changing this design retroactively.

### Type 2 versions

No Type 2 dimension is built because the three questions ask for current corrected geography and there is only one preserved snapshot. Consequently the six Type 2 mechanisms (raw-snapshot LAG/LEAD construction, half-open intervals, current sentinel, partial unique current index, beginning-of-time first version, and a declared `valid_from` error bound) are not applicable. If a future question asks how an API attribute was reported at event-analysis time, the pipeline must first preserve at least two entity snapshots and implement all six together.

### Changes of identity

A changed latitude/longitude produces a different coordinate-derived `source_id` and therefore a new location entity. Readers see the break through the new `location_key`; reports never join a moved coordinate to the old location under the same identity. Elevation or band corrections under unchanged coordinates remain Type 1 versions of that location.

## 4. Physical design

### Size and growth

The measured database is 1.310720 MB. Row counts are: `fact_earthquake_event` 1,500; `dim_location` 1,499; `dim_date` 25; raw/clean event tables 1,500 each; raw/clean location tables 1,499 each; `location_mapping` 2; both quarantine tables 0.

The current `pipeline_log.db` contains 15 step rows across 3 successful M6 rebuild runs but 0 M5-only historical runs, so it cannot support an M5 growth estimate. `measure.py` therefore labels growth as a data proxy: 1,500 served events over 24.304433 event-span days, or 61.717136 rows/day. At that rate, the largest 1,500-row table reaches 150,000 rows after 2,406.139 days from the latest event date, on 2033-06-17. This forecast assumes the observed event rate and append-oriented future collection; it is not presented as observed database growth.

### Questions and plans

| Question | Plan interpretation | Median time after one warm-up (5 runs) |
|---|---|---:|
| Q1 | Scan the small fact, primary-key lookup into location, temporary B-tree for grouping | 0.562800 ms |
| Q2 | Scan the date dimension, build an automatic covering lookup for the left join, temporary B-tree for order | 0.928000 ms |
| Q3 | Co-routine for cell means, fact scan, location primary-key lookups, temporary B-trees for both grouping levels | 0.830200 ms |

### Indexes

Production has no secondary indexes. The three questions aggregate most or all 1,500 facts, so a sequential fact scan is the appropriate plan. Primary keys and the two dimension `UNIQUE` constraints remain for identity and point lookup.

This no-index decision was tested rather than assumed. On a temporary current-size copy, a candidate set (`fact(location_key)`, `fact(date_key)`, and `location(elevation_band, spatial_cell_10deg, location_key)`) increased the rebuilt database from 1,310,720 to 1,413,120 bytes. The no-index rebuild took 13.276500 ms; rebuild plus candidates took 24.306500 ms, with 7.367400 ms spent creating indexes after inserts.

At a synthetic 100x fact size (150,000 rows), the candidates added 3,608,576 bytes and took 108.228900 ms to create. Q1 slowed from `122.038500` to `429.113800 ms`; Q3 slowed from `175.858100` to `380.335800 ms`. The date index improved Q2 from `379.179100` to `137.270600 ms`. Production remains index-free at 1,500 facts because all current queries are below 1 ms and the combined index set costs space and rebuild work. The measured change point is approximately the demonstrated 150,000-row scale: add only `fact(date_key)` first if Q2 latency becomes material; do not add the location candidates without a selective workload.

### The storage choice

SQLite is appropriate now: the measured database is 1.310720 MB, the serving fact is 1,500 rows, all three queries complete below 1 ms on this run, and a single local pipeline writer can rebuild the star atomically. At 150,000 synthetic facts, unindexed medians were 122.038500, 379.179100, and 175.858100 ms for Q1-Q3. I would add the measured date index before changing engines if Q2 becomes material; PostgreSQL becomes appropriate for concurrent writers or remote consumers, and columnar storage for substantially larger scan-heavy history.

### Views or tables

- `fact_earthquake_event` is a table because it must be rebuilt, validated, and published atomically before readers see it.
- `dim_location` is a table because it materializes repeated band/cell rules once and is validated with the fact.
- `dim_date` is a table because it contains generated zero-event dates and explicit coverage state that a view over facts cannot preserve independently.

### `measure.py` output

The following is the complete output from the final fresh `--skip-ingest` build on 2026-12-13. Timing order of magnitude is reproducible; exact timings vary by machine.

```text
=== SUBMISSION EVIDENCE ===
database_available=True path=data\earthquake.db bytes=1310720
pipeline_log_available=True path=data\pipeline_log.db bytes=12288
database_quick_check=ok
pipeline_log_quick_check=ok
pipeline_log_rows=15
pipeline_runs=3
m5_only_successful_runs=0
m6_successful_runs=3
successful_build_steps=3
=== RAW HISTORY EVIDENCE ===
earthquake_snapshots=1 elevation_snapshots=1 comparable_snapshot_pairs=0 shared_event_comparisons=0
magnitude_changes=0 place_changes=0 coordinate_changes=0
latest_earthquake_records=1500 distinct_event_ids=1500 distinct_non_null_places=1259 place_nulls=1 magnitude_min=2.5 magnitude_max=7
=== DATABASE SIZE AND ROWS ===
measurement_config: timing_runs=5 synthetic_factor=100 elevation_band_breaks_m=0,500 spatial_cell_degrees=10 equivalence_tolerance=1e-9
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
coverage: partial_edge_days=2 unknown_days=23 proven_complete_days=0 zero_event_days=0
growth proxy: 61.717136 served event rows/day over 24.304433 event-span days
100x: largest=earthquake_events current_rows=1500 days=2406.139 date=2033-06-17
=== QUESTION RESULTS, EQUIVALENCE, PLANS, AND TIMES ===
Q1 elevation-band summary
  core_row_count=3 serving_row_count=3
  core_result_sha256=c4afdee39dcf4b91dee082902cb2c6e950e673cf75058c348bbad093c73273b1
  serving_result_sha256=c4afdee39dcf4b91dee082902cb2c6e950e673cf75058c348bbad093c73273b1
  equivalent=True
  result_rows=[('At/below sea level', 1010, 4030.73, 1010, 3.9908217821782177), ('Highland (>500 m)', 302, 1145.54, 302, 3.7931788079470197), ('Lowland (0-500 m)', 188, 654.6469503562809, 188, 3.4821646295546853)]
  plan: SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY
  time: 0.562800 ms (median of 5 after warm-up)
Q2 UTC daily counts with coverage
  core_row_count=25 serving_row_count=25
  core_result_sha256=f846e4c837cce2fbe4baefbafa25d6f09b16b398d981e40e7449ead880a61502
  serving_result_sha256=f846e4c837cce2fbe4baefbafa25d6f09b16b398d981e40e7449ead880a61502
  equivalent=True
  result_summary=first=('2026-10-22', 'partial_edge', 65, 272.03000000000003, 65) last=('2026-11-15', 'partial_edge', 32, 117.76, 32) peak=('2026-10-24', 'unknown', 135, 605.1899999999999, 135) total_events=1500
  plan: SCAN d USING INDEX sqlite_autoindex_dim_date_1 | BLOOM FILTER ON f (date_key=?) | SEARCH f USING AUTOMATIC COVERING INDEX (date_key=?) LEFT-JOIN | USE TEMP B-TREE FOR ORDER BY
  time: 0.928000 ms (median of 5 after warm-up)
Q3 cell-weighted contrast
  core_row_count=2 serving_row_count=2
  core_result_sha256=928a7343e82ec307f2e0f505f6381ab0470554436185d60f953b5e85dd03307b
  serving_result_sha256=928a7343e82ec307f2e0f505f6381ab0470554436185d60f953b5e85dd03307b
  equivalent=True
  result_rows=[('At/below sea level', 89, 4.427095799384374), ('Highland (>500 m)', 55, 4.031189055052692)]
  highland_minus_sea=-0.3959067443316826
  plan: CO-ROUTINE cell_means | SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY | SCAN cell_means | USE TEMP B-TREE FOR GROUP BY
  time: 0.830200 ms (median of 5 after warm-up)
=== DETERMINISTIC REBUILDS ===
digest_before=6d6f550819ee8f62334174adb1e788fef4164319265cdada5c06f0a4ffc8b1e4
digest_after_run_1=6d6f550819ee8f62334174adb1e788fef4164319265cdada5c06f0a4ffc8b1e4
digest_after_run_2=6d6f550819ee8f62334174adb1e788fef4164319265cdada5c06f0a4ffc8b1e4
deterministic=True
rebuild_time_1_ms=21.220700 rebuild_time_2_ms=9.905800
candidate index build cost: without=13.276500 ms/1310720 bytes; with=24.306500 ms/1413120 bytes; index_create=7.367400 ms
synthetic 100x: fact_rows=150000 size_before_indexes=17805312 bytes
synthetic 100x candidate indexes: create=108.228900 ms size_after_indexes=21413888 bytes
synthetic Q1 elevation-band summary
  before plan: SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY
  before time: 122.038500 ms
  after plan: SCAN l USING COVERING INDEX idx_candidate_location_band_cell | SEARCH f USING INDEX idx_candidate_fact_location (location_key=?)
  after time: 429.113800 ms
synthetic Q2 UTC daily counts with coverage
  before plan: SCAN d USING INDEX sqlite_autoindex_dim_date_1 | BLOOM FILTER ON f (date_key=?) | SEARCH f USING AUTOMATIC COVERING INDEX (date_key=?) LEFT-JOIN | USE TEMP B-TREE FOR ORDER BY
  before time: 379.179100 ms
  after plan: SCAN d USING INDEX sqlite_autoindex_dim_date_1 | SEARCH f USING INDEX idx_candidate_fact_date (date_key=?) LEFT-JOIN | USE TEMP B-TREE FOR ORDER BY
  after time: 137.270600 ms
synthetic Q3 cell-weighted contrast
  before plan: CO-ROUTINE cell_means | SCAN f | SEARCH l USING INTEGER PRIMARY KEY (rowid=?) | USE TEMP B-TREE FOR GROUP BY | SCAN cell_means | USE TEMP B-TREE FOR GROUP BY
  before time: 175.858100 ms
  after plan: CO-ROUTINE cell_means | SEARCH l USING COVERING INDEX idx_candidate_location_band_cell (elevation_band=?) | SEARCH f USING INDEX idx_candidate_fact_location (location_key=?) | SCAN cell_means | USE TEMP B-TREE FOR GROUP BY
  after time: 380.335800 ms
=== FAILURE DRILLS ===
=== DRILL reconciliation ===
STOP serving.reconciliation fact rows=1499, usable core rows=1500
WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged
runner_exit_code=1
=== DRILL exactly_once ===
STOP serving.exactly_once mismatched_ids=2, duplicate_ids=0
WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged
runner_exit_code=1
=== DRILL dimension_rows ===
STOP serving.dimension_rows orphan_facts=1
WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged
runner_exit_code=1
=== DRILL additive_parts ===
STOP serving.additive_parts fact=(1500, 5831.916950356281, 1500), core=(1500, 5830.916950356281, 1500)
WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged
runner_exit_code=1
=== DRILL additive_by_location ===
STOP serving.additive_by_location mismatched_location_groups=2
WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged
runner_exit_code=1
=== DRILL additive_by_period ===
STOP serving.additive_by_period mismatched_utc_dates=2
WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged
runner_exit_code=1
=== DRILL query_equivalence ===
STOP serving.query_equivalence Q1 elevation-band summary core_rows=3 serving_rows=3
PASS serving.query_equivalence Q2 UTC daily counts with coverage core_rows=25
STOP serving.query_equivalence Q3 cell-weighted contrast core_rows=2 serving_rows=2
WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged
runner_exit_code=1
=== DRILL transaction_rollback ===
[ERROR] serving build rolled back: Simulated serving build failure before COMMIT
runner_exit_code=1
serving_digest_before=6d6f550819ee8f62334174adb1e788fef4164319265cdada5c06f0a4ffc8b1e4
serving_digest_after=6d6f550819ee8f62334174adb1e788fef4164319265cdada5c06f0a4ffc8b1e4
previous_serving_preserved=True
=== READ-ONLY PROOF ===
database_sha256_before=6f52f839e8d5dc2bb133910897249b6032b992fe7867ba7b353ff313d0679818
database_sha256_after=6f52f839e8d5dc2bb133910897249b6032b992fe7867ba7b353ff313d0679818
database_unchanged=True
```

## 5. Validation

All checks run in `src/validate_serving.py` immediately after the build. Coverage is a WARN; all other listed checks are STOPs. Type 2 current-version validation is not applicable because no Type 2 dimension exists.

| Check | Level | Normal result | What the isolated drill changed | Actual validator output | Runner exit code |
|---|---|---|---|---|---:|
| Reconciliation | STOP | 1,500 fact rows = 1,500 usable core rows | Deleted one fact | `STOP serving.reconciliation fact rows=1499, usable core rows=1500` | 1 |
| Each record exactly once | STOP | Every eligible core `event_id` appears once | Replaced one fact ID with an extra ID while retaining row count | `STOP serving.exactly_once mismatched_ids=2, duplicate_ids=0` | 1 |
| No fact without dimensions | STOP | Every fact has date and location rows | Disabled FKs on a copy and set one `location_key=-1` | `STOP serving.dimension_rows orphan_facts=1` | 1 |
| Additive parts agree globally | STOP | Count 1,500 and magnitude sum 5,830.916950 | Added 1.0 to one `magnitude_sum` | `STOP serving.additive_parts fact=(1500, 5831.916950356281, 1500), core=(1500, 5830.916950356281, 1500)` | 1 |
| Additive parts by location entity | STOP | Every location count/sum/count tuple agrees | Moved one fact to another valid location without changing global totals | `STOP serving.additive_by_location mismatched_location_groups=2` | 1 |
| Additive parts by UTC period | STOP | Every UTC-date count/sum/count tuple agrees | Moved one fact to another valid date without changing global totals | `STOP serving.additive_by_period mismatched_utc_dates=2` | 1 |
| Q1-Q3 result equivalence | STOP | Full ordered core and serving results agree for all three questions | Changed one dimension band while retaining keys and row count | Q1 and Q3 emitted `STOP`; Q2 still emitted `PASS` | 1 |
| Coverage | WARN | 2 partial edges, 23 unknown dates, 0 proven complete dates, 0 zero-event dates | No destructive change; informational every run | `WARN serving.coverage partial_edge_days=2, unknown_days=23, proven_complete_days=0, zero_event_days=0; rows retained and flagged` | 0 when STOPs pass |

`src/drill_serving_validation.py` created a separate temporary database for every drill. It also forced a failure after DDL/inserts but before commit. The build process exited 1, and the canonical serving digest remained `6d6f550819ee8f62334174adb1e788fef4164319265cdada5c06f0a4ffc8b1e4` before and after, proving rollback preserved the previous serving layer.

Two temporary-copy rebuilds produced the same digest before, after run 1, and after run 2. Their measured times were 21.220700 ms and 9.905800 ms; timing differs, content does not.

### Submission and automatic-zero audit

| Requirement | Evidence | Status |
|---|---|---|
| Serving layer built inside `run_pipeline.py` | Latest run `4a51780a` executed load, clean, build, serving validation, and core validation; runner exit code 0. The log contains 3 successful build-step rows. | Pass |
| Measurements from the submitted database | `measure.py` opens `earthquake.db` read-only; SHA-256 was identical before and after. Synthetic/index/drill work uses temporary copies. | Pass |
| Fact grain stated in one sentence | SQL comment and section 2 both say one row per usable cleaned USGS event. | Pass |
| No runtime value formatted into SQL | Canonical research SQL and new validation SQL bind values as parameters. Dynamic identifiers are fixed internal table/column names, never external values. | Pass |
| Required built database | `data/earthquake.db` exists, is 1,310,720 bytes, and `PRAGMA quick_check=ok`. | Available |
| Required pipeline log database | `data/pipeline_log.db` exists, is 12,288 bytes, and `PRAGMA quick_check=ok`; it contains 15 rows across 3 M6 runs and the serving build step. | Available |
| Actual historical M5-only rows | The current log contains 0 M5-only successful runs. Earlier M5 outputs survive only as documentation in `docs/pipeline.md`; they are not claimed as present in the database. Growth therefore comes from data. | Explicit limitation |
| Raw submission evidence | The repository contains one timestamped earthquake snapshot and one paired elevation snapshot. | Available |
| README and design | README includes grains, rebuild/measure commands, diagram link, and M6 status; this document follows Appendix A. | Pass |
| Scheduler still running | `ops/task_scheduler.xml` exists, but both `schtasks` and `Get-ScheduledTask` were inaccessible from this audit environment. Current activation is not claimed. | Must verify on submission machine |
| Repository URL, tag, and push | `origin` is configured. Per the owner's instruction for this audit, the new compliance commit is local only; no new push or `m6` tag is made. | Pending owner approval |

## 6. What this design does not handle

This star does not answer local-civil-date, holiday, seasonal, place-text, tectonic-fault, hypocentral-depth, or historical-as-reported questions. Local dates need a timezone source and explicit daylight-saving conversion; holidays need a geography-specific calendar; historical questions need multiple preserved entity snapshots and a full Type 2 design. The current non-selective aggregates intentionally scan the fact. If future questions filter a narrow date/location range, selective indexes should be re-benchmarked first. If concurrent writes or remote consumers appear, move the serving layer to PostgreSQL before adding orchestration complexity to SQLite.
