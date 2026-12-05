# nvda-23I-0802

Daily next-session direction estimate for NVDA (roll number 23I-0802). Research simulation, not investment advice.
Built so far: data pipeline and DVC versions, model training and evaluation, MLflow lineage, gated promotion with rollback, the five API endpoints, the replay agent with durable submissions and evidence delivery, drift detection with automatic retraining, a local mock, Prometheus, Grafana and Alertmanager configuration, and image publication from CI.

See [PLAN.md](PLAN.md), [DECISIONS.md](DECISIONS.md) and [docs/traceability.md](docs/traceability.md).

## Start and test
Needs Docker with Compose, make and gitleaks (for the hooks); DVC (`pip install -r requirements-dev.txt`) only to check out data versions: `git checkout data-v1 && dvc pull`.

```
make hooks                      # enable the secret-scanning hooks (needs gitleaks on PATH)
docker compose up --build -d    # data is retrieved from dvc-storage/ during the build
curl http://127.0.0.1:8000/health
make test                       # tests inside the test image
```
Copy `.env.example` to `.env` to set the roll number. Data versions: tags `data-v1`, `data-v2` with `dvc pull` (see evidence/data/versions.json).

## Train, architecture, rollback
```
make train                                   # train, gate, promote or reject inside the deployment
python -m nvda.evaluation development out.json   # walk-forward (host, PYTHONPATH=src)
```
- `src/nvda`: `data` (validation, hashing), `features`, `model`, `gate`, `registry`, `lifecycle`, `tracking`, `api`.
- A candidate trains on rows before the newest 60 matured labels, is judged on those, and is promoted by an atomic pointer swap or rejected. A damaged serving file falls back to the previous version.
- Manual rollback: `docker compose exec app python -c "from nvda.api import registry; print(registry().rollback('reason'))"`
- Models and MLflow data live on the `models` volume.

## Architecture
```
instructor API (or local mock) <-- app: FastAPI + replay agent thread + retraining thread
                                   |-- /state     SQLite: events, exact payloads, receipts, evidence outbox
                                   |-- /models    versioned models, atomic serving pointer, MLflow SQLite
                                   |-- /evidence  predictions, agent traces, receipts, raw bar snapshots
app /metrics <-- Prometheus --> Alertmanager --> Slack
                 Grafana reads Prometheus
```
- Data: `data/nvda.csv` versioned with DVC (remote `dvc-storage/` inside the repository), validated before use.
- Agent: a fixed, traced policy (fetch, validate, drift check, predict or abstain, submit, retrain, gate, promote or reject, deliver evidence). No language model.
- Delivery: GitHub Actions scans for secrets, lints, tests, boots the stack and, on `main`, publishes the image.

## Live page and cloud deployment

**Public URL (enter your server URL, token and session ID here): https://32-237-63-143.sslip.io/**
Click "Connect to a prediction server". The page password is sent privately, not published here. Not reachable when last checked (14:12 PKT on 2026-12-05); the server was still being set up.

- `http://127.0.0.1:8000/` shows agent status and the latest prediction. "Connect to a prediction server" opens a pop-up for the server URL, API token, session ID and page password; prediction then starts.
- The pop-up works only when `CONNECT_PASSWORD` is set in `.env` and `ROLL_NO` is set. The saved connection is kept on the `state` volume (file mode 600), survives restarts, and takes precedence over `DATA_MODE`. To remove it: `docker compose exec app rm /state/connection.json`, then restart.
- The `.env` route in the specification is unchanged.
- Docker deployment: `docker compose up --build -d`.
- Cloud deployment (one week): set `ROLL_NO`, `CONNECT_PASSWORD` and `PUBLIC_HOST` (for example `203-0-113-5.sslip.io`) in `.env`, open ports 80, 443 and 8443, then `docker compose -f compose.yaml -f compose.cloud.yaml up --build -d`. App: `https://PUBLIC_HOST/`; read-only dashboard: `https://PUBLIC_HOST:8443/`. Never enter a token over plain HTTP.
- Use one deployment per session ID: two agents on the same session compete.
- Not verified at the time of writing: the cloud deployment and its certificate.

