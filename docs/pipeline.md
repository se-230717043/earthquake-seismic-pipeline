# Pipeline — Earthquake & Seismic Activity Tracking Pipeline

## 1. The Graph

- **Step 1 (`src/ingest.py`):** Fetches incremental USGS earthquake events (`last_success - 2h` to `--run-time`) and coordinate-matched Open-Meteo elevations into `data/raw/`. Rebuildable from APIs within a 168h catch-up window or from landed raw JSON.
- **Step 2 (`src/load.py`):** Loads `data/raw/earthquake/*.json` and `data/raw/elevation/*.json` into `data/earthquake.db` (`elevation_locations`, `earthquake_events`, `quarantine`) using guarded upserts. Fully rebuildable via `--skip-ingest`.
- **Step 3 (`src/clean.py`):** Deterministically rebuilds `elevation_locations_clean`, `earthquake_events_clean`, and `quarantine_clean` from M2 raw tables on every run.
- **Step 4 (`src/build_serving.py`):** Transactionally rebuilds `dim_date`, `dim_location`, and `fact_earthquake_event` from cleaned tables; rollback preserves the prior star.
- **Step 5 (`src/validate_serving.py`):** Reconciles the star to eligible core events, checks exact-once membership, dimensions, global/location/date additive parts, and Q1-Q3 core/serving result equivalence; exits non-zero on any `STOP`.
- **Step 6 (`src/validate.py`):** Runs M3-M5 data quality, `--run-time` freshness, and snapshot volume checks; exits non-zero on any `STOP`.
- **Out-of-band Monitor (`src/monitor.py --now <UTC>`):** Reads `data/pipeline_log.db` and `data/earthquake.db` read-only (`mode=ro`) on a separate schedule and exits non-zero on any `ALARM`.

- ## 2. Design Decisions

| Decision | Our choice | Why |
| :--- | :--- | :--- |
| **Orchestration** | Separate `subprocess.run()` per step with `data/pipeline.lock` | Isolates crashes, enforces per-step timeouts (exit code `124`), stops on first non-zero exit code, and prevents concurrent runs (exit code `75`). |
| **Ingestion** | Incremental self-healing window (`last_success - 2h` to `--run-time`) | Recovers automatically after missed runs without duplicating raw files or losing late-arriving USGS events. |
| **Overlap** | `2 hours` (`OVERLAP_HOURS = 2`) | Empirical arrival delay between USGS event origin time and API availability is under 45 minutes; 2 hours safely absorbs late entries and magnitude revisions. |
| **Loading** | Full scan of `data/raw/` with guarded SQLite upserts (`~0.8s` for 4 files) | Simple, deterministic, and fast at current scale (<10k events). Would switch to a transactional file manifest above ~100k events. |
| **Version rule** | `retrieved_at` UTC file timestamp (`WHERE excluded.retrieved_at > table.retrieved_at`) | Re-loading an older raw snapshot during backfill cannot overwrite a newer version of the same location or event. |
| **Cleaning** | Deterministic full rebuild of `_clean` tables on every run | Ensures quality flags (`magnitude_flag`, `elevation_flag`) never depend on scheduler batch boundaries. |
| **Pipeline clock** | `--run-time <ISO-8601 UTC>` passed to every step | Guarantees reproducible decisions across runs; `datetime.now()` is restricted strictly to `started_at` and `finished_at` log timestamps. |

### How Late Our Data Arrives

| Source / Entity | Typical Delay (`retrieved_at - event_time`) | Observed Max Delay | Chosen Overlap |
| :--- | :--- | :--- | :--- |
| USGS Global M2.5+ Feed (`earthquake_events`) | 12-35 minutes | 44 minutes | `2 hours` (`OVERLAP_HOURS = 2`) |
| Open-Meteo Elevation API (`elevation_locations`) | Synchronous with event coordinates | < 5 seconds | Derived per batch |

### The Source's Memory

- **USGS FDSN Event API (`query`):** Supports historical queries beyond 30 days, capping single responses at `20,000` events. To protect rate limits and timeouts, `src/ingest.py` bounds each catch-up window to `MAX_CATCHUP_HOURS = 168` (7 days) and emits a `[WARN]` if an outage exceeds 168 hours.
- **Open-Meteo Elevation API:** Stateless coordinate lookup batched at 100 coordinates per request with a 2-second pause.

- ## 3. Operations

- **Run full pipeline by hand:** `python src/run_pipeline.py`
- **Deterministic rebuild / backfill (no network):** `python src/run_pipeline.py --skip-ingest --run-time 2026-11-15T16:16:20Z`
- **Reproduce M6 physical measurements:** `python src/measure.py`
- **Run external health check:** `python src/monitor.py`
- **Exit codes:** `0` success, `1` validation STOP / step or monitor failure, `75` already running (`data/pipeline.lock`), `124` step timeout.
- **Logs & state:** `data/pipeline_log.db` (`pipeline_run` table) and `logs/pipeline.log` (both gitignored).

