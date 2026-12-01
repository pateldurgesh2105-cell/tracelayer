# Implementation status

Legend: ✅ implemented **and exercised by an automated test or a recorded real run** · 🟡 implemented, only partly verified · ⛔ not implemented / out of MVP scope.
"Verified" means *I ran it*; the evidence column names the test or script. Nothing below is claimed without one.

## Phases (spec §14)

| # | Phase | Status | Evidence |
|---|---|---|---|
| 1 | Input inspection | ✅ | `docs/INPUT_INSPECTION_REPORT.md` (written from the real files) |
| 2 | Foundation (config, DB models, logging, security helpers) | ✅ | `tests/unit/test_security.py`, API boots in every integration run |
| 3 | Pipeline registration (ZIP) | ✅ | `tests/integration/test_api_registration.py`, e2e real ZIP (6 stages discovered, `.venv` of 11,235 entries skipped) |
| 4 | Dataset registration (CSV, CSV-ZIP) | ✅ | same file; e2e registers all 9 real CSVs |
| 5 | Execution manager | ✅ | `tests/integration/test_execution.py` (success, non-zero exit, crash before SDK, timeout + process dead, stop, overlap → 409, env allow-list, scheduler fires) |
| 6 | Monitoring SDK + event API | ✅ | `tests/integration/test_events_and_incidents.py` (token, idempotent replay, validation, out-of-order), e2e live progressive telemetry (12 events/run) |
| 7 | Data Health + Pipeline Health engines | ✅ | rule tests + e2e: 8 healthy datasets → 0 findings; each fault → expected rule at the expected stage |
| 8 | Isolation Forest models, cold start, persistence | ✅/🟡 | `tests/unit/test_ml.py`, e2e cold start → train → persisted scores; effectiveness measured with `scripts/evaluate_ml.py` (see below: **limited**) |
| 9 | Diagnosis + incident lifecycle | ✅ | lifecycle/dedupe/evidence tests; incidents in every e2e fault test |
| 10 | Streamlit dashboard (13 pages) | ✅ | `tests/e2e/test_dashboard.py` (all pages via the real app shell against a live API with the real data + offline screen); real-browser checks with Playwright: screenshots of every page, run started from the UI and followed live, incident actions, demo suite |
| 11 | Scheduling | ✅ | `test_scheduler_actually_fires_runs`, cron/interval validation tests |
| 12 | Docs, scripts, final verification | ✅ | README, this file, `docs/DECISIONS.md`, demo script run end-to-end |

## Acceptance criteria (spec §15)

| Criterion | Met? | Evidence |
|---|---|---|
| Upload the **actual** pipeline ZIP and CSV archive and register both | ✅ | `test_real_pipeline_registered_*`, `test_real_csvs_registered` |
| Select a dataset and TraceLayer runs the **actual** pipeline | ✅ | `test_healthy_run_all_six_stages_report_live_telemetry` (orders, 99,441 rows) |
| Every stage sends telemetry, live | ✅ | same test: 6 stages × start/end, `len(events)==12`, stage completion observed progressively while the run was in progress |
| Faults detected **during** execution (not injected into the DB) | ✅ | e2e fault tests; faults are applied in the pipeline process, rules fire from live events |
| Incidents have evidence, severity, recommendation | ✅ | asserted in e2e + integration tests |
| Dashboard shows real results | ✅ | dashboard e2e tests + real-browser screenshots of every page with real runs |
| Failures recorded even without events | ✅ | `test_nonzero_exit_without_any_event…`, `test_crash_before_sdk…`, `test_timeout…` |
| No overlapping runs | ✅ | `test_no_overlapping_runs_and_stop` |
| Two independent ML models, cold start, persisted, not probabilities | ✅ | unit + e2e |

## Test results (last full run)
`pytest -q` → **120 passed** on Python 3.13 and on a clean Python 3.12 venv (34 unit · 51 integration · 35 e2e). e2e uses the real files; skipped automatically if they are absent.

