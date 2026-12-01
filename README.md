# TraceLayer — intelligent data-quality & pipeline-diagnosis platform (MVP)

> **Detect the issue. Trace the cause. Protect the data.**

TraceLayer runs a *registered* data pipeline in a controlled subprocess, receives **live per-stage telemetry** from a small SDK that
the pipeline calls, evaluates **data health** and **pipeline health** with two independent deterministic rule engines (active from
run 1) plus two independent **Isolation Forest** models (active once enough history exists), explains problems with
**evidence, severity and a recommendation**, and tracks them as **incidents**. A Streamlit dashboard shows everything; all of its
data comes from the FastAPI backend.

This repository was built and tested against two real inputs: `OlistLivePipeline.zip` (a 6-stage Streamlit batch pipeline) and the
Olist CSV archive (9 files, up to 1 M rows). See [`docs/INPUT_INSPECTION_REPORT.md`](docs/INPUT_INSPECTION_REPORT.md).
What works, what was measured and what does not work yet is stated honestly in [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md).
Design decisions: [`docs/DECISIONS.md`](docs/DECISIONS.md).

---

## Contents
1. [Quick start](#1-quick-start) · 2. [Using it: registering, binding, running](#2-using-it) · 3. [Triggering and finding every fault](#3-triggering-each-fault-and-where-to-see-it)
4. [Architecture](#4-architecture) · 5. [Metric definitions](#5-metric-definitions) · 6. [Rules & diagnosis](#6-deterministic-rules-diagnosis-incidents)
7. [Machine learning](#7-machine-learning) · 8. [Using the SDK in your own pipeline](#8-using-the-sdk-in-your-own-pipeline) · 9. [Configuration](#9-configuration)
10. [Tests](#10-tests) · 11. [**Security limits of running uploaded code**](#11-security--read-this-before-uploading-code) · 12. [Troubleshooting](#12-troubleshooting) · 13. [Repository map](#13-repository-map)

---

## 1. Quick start

Requirements: **Python 3.11+** (tested on 3.12 and 3.13, Linux), about 1 GB of free disk for the real pipeline ZIP.

### One command (recommended)
| OS | Do this in the project folder |
|---|---|
| **Windows** | double-click **`start_windows.bat`** (first run creates `.venv` and installs everything) |
| **Linux / macOS** | `./start.sh` |
| any, with your own venv | `pip install -r requirements.txt` then `python run.py` |

`run.py` checks Python and the packages, starts the API, waits until it is healthy, starts the dashboard pointed at it, and opens
<http://localhost:8501>. **Ctrl+C** (or closing the window) stops both. It works from any current directory.
Logs: `storage/logs/api.log`, `storage/logs/dashboard.log`. Options: `--no-browser`, `--api-only`.

### First demo (2 minutes, all in the browser)
1. **Pipeline Registration** → upload `OlistLivePipeline.zip` → *Register* (6 stages are discovered).
2. **Dataset Registration** → tab *Upload a ZIP of CSVs* → upload the Olist archive → *Register all CSVs* (9 datasets).
3. **Run Pipeline** → pick `olist_orders_dataset.csv`, scenario *Healthy run* → **Start run**. You are taken to **Live Monitoring**
   and watch the six stages report (set *Pipeline parameters → Delay per batch* to 0.3 s to slow it down).
4. **Run Pipeline → Run all scenarios**: a healthy baseline plus every fault, one after another (~1 min). Then open **Incident Management**.
5. For ML, build some history first: `python scripts/seed_history.py --pipeline-id 1 --runs 60 --fault-ratio 0.15` (≈3 min) → **Anomaly Detection**.

### Manual start (two terminals)
```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000      # from the project folder
python -m streamlit run dashboard/app.py
```
Configuration is optional: `cp .env.example .env` (Windows: `copy .env.example .env`) and edit. API docs: <http://127.0.0.1:8000/docs>.

**Scripted demo** (no browser): `python scripts/run_sample_demo.py --pipeline-zip OlistLivePipeline.zip --datasets-zip archive.zip`.

## 2. Using it

TraceLayer deliberately has **two independent registrations** and binds them at run time.

1. **Pipeline Registration** (dashboard page, or `POST /pipelines/register-upload`): upload the pipeline ZIP. TraceLayer validates it
   *without executing anything* (zip-slip, symlinks, size/entry/ratio limits), extracts it (skipping `.venv`, `__pycache__`, `.git`),
   discovers the entry point and **stages** by static analysis (AST), reads dependency declarations (**inspected, never installed**), and
   builds reference profiles from the pipeline's bundled data. If stages cannot be discovered you must supply them
   (`stages` form field: `[{"name":"Load","sequence":1,"role":"extract"}, …]`). `POST /pipelines/inspect-upload` shows all this without registering.
   For a Streamlit/UI entry point (like the Olist pipeline) TraceLayer adds a **headless instrumented adapter**; your original files are untouched.
2. **Dataset Registration** (`POST /datasets` for one CSV, `POST /datasets/upload-zip` for an archive): the CSV is validated
   (empty/binary/oversize/wrong extension rejected), encoding and delimiter are detected, and a profile is stored.
3. **Run Pipeline**: pick pipeline + dataset (+ optional fault mode, timeout, parameters). The manager sets
   `TRACELAYER_DATASET_PATH` (and run id, ingest token, API URL, …) in the worker's environment, starts it in a **separate process**
   and returns immediately (HTTP 202). Only one run per pipeline may be active (a second start → **409**).
4. **Live Monitoring** auto-refreshes every 2 s: stage status/durations/rows, event feed (source `api` or `spool`), stdout/stderr, incidents.
5. **Data Health**, **Pipeline Health**, **Anomaly Detection**, **Incident Management**, **Run History**, **Scheduling** (APScheduler; interval or cron, UTC), **How it works**.

The dashboard (13 pages, grouped Monitor / Operate / Diagnose / Set up) keeps the *active pipeline* and the *selected run* while you move between pages, shows times in your browser's time zone, turns API problems into a clear message with a Retry button, and reads everything through the API (`dashboard/api_client.py`, short 3-second cache that is cleared after every action).

A pipeline reads its input with `os.environ["TRACELAYER_DATASET_PATH"]`. The path points to the managed copy `storage/datasets/<id>/original.csv`;
the original filename is available as `TRACELAYER_DATASET_FILENAME`. Run parameters `{"batch_size": 500}` become `TRACELAYER_PARAM_BATCH_SIZE`.

## 3. Triggering each fault and where to see it

Faults are injected **inside the monitored process, in memory** (the managed CSV is never modified), through run parameters
`fault_mode` / `fault_params` (dashboard: *Run Pipeline → Controlled fault mode*). They exercise real detection paths; nothing is faked after the fact.

| Fault (`fault_mode`) | What happens | Typical dataset | Where to look | Expected result (verified) |
|---|---|---|---|---|
| `healthy` | nothing | any | Run History | no rule findings, no incidents (all 9 datasets) |
| `missing_data` | blanks ~30 % of two columns at stage 1 | orders | Data Health → findings; Incident Mgmt | `DATA_MISSING_RISE` @ Ingestion, incident *missing_data* (medium) |
| `duplicates` | duplicates rows at stage 1 (`fraction`) | orders | Data Health | `DATA_DUPLICATE_RISE` @ Ingestion (+ row-growth correlation raises severity) |
| `schema_break` | drops a required column at stage 1 | customers | Data Health | `DATA_REQUIRED_COLUMN_MISSING`, incident *schema_break* (critical), evidence names `customer_id` |
| `invalid_values` | values violating the dataset's configured constraint | geolocation (lat/lng range), order_items (price ≥ 0) | Data Health → invalid by rule | `DATA_INVALID_VALUES` @ Ingestion, columns named |
| `row_reduction` | silently drops `fraction` of rows at stage 2 | orders | Pipeline Health | `PIPE_ROW_REDUCTION` @ **Validation** (judged by *that stage's* expectation, 0 %) |
| `slow_stage` | sleeps `delay_seconds` in stage 3 | orders (needs ≥3 healthy runs of the same dataset for a duration baseline) | Pipeline Health, duration charts | `PIPE_DURATION_REGRESSION` @ Profiling |
| `stage_exception` | raises in stage 4 | orders | Live Monitoring, Incident Mgmt | stage `failed`, run `failed`, `PIPE_STAGE_FAILED` (critical) with error type/message/traceback |
| `timeout` | stalls stage 3; set a short timeout (e.g. 5 s) | sellers | Run History, Incident Mgmt | run `timed_out`, process group killed, stage 3 `timed_out`, later stages `not_reported`, critical incident |
| `event_api_unavailable` | telemetry endpoint "down" for `outage_seconds` | sellers | Live Monitoring → event feed | all events `source=spool`, delivered after exit, durations not inflated |

Without the UI:
```bash
curl -X POST localhost:8000/pipelines/1/run -H 'content-type: application/json' \
  -d '{"dataset_id":"<id>","fault_mode":"row_reduction","fault_params":{"fraction":0.4}}'
curl localhost:8000/incidents?run_id=<run_id>          # evidence, probable cause, recommendation
curl localhost:8000/runs/<run_id>/health               # per-stage metrics + rule findings (data & pipeline)
curl localhost:8000/runs/<run_id>/events               # raw telemetry events with source (api/spool)
```
You can also fault a *real* problem: upload your own CSV with missing values/duplicates/missing columns and run the pipeline on it.

## 4. Architecture

```
 Streamlit dashboard ──HTTP──▶ FastAPI ─────────────────────────────────────────────────────────────┐
 (reads only via API)           │  routers: pipelines · datasets · runs · monitoring · incidents · schedules
                                │
   Registration service ◀───────┤                      ┌── Data Health Engine (rules, baseline-relative)
   Dataset service              │   event ingestion ──▶├── Pipeline Health Engine (rules, per-stage expectations)
   Execution manager ───spawn──▶│   (idempotent,       ├── Anomaly service (2 × Isolation Forest, per scope)
   Scheduler (APScheduler)      │    token-checked)    └── Diagnosis service ──▶ Incident service (lifecycle)
                                │                                 │
                                ▼                                 ▼
                     SQLite (SQLAlchemy)                 storage/ (projects, datasets, runs/, models/)

 worker process:  app/workers/run_pipeline.py ──runpy──▶ pipeline entry ──uses──▶ tracelayer_sdk
                  (stdlib only; stdout/stderr → files)                     │ POST /monitoring/events  (retry → spool file → drained after exit)
```
* **Execution manager** (`app/services/execution_manager.py`): subprocess with an argument array (never a shell), allow-listed environment
  (secrets of the API process are *not* inherited), own session/process group, stdout/stderr captured to files, pid / exit code / timestamps stored,
  timeout → kill whole process group, `stop` endpoint, per-pipeline run lock, orphaned `running` rows reconciled on API restart,
  and a **finaliser that records failures even when no event ever arrives** (e.g. crash before the SDK starts → `failed` + stderr traceback + critical incident).
* **SDK** (`tracelayer_sdk/`): `TraceLayerMonitor.from_env()`; `with monitor.stage(name, seq, role) as s: s.input(df); …; s.output(df)` emits a *start* and an *end/failed* event
  (aggregates only — never raw rows), computes quality metrics + schema at stage boundaries, re-raises exceptions, retries with back-off, and — after repeated failure —
  switches to a circuit-breaker that spools events to `events_spool.jsonl` without slowing the pipeline; the manager drains the spool after the process exits.
* **Events** carry ids `{run_id}:{seq}:start|end`; `monitoring_events.event_id` is unique so replays are no-ops; every event must carry the run's secret ingest
  token (only a SHA-256 is stored) and an id that starts with its own run id. Evaluation runs *after* the telemetry transaction commits, so a rule bug can never lose telemetry.
* **Storage**: `storage/pipelines/<id>/project`, `datasets/<id>/original.csv + profile.json`, `runs/<run_id>/{run_config.json, stdout.log, stderr.log, events_spool.jsonl, output/}`, `models/<type>/<pipeline>/<scope>/vN.joblib`, SQLite in `storage/tracelayer.db`.
* **Tables**: pipelines, datasets, pipeline_runs, stage_runs, monitoring_events, stage_quality_metrics, pipeline_health_metrics, anomaly_results, rule_results, ml_models, incidents, incident_status_history, pipeline_schedules.

## 5. Metric definitions
(Also returned by `GET /runs/{id}/health` as `metric_definitions`; unavailable metrics are `null` / shown as **N/A**, never invented.)

| Metric | Definition |
|---|---|
| missing % | missing cells ÷ (rows × columns) × 100 |
| duplicate % | fully duplicated rows (after the first occurrence) ÷ rows × 100 |
| invalid % | rows violating **at least one** configured constraint ÷ rows × 100 (constraints: `min`, `max`, `range`, `in_set`, `not_null`; a constraint on an absent column is *skipped and reported*, not counted) |
| throughput (rows/s) | (input rows, else output rows) ÷ stage duration |
| record change % | (output − input) ÷ input × 100 |
| schema change count | added + removed + type-family-changed columns vs. the reference schema |

## 6. Deterministic rules, diagnosis, incidents
Rules need **no history** and are therefore active on run 1. Data rules compare with a baseline: *reference* = the pipeline's bundled-data profile for this file
at the first stage, the previous stage afterwards, with run history as fallback. Missing/duplicate comparisons are suppressed (and the suppression is recorded in the evidence) when the column set changed, so a schema break is not misreported as a duplicate spike.

| Rule | Fires when |
|---|---|
| `DATA_EMPTY_INPUT`, `DATA_REQUIRED_COLUMN_MISSING`, `DATA_SCHEMA_CHANGE` | no rows; required column absent; added/removed/retyped columns |
| `DATA_MISSING_RISE/ABSOLUTE`, `DATA_DUPLICATE_RISE/ABSOLUTE` | + `thr_*` percentage points above baseline / above an absolute ceiling |
| `DATA_INVALID_VALUES` | invalid % > 0 (severity by share) |
| `DATA_ROW_COUNT_LOW` | rows below tolerance of the baseline row count |
| `PIPE_STAGE_FAILED`, `PIPE_STAGE_TIMEOUT` | stage failed / run timed out inside the stage |
| `PIPE_ROW_REDUCTION`, `PIPE_ROW_GROWTH` | output vs input beyond the **stage's own** `max_row_reduction_pct` / `max_row_growth_pct` (editable on *Pipeline Details*) |
| `PIPE_DURATION_ABS`, `PIPE_DURATION_REGRESSION` | above the stage's max seconds / > factor × historical median (needs ≥ `thr_history_min_obs` earlier runs on the same stage+file) |
| `PIPE_RETRY` | SDK reported retries |

**Diagnosis** is deterministic and hedged: wording says "probable", every incident stores the evidence it is built from (values, thresholds, baselines, stage, dataset, fault mode if any, ML scores), a recommendation, and a severity
(max of findings; +1 level when a data finding and a pipeline finding on the same stage corroborate each other; failure/timeout/empty/required-column-missing are critical; ML-only anomalies are *low*).
Incidents are de-duplicated per (run, stage, type) and move through `open → acknowledged → resolved / ignored` (reopen allowed) with a history table and optional note.

## 7. Machine learning
Two **separate** `IsolationForest` families (`app/ml/`), both persisted with `joblib` and versioned in table `ml_models`:
* **Data model** features: `row_count, column_count, missing %, duplicate %, invalid %, schema_change_count`.
* **Pipeline model** features: `duration, throughput, input_rows, output_rows, error_count, retry_count` **plus one derived feature `row_ratio = output/input`** (scale-free; added after measurement showed the raw columns could not see a 40 % reduction — see *ML evaluation*).
* Counts and durations are `log1p`-transformed; no scaler (Isolation Forest is scale-invariant). Missing feature values are median-imputed and reported (`imputed`).
* **Scopes**: a fine scope `stage|dataset file` and a coarse scope `stage`; the fine one is used when it has enough history.
* **Cold start**: a scope is *not trained* (shown as such in **Anomaly Detection** and `GET /ml/status`) until it has `TRACELAYER_ML_MIN_TRAIN_SAMPLES` (20) successful observations; **no score is produced or faked before that**. Rules keep working.
* Auto-train when a scope reaches the minimum, retrain every 12 new observations (or `POST /ml/train?pipeline_id=…` / `scripts/train_models.py`). Default training set: all successful stage observations of successful runs (`TRACELAYER_ML_TRAIN_HEALTHY_ONLY=true` restricts it to fault-free runs).
* **Scores are not probabilities.** `anomaly_score` is sklearn's raw `score_samples` (lower = more unusual relative to the training observations) and `decision_value < 0` means "flagged". They are never presented as "x % likely". An ML-only flag creates a **low-severity** "investigate" incident; it never overrides a rule.
* Persisted per observation: model type, version, scope, score, decision value, flag, feature values.

### ML evaluation (what was actually measured)
`scripts/evaluate_ml.py` — 91 real runs on the Olist pipeline (63 healthy + 28 injected faults), 5-fold split **by run**, per-stage models, contamination 0.05:

| | result |
|---|---|
| false-positive rate on held-out healthy stage observations | **0.9 %** (7 / 756 model decisions); 0 / 378 healthy stage observations flagged by *both* models |
| recall at the stage where the fault was injected | `slow_stage` 4/4 · `row_reduction` 5/9 · `missing_data` 2/3 · `schema_break` 1/3 · `duplicates` 0/4 · `invalid_values` 0/5 |

Read this honestly: **sample sizes per fault are 3–9**, so these are indications, not estimates. The rules catch all of those faults on every run; the ML layer is a *complementary* signal for
"unusual but not rule-breaking" behaviour and is **weak on small data-quality shifts** (an Isolation Forest only sees deviations from the history it was trained on; raising contamination to 0.15
catches all injected data faults but costs 5.6 % false positives). Contamination was set to 0.05 as the compromise; change it with `TRACELAYER_ML_CONTAMINATION`.

## 8. Using the SDK in your own pipeline
```python
import os, pandas as pd
from tracelayer_sdk import TraceLayerMonitor

monitor = TraceLayerMonitor.from_env()               # reads TRACELAYER_* variables set by the execution manager; no-op-safe outside TraceLayer
df = pd.read_csv(os.environ["TRACELAYER_DATASET_PATH"])

with monitor.stage("Clean", 1, role="transform") as s:
    s.input(df)
    df = df.dropna()
    s.output(df)                                      # quality metrics + schema are computed from the frame (aggregates only)
    s.metric("rows_dropped_pct", 12.5)                # optional numeric custom metrics
monitor.close()                                       # flushes any spooled events
```
`@monitor.monitor_stage("Name", seq)` decorates a function that takes/returns a DataFrame. Exceptions inside a stage are reported (type, message, truncated traceback) and **re-raised**.
Register such a pipeline with `stages=[{"name":"Clean","sequence":1,"role":"transform"}]` if the AST discovery cannot find your stage names.

## 9. Configuration
All settings are environment variables prefixed `TRACELAYER_`, loaded from the process environment and an optional `.env` file; the full list with defaults is in [`.env.example`](.env.example). The ones you will most likely touch:
`TRACELAYER_STORAGE_DIR`, `TRACELAYER_API_URL` (must be reachable *from the pipeline process*), `TRACELAYER_RUN_TIMEOUT_SECONDS`, `TRACELAYER_WORKER_MEMORY_LIMIT_MB`, `TRACELAYER_ML_*`, `TRACELAYER_THR_*`.

## 10. Tests
```bash
pip install -r requirements-dev.txt
pytest -q                          # everything (≈ 3 min; includes the real-pipeline and dashboard e2e tests)
pytest -q tests/unit tests/integration   # fast part (≈ 30 s)
pytest -q -m e2e                   # real ZIP + real CSVs only
```
Last full run: **120 passed** on Python 3.13 (183 s) and **120 passed** on a clean Python 3.12 venv built from `requirements-dev.txt` (175 s) — 34 unit, 51 integration, 35 end-to-end.
Layout: `tests/unit` (security, metrics, faults, ML) · `tests/integration` (registration validation, telemetry/idempotency/auth/rules/incidents/cold start with an in-process API; execution manager with real subprocesses on tiny fixture pipelines: success, non-zero exit, crash before SDK, timeout, stop, overlap, env allow-list, schedules) · `tests/e2e` (the **real** Olist ZIP + CSV archive through a real uvicorn server: registration, live progressive telemetry, 8 healthy-dataset false-positive checks, and the fault scenarios missing values, duplicates, missing required column, invalid values, row reduction, slow stage, stage exception, timeout, event delivery failure, plus ML cold start → training → persisted scores, and **every dashboard page** rendered through the real app shell against the live API, plus the offline screen).
The e2e tests look for the real files in `$TRACELAYER_TEST_PIPELINE_ZIP` / `$TRACELAYER_TEST_DATASETS_ZIP`, then `tests/fixtures/`, then `/mnt/user-data/uploads/`; they are **skipped** (not faked) if missing — copy your two files into `tests/fixtures/` to run them.
The dashboard is additionally checked in a real headless Chromium (Playwright, not part of `pytest`): every page screenshotted without errors, a run started from the UI and followed live until all 6 stages finished, incident actions, and the *Run all scenarios* demo suite (12 runs, all faults detected at the right stage).

## 11. Security — read this before uploading code

**TraceLayer executes the Python code you upload.** The execution manager gives *process separation, resource/time bounding and an allow-listed environment — it is not a sandbox.*
A malicious or buggy pipeline runs with the **same OS user, filesystem and network access as the API process**.

What is in place:
* ZIP validation before extraction: zip-slip / absolute paths, symlinks, entry-count, total-size and compression-ratio (zip-bomb) limits; `.venv`, `__pycache__`, `.git` never extracted; entry point must resolve inside the project directory.
* Dependencies are **read, never installed** from an upload (no `pip install` of untrusted requirements). Missing/mismatched dependencies are listed as warnings.
* `subprocess` with an argument array (no shell), own session/process group (timeouts kill the whole tree), working directory inside the run directory, **allow-listed environment** (API secrets/tokens in your shell are not inherited — covered by a test), optional `RLIMIT_AS` memory cap, upload size limits, safe filenames, parameter-name validation.
* Telemetry is authenticated per run (random token, only its hash stored) and must carry matching run/pipeline ids; events contain aggregates, **never raw rows**.

What is **not** in place (do not rely on TraceLayer for these): isolation from the host filesystem (the pipeline can read/write anything the OS user can), network egress control (it can call any host), CPU limits, protection against fork bombs / disk filling, multi-tenant isolation, authentication/authorisation on the TraceLayer API and dashboard (it is meant to be bound to `127.0.0.1`; there are no user accounts), TLS, log redaction beyond the SDK's own truncation.
**Only register pipelines you trust, or run TraceLayer inside a container/VM with no sensitive mounts, a non-root user, a read-only code mount and restricted egress.** A hardened deployment would add a container/gVisor/Firecracker runner behind the same `execution_manager` interface, API auth, and a reverse proxy with TLS.

## 12. Troubleshooting
| Symptom | Likely cause / fix |
|---|---|
| Dashboard shows *TraceLayer API is offline* | start with `python run.py` (or the start script). If you start the API yourself, run it **from the project folder** and make sure `TRACELAYER_API_URL` matches its address |
| `run.py` says *Port 8000 is used by another program* | set `TRACELAYER_API_PORT` and `TRACELAYER_API_URL` in `.env` (and/or `TRACELAYER_DASHBOARD_PORT`) |
| Settings in `.env` seem ignored / strange paths | fixed in this version: inline `# comments` are stripped and relative paths are resolved against the project folder. Values in your shell environment take precedence over `.env` |
| Upload of a big ZIP fails in the browser | the dashboard allows 1 GB (`.streamlit/config.toml`); the API limits are `TRACELAYER_MAX_ZIP_UPLOAD_MB` / `TRACELAYER_MAX_CSV_UPLOAD_MB` |
| Run finishes `success` but shows few/no stages, `telemetry_gap` in the summary | the pipeline could not reach the API (`TRACELAYER_API_URL` wrong from the pipeline's viewpoint) – events are spooled and drained after exit; check *Live Monitoring → event feed* and `stderr.log` |
| Registration returns 422 "No stage declarations could be discovered" | supply `stages` explicitly (see §2) |
| 409 on start | a run of this pipeline is already active; wait or press *Stop current run* |
| Registration of the big ZIP takes seconds | it is extracting ~126 MB and profiling reference data; normal |
| `slow_stage` shows no finding | needs ≥ `THR_HISTORY_MIN_OBS` earlier runs of the same stage+dataset, or the stage's `max_duration_seconds`; run the healthy dataset 3× first |
| No ML results | cold start: fewer than 20 observations for the scope — run `scripts/seed_history.py --pipeline-id 1 --runs 60 --fault-ratio 0.15` then `scripts/train_models.py` |
| `database is locked` | SQLite WAL is enabled; avoid pointing two API instances at one DB |

## 13. Repository map
```
app/            FastAPI backend: api/routers · core (config, security, logging) · db (SQLAlchemy models) · schemas (Pydantic) ·
                services (registration, datasets, execution, events, engines, anomaly, diagnosis, incidents, scheduler, read models) ·
                ml (features, models, registry) · workers/run_pipeline.py (subprocess wrapper) · adapters (Olist headless adapter + expectations)
tracelayer_sdk/ monitoring SDK used *inside* pipelines (stdlib + pandas/numpy)
dashboard/      Streamlit app: app.py (shell + navigation), views/ (13 pages), components/ui.py (design system), api_client.py, assets/
scripts/        init_db · seed_history · train_models · evaluate_ml · run_sample_demo
run.py          one-command launcher (API + dashboard) · start_windows.bat · start.sh · .streamlit/config.toml (theme, upload size)
tests/          unit · integration · e2e (+ conftest with live-server fixtures)
docs/           INPUT_INSPECTION_REPORT.md · DECISIONS.md
```
