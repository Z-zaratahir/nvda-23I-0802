# Traceability checklist

Owners: **M** main session, **A** subagent (monitoring/CI), **B** subagent (agent client/mock), **R** reviewer, **U** user.
Status is updated only after the acceptance check has run: TODO, PASS, FAIL, UNVERIFIED.

## Rubric (100 + 5)

| ID | Requirement | Marks | Owner | Acceptance check | Evidence | Status |
|---|---|---:|---|---|---|---|
| R01 | Initial plan in Git history | 3 | M | `git log` shows the plan commit before any implementation commit | PLAN.md, git log | PASS |
| R02 | Justified decisions and risks | 3 | M | every README decision ID has alternatives, reason, evidence | README.md, DECISIONS.md | PASS |
| R03 | Incremental development and debugging | 2 | M | one commit per verified chunk; log matches history | README.md log | PASS |
| R04 | Individual engineering exercise | 2 | M+U | response and its check run | challenge.md, evidence/challenge/ | FAIL (no exercise received) |
| R05 | Correct ingestion and normalization | 3 | M | extraction reproduces data/nvda.csv byte for byte; loader tests | scripts/extract_nvda.py, evidence/data/ | PASS |
| R06 | Validation | 4 | M | tests for every field rule, duplicates, order, null, non-finite | tests/test_validation.py | PASS |
| R07 | Reproducible DVC versions | 3 | M | two versions with different hashes; `dvc pull` in a fresh clone and in CI | *.dvc, dvc-storage/, evidence/data/ | PASS |
| R08 | Chronological leakage-safe design | 5 | M | test: changing future rows leaves past features and predictions unchanged; label cutoff <= as_of | tests/test_leakage.py | PASS |
| R09 | Model selection, out-of-sample evaluation | 4 | M | walk-forward report with Brier vs baseline, accuracy, balanced accuracy; untouched holdout run once | evidence/evaluation/ | PASS |
| R10 | Valid predictions, held-out replay skill | 6 | M | contract tests; mock replay with full coverage. Skill itself is UNVERIFIED until grading | evidence/replay/ | UNVERIFIED (skill is graded later; mock replay passes) |
| R11 | MLflow real runs and lineage | 4 | M | initial and retrain runs with params, metrics, data hash, artifact | evidence/mlflow/, model manifest | PASS |
| R12 | Reloadable versioned model | 3 | M | restart keeps same version and sha256; identical probability | evidence/lifecycle/, evidence/final/ | PASS |
| R13 | Promotion / rollback gate | 3 | M | tests: promote, reject, rollback; incumbent untouched on reject | tests/test_promotion.py | PASS |
| R14 | Compose boot, network, persistence | 6 | M+A | clean clone `docker compose up --build -d`; healthy; state survives `down`/`up` | evidence/final/clean_clone.txt | PASS |
| R15 | Actions tests and build | 5 | A | green run on push | .github/workflows/, run URL | PASS |
| R16 | Versioned image published | 2 | A | tagged image in GHCR after main merge | evidence/ci/publish.txt | PASS (instructor package access not granted) |
| R17 | Config and secret hygiene | 2 | M | .env.example complete; secret scan of history; no token in logs | .env.example, evidence/ci/ | PASS |
| R18 | Autonomous agent with traces | 6 | M | mock replay unattended; agent_events.jsonl shows tool choices | evidence/replay/agent_events.jsonl | PASS |
| R19 | Authenticated, idempotent submissions | 5 | B | tests: 201, 200, 409, 422, 429, 503, timeout, restart mid-submit | tests/test_agent.py, predictions.jsonl | PASS |
| R20 | Central evidence delivery, completion | 4 | B | mock records evidence; delivery continues after FINISHED | agent_receipts.jsonl | PASS (tests/test_contract.py) |
| R21 | Prometheus metrics, Grafana queries | 4 | A | targets up; each panel query returns data | monitoring/, evidence/monitoring/ | PASS |
| R22 | Alertmanager to Slack | 3 | A+U | real alert seen in Slack | redacted screenshot, Alertmanager log | UNVERIFIED (Alertmanager reports 1 sent, 0 failed; receipt not shown) |
| R23 | Measured drift and automatic trigger | 4 | M | control false-alarm rate, synthetic detection rate and delay; alert starts retrain | evidence/drift/ | PASS (detector targets mostly missed) |
| R24 | Auto retrain, gate, deploy, fallback | 4 | M | one promoted and one rejected candidate, with new/old hash served | evidence/lifecycle/ | PASS |
| R25 | Executable tests for required cases | 4 | M | data quality, leakage, contract, duplicates, promotion/fallback | tests/ | PASS |
| R26 | Suite passes on fresh build | 1 | R | `make test` in clean clone | evidence/final/ | PASS |
| R27 | Specific, decomposed requests | 1 | M+U | log entries | prompts.jsonl | PASS |
| R28 | Constraints and context | 1 | M+U | log entries | prompts.jsonl | PASS |
| R29 | Iterative debugging | 1 | M | failures logged with follow-ups | prompts.jsonl | PASS |
| R30 | Verification of suggestions | 1 | M | each entry has command and observed result | prompts.jsonl | PASS |
| R31 | Traceability and reflection | 1 | M | parent_id chain, reflection section | prompts.jsonl, README.md | PASS |
| B01 | Kubernetes with probes (bonus) | 3 | later | only if all above pass | k8s/ | NOT PLANNED YET |
| B02 | Demonstrated scaling (bonus) | 2 | later | only if all above pass | evidence/k8s/ | NOT PLANNED YET |