## Replay and rehearsal
- Replay: set `DATA_MODE=replay`, `ROLL_NO`, `MARKET_API_URL`, `MARKET_API_TOKEN`, `SESSION_ID` in `.env`, then `docker compose up --build -d`. Missing values stop startup with a message.
- Rehearsal against the local mock (synthetic bars, fake credentials): `docker compose -f compose.yaml -f compose.mock.yaml up --build -d`
- Endpoints: `/health`, `/ready`, `/prediction/latest`, `/metrics`, `/agent/status`. Agent `state` is the outcome of the last action (for example ACCEPTED, DETECTED); `last_action` is the contract action name.
- Logs on the evidence volume: `predictions.jsonl`, `agent_events.jsonl`, `agent_receipts.jsonl`, `snapshots/`.

## Drift and lifecycle
- Statistics per event: volatility log ratio, mean-return z and volume shift (last 20 sessions against the previous 252), and a calibration z over 40 matured predictions. Two consecutive exceedances raise an alert, which starts retraining.
- Measured on development rows (600 synthetic bootstrap runs of 40 events): false alarms from the three data statistics 23% (calibration z not included); detected doubled volatility 55%, mean shift of -1% a day 81%, doubled volume 34%. The detector is weak.
- Synthetic drift rehearsal (6x volatility, 8x volume): one candidate promoted, one rejected, all 18 submissions accepted. Over all 18 rehearsal events, including those before the drift, the model scored worse than the baseline (0.279 against 0.251).
- After a drift promotion the model is rolled back to the last proven one if it does clearly worse over 20 later labels (covered by tests; its false-trigger rate was not measured).

## Monitoring and alerting
- `docker compose up -d` also starts Prometheus (127.0.0.1:9090), Alertmanager (127.0.0.1:9093) and Grafana (127.0.0.1:3000, read-only, no login, dashboard "NVDA operations").
- Alert rules (`monitoring/alerts.yml`): drift active, invalid data, submission failure, model not ready, service down.
- Slack: set `SLACK_WEBHOOK_URL` in `.env`. The value is written to a file inside the Alertmanager container at start and is not in any committed file.

## Deployment and image
- One command: `docker compose up --build -d`; offline or replay is chosen in `.env`. `docker compose down` keeps the named volumes.
- CI publishes `ghcr.io/z-zaratahir/nvda-23i-0802:sha-<commit>` and `:latest` after tests pass on `main`. The package is private; the instructor needs read access granted in the package settings.
- A one-week cloud copy is configured (see Live page and cloud deployment); the Kubernetes bonus was not attempted.

## Commercial limitations
Estimates are uncertain and show no demonstrated skill; they depend on one data provider whose price adjustment basis is unknown; markets drift in ways the detector can miss; there is no guarantee of returns. Research simulation only.

- Second experiment (36 variants, fresh confirmation sample): the best one lowered false alarms from 25% to 10% and raised volume detection (35% to 57%) but lowered volatility (58% to 47%) and return-shift (81% to 57%) detection, so it was not adopted. These figures reuse the same development rows and are somewhat optimistic.

## Results
| Evaluation | n | Brier | Baseline | Skill | Accuracy | Balanced accuracy |
|---|---:|---:|---:|---:|---:|---:|
| development walk-forward | 506 | 0.24874 | 0.25015 | +0.006 | 0.528 | 0.491 |
| holdout, scored once | 251 | 0.24655 | 0.25129 | +0.019 | 0.542 | 0.482 |

Neither difference is statistically distinguishable from zero. Balanced accuracy below 0.5 means the direction call has no demonstrated skill.

## Decision log
Timestamp is when the entry was recorded. Commit is filled once the entry is committed.