### M6 final-audit evidence

- The current local `data/pipeline_log.db` passes `PRAGMA quick_check`, contains the M6 serving build step, and has three successful M6 rebuild runs.
- It contains no M5-only successful run rows. The M5 outputs below are retained documentary evidence from that milestone, not rows claimed to remain in the current log database.
- The committed scheduler XML remains available, but Task Scheduler runtime state could not be queried from the final audit environment and must be checked on the submission machine.

## 4. Evidence

### The Schedule

- **Machine:** Windows 11 local workstation (`C:\Users\aysim\Desktop\earthquake-seismic-pipeline`, Python 3.13.14).
- **Interval:** Hourly (`SC HOURLY /MO 1`) via Windows Task Scheduler (`EarthquakeSeismicPipeline`).
- **Committed schedule file:** `ops/task_scheduler.xml`.
- **Deployment note:** Activated on submission day (`2026-11-29`) and left running continuously to accumulate multi-day history for M6-M7.

### The Run Log

Query: `SELECT run_id, run_time, step, exit_code, detail FROM pipeline_run ORDER BY started_at ASC;`

- `b263cf62 | 2026-11-29T16:00:54Z | src/ingest.py   | 0 | USGS: 374 records -> ...\20261129T160054Z.json`
- `b263cf62 | 2026-11-29T16:00:54Z | src/load.py     | 0 | events processed: 1874; quarantined: 0`
- `b263cf62 | 2026-11-29T16:00:54Z | src/clean.py    | 0 | earthquake_events_clean: 1978 unique events (raw snapshots: 2074)`
- `b263cf62 | 2026-11-29T16:00:54Z | src/validate.py | 0 | All validation checks passed`

- ### Missed Runs & Recovery Demonstration

1. **Gap recovery during ingestion:** Between the preserved M4 snapshot (`2026-11-15T16:16:20Z`) and `2026-11-29T16:00:54Z` (`335.7h`), `src/ingest.py` clamped the outage to `168h`, fetched `374` events (`2026-11-22T16:00:54Z` to `2026-11-29T16:00:54Z`), and grew distinct cleaned events from `1,604` to `1,978`.
2. **External missed-slot detection:** `python src/monitor.py --now 2026-11-29T20:00Z` exited `1` and raised `ALARM last_success` (`3.98h ago > 2.0h`) and `ALARM completeness` (`3 expected hourly slot(s) missing runs`).

### Failure Drills

1. **Credential / API failure (`SIMULATE_INGEST_FAIL=1`):** `src/ingest.py` exited `1`; runner stopped immediately (`run_id=f9ff31e1`, `exit_code=1`) with no downstream steps executed.
2. **Step failure (`SIMULATE_CLEAN_FAIL=1`):** `src/load.py` succeeded (`0`), `src/clean.py` exited `1`; runner stopped (`run_id=3cc40e19`, `exit_code=1`) before `validate.py`.
3. **Step timeout (`STEP_TIMEOUTS["src/clean.py"] = 0`):** Logged `exit_code=124` (`run_id=65f6956e`) and terminated the run.
4. **Two runs at once (`data/pipeline.lock` present):** Second instance exited `75` immediately without running any step.
5. **Missed runs (`monitor.py --now 2026-11-29T20:00Z`):** Raised `ALARM last_success` and `ALARM completeness`, exiting `1`.
6. **Old file re-loaded (guarded upsert):** Re-inserting `retrieved_at='20200101T000000Z'` (`elevation=-999.0`) over `(13.0, '20261024T151341Z')` preserved the newer row `(13.0, '20261024T151341Z')`.

### monitor.py Output on Tag Day

- `PASS last_success: latest full success at 2026-11-29T16:00:54Z (0.01h ago <= 2.0h)`
- `PASS gaps: no gaps > 2.0h in runs since 2026-11-22T16:01:38Z`
- `PASS completeness: all expected hourly slots since 2026-11-29T16:00:00Z have successful runs`
- `PASS freshness: latest earthquake event at 2026-11-29T15:41:25Z (0.34h old <= 6.0h)`

## 5. What Can Still Go Wrong

- **Upstream USGS catalog delays beyond 2 hours:** Retroactive catalog insertions arriving more than `OVERLAP_HOURS = 2` late would require a manual catch-up backfill.
- **Host laptop sleep or shutdown:** Windows Task Scheduler skips slots while powered off; outages longer than `168h` require multi-window backfilling.
- **External SQLite write locks:** Concurrent manual writes to `data/earthquake.db` during `load.py` can raise a SQLite lock error (logged with non-zero exit code).