## Fixes in the final-product pass
* **`.env` parsing bug (caused "API problems")**: copying `.env.example` to `.env`, as the README said, put the inline comments into the values. The storage path became garbage, `TRACELAYER_API_URL` broke, and the event-token flag flipped to false. The loader now strips inline comments, honours quotes and `export`, and resolves relative paths against the project folder. `.env.example` was regenerated from the code defaults and is guarded by `tests/unit/test_config.py`.
* **One-command start** (`run.py`, `start_windows.bat`, `start.sh`): it starts the API from the right folder, waits for it to be healthy, starts the dashboard pointed at it, and stops both on Ctrl+C, SIGTERM or window close.
* **Windows worker environment**: `WINDIR`, `APPDATA`, `NUMBER_OF_PROCESSORS` and similar variables are added to the allow-list. Windows itself is still not run here.
* **Dashboard rebuilt**:
  * branded, grouped navigation and an API status indicator;
  * shared pipeline and run selection across pages;
  * status pills, KPI cards and a stage-flow view;
  * readable incident evidence and local-time timestamps;
  * guided empty states, a one-click demo suite, and a "How it works" page;
  * friendly error and offline screens;
  * live polling only while a run is active.
* **Dashboard bug found by the new tests**: Data Health crashed for runs whose stage failed (no metrics). Fixed and covered.

## Measured ML behaviour (limited — read before relying on it)
91 real runs (63 healthy, 28 faulty), 5-fold split by run, contamination 0.05 (`scripts/evaluate_ml.py`):
false-positive rate on healthy stage observations **0.9 %**; recall at the injection stage: slow_stage 4/4, row_reduction 5/9, missing_data 2/3, schema_break 1/3, duplicates 0/4, invalid_values 0/5.
The ML layer is a complementary, low-severity signal; **all injected faults are caught by the deterministic rules**. Sample sizes per fault are 3–9, so recall figures are indicative only.
Before the `row_ratio` feature was added, the pipeline model could not see row reduction at all (recall 0–33 %).

## Known limitations / not done
* **Security:** uploaded code is executed with the API user's privileges — process separation, not a sandbox (README §11). No authentication/authorisation, no TLS. Bind to localhost.
* **Platforms:** tested on Python 3.12 and 3.13 / Linux. Windows/macOS untested; process-group kill and `RLIMIT_AS` are POSIX mechanisms.
* **Implemented but not covered by an automated test:** orphaned-run reconciliation on API restart; `RLIMIT_AS` memory cap (`TRACELAYER_WORKER_MEMORY_LIMIT_MB`); `TRACELAYER_REQUIRE_EVENT_TOKEN=false`; folder registration `POST /pipelines`; `PATCH /pipelines/{id}` stage-expectation edits (only exercised through the dashboard code path); cron schedules *firing* (creation/validation is tested; firing was tested with an interval trigger); periodic ML retraining every 12 observations; `TRACELAYER_ML_TRAIN_HEALTHY_ONLY=true`.
* **Not collected:** CPU % and memory MB columns exist in `pipeline_health_metrics` but are always `NULL` (shown as N/A); `drift_score` is not computed (spec marks advanced drift out of MVP scope).
* **Pipeline coverage:** a generic pipeline needs either discoverable stage names (AST: string literals in a stage list / `monitor.stage(...)` calls) or explicit `stages`; only the Olist pipeline has a purpose-built adapter. Other UI-style (Streamlit) pipelines need their own adapter. Dependencies of uploaded code are never installed — the pipeline must run in the API's environment.
* **Scale:** tested up to 1,000,163 rows (geolocation, ≈7 s run). The adapter holds one batch (default 2,000 rows) per step, but stage-boundary metrics (duplicate counts) are computed on whole frames in the SDK — very large frames cost memory.
* **ML:** per-scope Isolation Forest needs 20 observations; the fine scope (`stage|file`) means each CSV needs its own history, otherwise the coarse scope (all files pooled) is used and is less sensitive. ML-only incidents appear at every downstream stage after a row-reducing fault (low severity, noisy). Small data-quality shifts are mostly caught by rules, not ML (see above).
* **Diagnosis** is rule-based text with evidence — "probable cause", not causal inference. It can name the first stage where a symptom appears; it cannot see inside your code.
* **Concurrency:** single API process, SQLite. Several pipelines may run concurrently (one run each); heavy parallel load is untested.
* **Dashboard:** no pagination beyond API `limit`s (200–500 rows), no user accounts; the Playwright browser checks were run manually here and are not part of `pytest`.
* Scheduling uses UTC and a 10-second minimum interval.