| ID | Timestamp (UTC) | Status | Decision | Alternatives | Reason | Evidence | Commit |
|---|---|---|---|---|---|---|---|
| D001 | 2026-12-05T05:46:41Z | accepted (user) | data/nvda.csv holds only Name=NVDA rows of the shared multi-stock CSV, Name dropped, 1259 rows. User decision, not an instructor instruction | use the multi-stock file; keep the Name column | specification requires NVDA only with six columns | evidence/phase1/inspect.txt (byte-identical extraction) | f0be924 |
| D002 | 2026-12-05T05:46:41Z | accepted | price adjustment basis recorded as unknown; no re-adjustment | assume adjusted or unadjusted; check external prices | no basis supplied; external market data not allowed | none available | f0be924 |
| D003 | 2026-12-05T05:46:41Z | approved (plan) | ten scale-free features from information up to t | raw prices and volume; large indicator set | price level changes about 20x over the file | evidence/phase1/inspect.txt, explore.py | f0be924 |
| D004 | 2026-12-05T05:46:41Z | approved (plan) | L2 logistic regression C=0.01, trailing 500 rows | C=1; random forest; hist gradient boosting; expanding window; constant rate | best fitted model; skill +0.0056 is not distinguishable from zero; constant rate scored +0.0090 but is not a trained supervised model | evidence/phase1/explore.txt | f0be924 |
| D005 | 2026-12-05T05:46:41Z | approved (plan) | expanding-origin walk-forward, 21-session blocks, last 252 rows scored once at the end; Brier and skill vs specified baseline | random split; single holdout | prevents leakage and selection on the final period | evidence/phase1/explore.py | f0be924 |
| D006 | 2026-12-05T05:46:41Z | approved (plan) | drift: data statistics (W=20 vs 252) and matured-label calibration z (n=40, 2.5), 2-event persistence; thresholds not yet frozen | PSI; KS; performance only; data only | data checks react before labels; label check measures actual error | evidence/phase1/explore.txt; data detector is weak | f0be924 |
| D007 | 2026-12-05T05:46:41Z | approved (plan) | gate: candidate Brier <= incumbent and <= baseline+0.005 on last 60 matured labels; promote evaluated artifact; keep previous for rollback | strict improvement margin; accuracy gate; refit after gate | daily noise makes large margins unreachable; serve exactly what was tested | verified later; see implementation log | f0be924 |
| D008 | 2026-12-05T05:46:41Z | approved (plan) | abstain only for invalid recent data, too few rows, no model, or a close-to-close move above 60% | abstain on any drift; never abstain | missing or abstained scored events get Brier loss 1 | assignment scoring rule | f0be924 |
| D009 | 2026-12-05T05:46:41Z | approved (plan) | deterministic agent policy, SQLite state, local mock; no LLM | LLM agent; Airflow | reproducible, no paid keys, restart-safe | verified later; see implementation log | f0be924 |
| D010 | 2026-12-05T05:46:41Z | approved (plan) | Compose services app, mlflow, prometheus, alertmanager, grafana; DVC remote as committed directory; images on ghcr.io | cloud DVC remote; separate trainer service; Docker Hub | no extra credentials; fits 7.6 GB | verified later; see implementation log | f0be924 |
| D011 | 2026-12-05T05:54:28Z | accepted (user) | sectioned delivery S1-S8 against a 13:59 Asia/Karachi deadline, pause after each section | continuous chunked execution | user instruction; allows review at each boundary | PLAN.md sections | 38cddd4 |
| D012 | 2026-12-05T05:54:28Z | accepted (user) | private repository nvda-23I-0802; DVC storage packaged in the repository, NVDA data only | cloud DVC remote; public repository | no extra credentials; fresh clone and CI can retrieve | verified later; see implementation log | 38cddd4 |
| D013 | 2026-12-05T05:54:28Z | accepted (user) | container image kept private; instructor access to be documented | public image | private submission | published later (evidence/ci/publish.txt) | 38cddd4 |
| D014 | 2026-12-05T05:54:28Z | accepted (user) | merge into main only when tests and CI pass and review finds no blockers | ask before each merge | saves time without dropping the check | CI built later | 38cddd4 |
| D015 | 2026-12-05T05:54:28Z | accepted | drift targets fixed before testing: control alarms <=10% per 40 events; volatility and mean shift detection >=70%; volume >=60%; one 20-minute attempt | tune until it looks good; keep the current detector unchanged | prevents choosing targets after seeing results | current detector misses them: evidence/phase1/explore.txt | 38cddd4 |
| D016 | 2026-12-05T05:54:28Z | accepted (user) | price adjustment basis unknown, recorded as a limitation; no re-adjustment (confirms D002) | assume a basis | not supplied | none available | 38cddd4 |
| D017 | 2026-12-05T05:59:16Z | accepted (user) | repository made public, replacing the private choice in D012; DVC packaging and private image (D013) unchanged | keep private and invite only | user instruction | repository visibility | f88d006 |
| D018 | 2026-12-05T05:59:16Z | accepted (user) | invite instructor GitHub account hammadmajeed as collaborator; user supplied the username; pushes need no further confirmation | rely on public read access only | instructor access | collaborator invitation | f88d006 |
| D019 | 2026-12-05T06:33:33Z | accepted (user) | repository private again, replacing D017; both instructor invitations pending | stay public | user action | gh api: visibility private; invitations hammadmajeed, abdullahbinzahid-cloud | b009e0b |
| D020 | 2026-12-05T06:33:33Z | accepted (user) | gitleaks 8.30.1 (checksum verified) as pre-commit and pre-push hooks and CI job, plus custom credential rule and forbidden-file check | CI scan only; manual review; other scanners | stops secrets before they enter history | history scan of 6 commits: no findings; hook tests blocked fake token, webhook, env file | 27c2b92 |
| D021 | 2026-12-05T06:33:33Z | accepted | custom rule limited to one line after a false positive | disable the rule; allowlist the file | empty value was joined with the next line; fix keeps detection | rule tests: empty and fake pass, random values blocked; user approved | 27c2b92 |
| D022 | 2026-12-05T06:33:33Z | accepted | two DVC versions of data/nvda.csv tagged data-v1 (1007 rows) and data-v2 (1259); directory remote committed in dvc-storage/ | separate files per version; cloud remote | one path, reproducible by tag, no credentials | evidence/data/versions.json, fresh_clone_pull.txt | a076942 |
| D023 | 2026-12-05T06:33:33Z | proposed | drift response: type the alert, damp probabilities, retrain a declared candidate set, separate selection and gate windows, follow-up retrains, probation with rollback | plain retrain and gate; abstain; online learning | see docs/drift_response.md | not yet tested | b009e0b |
| D024 | 2026-12-05T06:33:33Z | accepted | dataset baked into the image by a build stage that runs dvc pull; images install with uv; DVC left out of the test image | mount a host file needing dvc pull first; commit the CSV to git; pip | a fresh clone boots with compose alone; pip build exceeded 10 minutes and was stopped | evidence/data/compose_smoke.txt | a076942 |
| D025 | 2026-12-05T06:33:33Z | accepted (user) | deadline 14:29 Asia/Karachi; order: S2, model and gate, API and agent, drift, ops and publish, Slack, final check; no post-submission deployment; no Kubernetes | keep 13:59 and the S-order targets | user instruction | user message | b009e0b |
| D026 | 2026-12-05T06:33:56Z | proposed (user request) | reframing step: after repeated rejection, rollback or sustained underperformance, try predeclared alternative framings under the same gate | retrain the same way only; invent features at run time; relax the gate | user asked for a reframing mechanism; run-time invention would break the freeze | docs/drift_response.md, not yet tested | b009e0b |
| D027 | 2026-12-05T06:57:39Z | accepted | recipe frozen at 634c480 and holdout scored once: logistic C=0.01, trailing 500; replaces proposed D003-D005 | other families and windows tried in exploration | best fitted configuration on development rows | evidence/evaluation/holdout.json: Brier 0.24655 vs 0.25129, skill +0.019, CI includes 0 | 634c480 |
| D028 | 2026-12-05T06:57:39Z | accepted | mlflow-skinny with SQLite backend and file artifacts on the model volume; file registry with atomic pointer serves the model | MLflow server now; MLflow model registry | smaller image; serving does not depend on a tracking server | evidence/mlflow/runs.json | see git log |
| D029 | 2026-12-05T06:57:39Z | accepted | first start trains on the offline dataset and applies the gate; later starts reuse the stored model | bake a model into the image; require make train before ready | boots from a fresh clone and persists | evidence/lifecycle/container_checks.txt | see git log |
| D030 | 2026-12-05T06:57:39Z | accepted | gate implemented as proposed in D007: last 60 matured labels, Brier <= incumbent and <= baseline+0.005, probabilities in [0.05,0.95], identical reload; evaluated artifact is promoted | require strict improvement; refit after the gate | serve exactly what was tested | tests/test_promotion.py; promoted v1 and v2; synthetic-fault v3 rejected | see git log |
| D031 | 2026-12-05T07:18:20Z | accepted | agent is a deterministic policy in a thread of the API process; SQLite (WAL) holds decisions, exact payload text, receipts, evidence outbox, history and counters | separate agent container; files only; LLM agent | one deployable, restart-safe, first decision per event enforced by a primary key | tests/test_agent.py | see git log |
| D032 | 2026-12-05T07:18:20Z | accepted | one submission attempt per cycle with the stored bytes; Retry-After honoured; 409/413/422 final; 401/403 not retried in the running process | blocking retry loop; regenerate on retry | never blocks polling and never changes a submitted forecast | tests/test_agent.py | see git log |
| D033 | 2026-12-05T07:18:20Z | accepted | abstain INVALID_DATA when the snapshot is unusable or an invalid row is among the last 21; DRIFT_UNSAFE only for a close move above 60%; no model trained past as_of is used; the validation counter counts invalid rows | abstain on any invalid row; repair values | unsafe inputs are never filled in; ordinary uncertainty does not abstain | tests/test_agent.py | see git log |
| D034 | 2026-12-05T07:18:20Z | accepted | offline mode makes no network call and publishes no prediction envelope; it traces validation, drift and a local probability | submit-shaped envelope with a guessed next date | the next trading date is supplied by the server and must not be computed | tests/test_api.py | see git log |
| D035 | 2026-12-05T07:18:20Z | accepted | data drift detector uses thresholds [1.057, 2.445, 2.654] and calibration z 2.5 from exploration; a new alert starts retraining in a background thread | wait for the improvement attempt; subprocess | automatic retraining is mandatory and must be wired now | evidence/phase1/explore.txt; tests/test_agent.py | see git log |
| D036 | 2026-12-05T07:18:20Z | accepted | local mock of the instructor contract with synthetic continuation bars and a compose override for rehearsal | record-and-replay of real calls | no instructor service is available in development | compose.mock.yaml | see git log |
| D037 | 2026-12-05T07:43:18Z | accepted | keep the current drift detector; the single declared alternative is rejected | volume against 60 sessions with bootstrap-calibrated thresholds; keep tuning | alternative met only the control target and lost most detection; a false alarm is limited by the gate | evidence/drift/experiment.json | see git log |
| D038 | 2026-12-05T07:43:18Z | accepted | probation: after a drift promotion, shadow-score the previous model and roll back if the new Brier is worse by more than 0.01 over 20 matured labels | no automatic rollback; shorter probation | a 60-label gate can pass a model that then does worse | tests/test_probation.py | see git log |
| D039 | 2026-12-05T07:43:18Z | accepted | probability damping, candidate set, separate selection window, follow-up retrains and reframing are designed but not built; supersedes the proposals D023 and D026 | build them in the remaining time | mandatory monitoring, alerting and publication come first | docs/drift_response.md | see git log |
| D040 | 2026-12-05T07:53:35Z | accepted | Prometheus, Alertmanager and Grafana in the main Compose file; webhook passed at start into a file inside the container; Grafana read-only without any account; Prometheus and Grafana pinned by digest to images already on the machine | download the older planned versions; Grafana with an admin password; MLflow UI service | downloads were too slow; no password to leak; local-only ports | evidence/monitoring/check.txt | see git log |
| D041 | 2026-12-05T08:01:55Z | accepted | repository stays public (supersedes the private setting) | make it private | user decision after being told it was public; history scanned first | gitleaks and pattern scan of all history | see git log |
| D042 | 2026-12-05T08:41:30Z | accepted | keep the current detector after a second experiment of 36 variants | adopt the best variant (false alarms 25% to 10%) | its mean detection fell from 58% to 53%, failing the rule set beforehand; user chose to keep | evidence/drift/experiment_2.json | see git log |
| D043 | 2026-12-05T08:57:15Z | accepted | add a password-protected live page with a pop-up that takes the server URL, token and session ID; HTTPS through Caddy for a one-week cloud copy | environment settings only (the written specification) | instructor request relayed by the user; the written route is kept | evidence/connect/smoke.txt, tests/test_connect.py | see git log |