## Contract requirements the rubric lines depend on

| ID | Requirement | Under | Acceptance check | Status |
|---|---|---|---|---|
| C01 | GET /health, /ready (503 until ready), /prediction/latest (404 before first), /metrics, /agent/status on port 8000 | R10, R14 | endpoint tests and curl in clean clone | PASS |
| C02 | Six named metrics with the exact labels, exposed before the first event | R21 | scrape test | PASS |
| C03 | Prediction envelope; UP iff p > 0.5; abstention nulls and reason codes | R10 | schema tests | PASS |
| C04 | data_sha256 is canonical JSON of received bars; model_sha256 is the actual model file | R19 | hash tests | PASS |
| C05 | trained_through <= as_of and includes label dates | R08 | test | PASS |
| C06 | Verify session_id, event_id, as_of; discard mismatch and re-poll | R18 | mock test | PASS |
| C07 | One decision per event; persist payload before send; same payload on retry; Retry-After; no blind retry on 401/403/409/422 | R19 | tests | PASS |
| C08 | Snapshot authoritative for covered dates; raw snapshot preserved; repaired rows replace | R05, R18 | mock test | PASS |
| C09 | Statistics update only when labels mature; FINISHED settles last label | R23 | test | PASS |
| C10 | predictions.jsonl, agent_events.jsonl, agent_receipts.jsonl with required fields | R18, R20 | schema tests | PASS |
| C11 | Evidence: unique evidence_id <= 128, <= 64 KiB, DRIFT_CHECK per event, never delays a prediction | R20 | tests | PASS (tests/test_contract.py) |
| C12 | Offline makes no central call and needs no credentials; replay fails clearly without them | R17, R18 | tests | PASS |
| C13 | Keep polling during training; every new actionable alert triggers retrain; blocked retrain recorded and resumed | R23, R24 | mock test | UNVERIFIED (polling during training not shown) |
| C14 | Environment keys of the instructor template; runtime settings cannot override frozen criteria | R17 | review | PASS |
| C15 | `make test` and `make train` work inside the deployment | R14, R26 | clean clone | PASS (replay training tested on host) |
| C16 | submission.json with all keys; model manifest with version, hash, cutoff, data hash/DVC rev, MLflow run id, metrics | submission | schema check | PASS |
| C17 | Repository nvda-23I-0802, instructor has read access, URL and final SHA submitted | submission | U confirms | UNVERIFIED (instructor access and submission are the user's) |
| C18 | README states uncertainty, data availability, drift and no guarantee of returns | R02 | review | PASS |
| C19 | Grafana covers data quality, drift, submissions, latency, model lifecycle; a data-quality or drift alert rule exists | R21, R22 | dashboard and rule inspection | PASS |
| C20 | Submit before deadline_utc, retries only within it; a prediction or abstention for every event; never send MISSED; no manual submission | R19 | mock tests | PASS |
| C21 | Obey server poll_seconds, ignore unknown keys, never compute the next date, no external market data | R18 | tests, review | PASS |
| C22 | Replay agent starts automatically; offline/replay switch by configuration with the same compose command; state survives down/up | R14 | clean clone | PASS |
| C23 | Archive raw snapshots and model artifacts; MLflow identifies the deployed model and promotion record | R11, R12 | inspection | PASS |
| C24 | README covers start, test, train, architecture, limitations; all required logical files present | submission | file checklist | PASS |