## Limitations
- The price and volume adjustment basis of the supplied data is unknown.
- No fitted model has shown skill distinguishable from zero in exploration.
- The development walk-forward and holdout are small; balanced accuracy is below 0.5.
- The drift detector missed its targets (see Drift and lifecycle).
- The service is not ready if the very first candidate fails the quality gate.
- After rejected credentials the agent does not retry them; fix `.env` and restart.
- The Compose file has no MLflow service; MLflow data is on the `models` volume (D040).
- Drift thresholds are constants in `src/nvda/drift.py` and are not adjustable by environment variables.
- The test image skips one monitoring-file test, which runs in CI on the host.
- Retraining uses one fixed recipe; the automatic fallback for a damaged model file uses the previous version, which may not be the last proven one.
- Everything was exercised against a local mock with synthetic bars; nothing was run against the instructor server.
- One data provider, one symbol, one machine; no authentication on the local ports, which are bound to 127.0.0.1.

## Reflection on AI assistance
An AI coding assistant wrote most of the code under my decisions. What went wrong and how it was caught:
- Code that passed its own tests still had real faults (wrong outcome labels across data gaps, lost retraining requests, an unsafe rollback). Independent review passes found them; each fix has a test.
- Documents claimed tests that did not exist, and one test count was reported without being read. Both were corrected.
- Commands reported success while doing nothing (stale image after a failed build, an image pull that fetched nothing). Results are now checked against the actual artifact.
- Details: DECISIONS.md (debugging and reflection) and prompts.jsonl.

## Implementation log

| Step | Reason | Commands | Observed result | Evidence | Commit |
|---|---|---|---|---|---|
| setup | ignore local environment file | `git commit` | committed | .gitignore | 3f83eba |
| S1 initial plan | plan before implementation | `git commit` | committed | PLAN.md, evidence/phase1/ | f0be924 |
| S1 approval | record answers, sections, drift targets | `git commit`, history scan | no forbidden paths or token patterns | PLAN.md | 38cddd4 |
| S1 review | independent read-only review before first push | review of tracked files and history | no blockers; design findings fixed | evidence/transcripts/P002.md | see git log |
| S1 publish | push, public repository, instructor invitation, block force pushes | `git push`, `gh api` | main pushed; visibility public; invitation to hammadmajeed pending (write); ruleset 28805621 active. First visibility flag unsupported by installed gh; first invitation returned 403 repository locked and succeeded on retry | repository settings | f88d006 |
| S2 secret scanning | no secrets in history | `gitleaks git`, hook tests | history clean; fake token, webhook and env file blocked | .gitleaks.toml | 27c2b92 |
| S2 data and tests | ingestion and validation | `bash scripts/checks.sh <raw>` | extraction byte-identical; 1259 valid rows; 23 tests pass. That commit still had one lint error, fixed in a076942 | evidence/data/checks.txt | 3955b2f |
| S2 DVC | versioned snapshots | `dvc add`, `dvc push`, fresh clone `dvc pull` | both versions retrieved with matching hashes | evidence/data/versions.json, fresh_clone_pull.txt | 52294ba, c362a53 |
| S2 compose and CI | thin skeleton early | `docker compose up --build -d`, `make test` | health 200, ready 503, tests pass in image; CI run 47489726382 passed on b009e0b | evidence/data/compose_smoke.txt | a076942 |
| S2 review and merge | merge conditions | review, re-review, CI | two crashes fixed; CI passed; merged | tests/test_validation.py | b50b48f, 386dc0f |
| S3 model and evaluation | leakage-safe training and gate | `pytest`, `nvda.evaluation` | development result reproduces exploration; holdout scored once | evidence/evaluation/ | 634c480 |
| S3 lifecycle | promote and reject on real runs | `nvda.train`, `scripts/demo_rejection.py` | v1, v2 promoted; synthetic-fault v3 rejected, v2 kept serving | evidence/lifecycle/, evidence/mlflow/ | see git log |
| S3 container | persistence and make train | `docker compose up`, `make train` | ready, same model after restart, make train promoted; an earlier build lacked src/ and crashed, fixed before commit | evidence/lifecycle/container_checks.txt | see git log |
| S3 review fixes | recovery from damaged registry files | `pytest` | damaged manifest, folder and pointer recover. Note: container_checks.txt comes from the container registry, so its version numbers and MLflow run id differ from the host exports in evidence/mlflow/ | tests/test_promotion.py | see git log |
| S3 merge | merge conditions met | CI, `git merge --no-ff` | CI passed on main | CI run 47492124293 | 4967010 |
| S4 agent and API | contract behaviour | `pytest` | all tests pass against the mock | tests/test_agent.py, tests/test_api.py | see git log |
| S4 review fixes | six blockers: label gaps, lost retrain request, abandoned receipt recovery, missing lineage, unbounded waits, undecided events | review, tests, re-review | no blockers remaining | tests/test_agent.py | see git log |
| S4 rehearsal | end to end in containers | compose mock override | first run used a stale image after a failed build; second missed 2 events because the mock released before the app listened; final run 8 of 8 accepted and settled, restart added nothing | evidence/replay/ | see git log |
| S4 merge | merge conditions met | CI, `git merge --no-ff` | CI passed on main | CI run 47494723163 | d1886c7 |
| S5 detector experiment | one declared attempt against fixed targets | `python scripts/drift_experiment.py` | alternative rejected; targets mostly missed | evidence/drift/experiment.json | see git log |
| S5 rollback and rehearsal | lifecycle under synthetic drift | `pytest`, compose mock with MOCK_DRIFT_AFTER=3 | alert, retrain, one promote, one reject; rollback covered by tests only | evidence/drift/ | see git log |
| S5 review fixes | crash and overlap faults in alert and probation handling | `pytest` | alert saved before it is marked active; proven fallback kept; lock around promotion and rollback; blocked retrain resumes | tests/test_probation.py, tests/test_agent.py | see git log |
| S5 merge | merge conditions met | CI, `git merge --no-ff` | CI passed on the branch | main history | 9be53b1 |
| monitoring | scrape, dashboard, alert, Slack | compose mock rehearsal with synthetic drift | target up, 8 panels return data, DriftDetected firing, 1 Slack notification sent, 0 failed | evidence/monitoring/check.txt | see git log |
| image pull error | first pull command lost its variable and fetched nothing but exited 0; was wrongly taken as success | `docker pull`, `docker image ls` | corrected; local images pinned by digest | DECISIONS.md | see git log |
| monitoring merge and publish | CI on main publishes the image | CI | all jobs passed | evidence/ci/publish.txt | 5a14146 |
| visibility check | repository found public although recorded as private | `gh api`, history scan | no secrets, instructor addresses or private files in history; commit author uses a university address; user chose to keep it public | DECISIONS.md | see git log |
| clean clone | the committed repository works on its own | clone, `docker compose up --build -d`, `make test`, `make train`, down/up, replay without credentials | all passed (91 tests, 1 skipped); image layers from local cache | evidence/final/clean_clone.txt | b96bb36 |
| rubric review | evidence per rubric line | independent review | gaps closed with tests; open items listed in traceability | docs/traceability.md | see git log |
| transcript | actual responses for log entries P010 to P012 | redacted export | reasoning, system context and private instructions left out | evidence/transcripts/P010-P012.md | see git log |
| detector, second attempt | user asked for any improvement that fits the time | `python scripts/drift_experiment_2.py` | not adopted; detector unchanged | evidence/drift/experiment_2.json | see git log |
| live page | instructor asked for a pop-up and a visible deployment | `pytest`, containers against the mock | wrong password refused; 8 of 8 accepted; survives restart; no secrets in app log; cloud not verified | evidence/connect/smoke.txt | see git log |
| live page review fix | an unusable URL would have been saved and crashed every restart | review, `pytest` | refused before saving; startup no longer fails on it | tests/test_connect.py | see git log |
