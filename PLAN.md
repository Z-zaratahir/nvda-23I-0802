# Plan

Status: **approved 2026-12-05**; see Sections and Evolution. Written 2026-12-05. Checklist with marks and owners: [docs/traceability.md](docs/traceability.md). Decisions: README.md and DECISIONS.md.

## Data findings
Source: evidence/phase1/inspect.txt.
- 1259 rows, 2013-02-08 to 2018-02-07, six columns; unique, ascending, no weekends; no invalid OHLC, volume or non-finite values.
- NVDA has every date that any ticker has in the raw file.
- Extraction of the raw file's NVDA rows with LF endings is byte-identical to data/nvda.csv (sha256 `7d6111d0…e17d48`).
- Largest daily move +29.8% (2016-11-11). Annualised volatility 0.21 (2013) to 0.47 (2016). Median volume in 2017 was 14.4M against 9.0M in 2016.
- 12 ties; UP fraction 0.541; return autocorrelation within ±0.06.
- Price adjustment basis is **unknown**. Nothing is re-adjusted.

## Exploration result
Source: evidence/phase1/explore.txt. Last 252 rows excluded from all model and drift measurements. Walk-forward, refit every 21 sessions, 506 scored days.

| Model | Brier | Skill vs 60-day baseline (0.25015) | Balanced accuracy |
|---|---:|---:|---:|
| logistic C=0.01, 500-row window | 0.24874 | +0.0056 | 0.491 |
| logistic C=0.01, expanding | 0.24927 | +0.0035 | 0.506 |
| random forest depth 3 | 0.25175 | -0.0064 | 0.475 |
| hist gradient boosting | 0.25327 | -0.0125 | 0.456 |
| constant expanding UP rate | 0.24790 | +0.0090 | 0.500 |

**No fitted model shows skill distinguishable from zero** (all bootstrap intervals include 0), and a constant rate scores best. The system will report this and will not claim predictive edge.

## Design

### Features and model
Ten scale-free features from rows up to t: 1/5/20-day log return, 20-day volatility, 5/20 volatility ratio, intraday range, close position in range, opening gap, log volume minus its 20-day median, close over 20-day mean. L2 logistic regression, C=0.01, standardised, trailing 500 labelled rows, fixed seed.

### Evaluation
Expanding-origin walk-forward with 21-session blocks. Label of row t uses close t+1, so training at t uses rows up to t-1. Metrics: Brier, skill vs the instructor baseline (UP fraction of up to 60 matured transitions, clipped 0.05 to 0.95), accuracy, balanced accuracy, coverage. The last 252 rows are scored once, with the frozen design, in S3 before any fit on the second data snapshot. The first model trains on snapshot v1 (1007 rows); the v2 run then goes through the gate.

### Drift
- Data drift, window W=20 against the 252 sessions before it: absolute log volatility ratio, mean-return z score, volume shift in robust units.
- Performance/bias drift on matured labels: z = sum(y-p) / sqrt(sum p(1-p)) over the last 40, actionable at |z|>2.5.
- Actionable alert: threshold exceeded on 2 consecutive events; a new alert only after the condition clears or 20 sessions pass.

Measured so far (synthetic rows use the in-sample thresholds; performance figures come from an i.i.d. simulation with p=0.55, not model probabilities):

| Check | Result |
|---|---|
| data, thresholds = 99th percentile of all dev history (in-sample) | 1.03 alarm episodes per 252 sessions |
| data, thresholds from first half applied to second half | 6.85 per 252: thresholds do not transfer well |
| data, no-drift bootstrap control, 40 events | 22.8% of runs raise an alarm |
| data, synthetic volatility x2 / mean -1% per day / volume x2, within 40 events | 62% / 79% / 35% detected, median 18 events |
| performance n=40, z>2.5: iid control / power (UP .55 to .30) | 1.5% per check / 80% |

The data detector is weak, above all for volume. Chunk 6 runs one bounded improvement (volume against a 60-session reference; shorter persistence), records the result and then freezes. Control and synthetic series are labelled as such.

### Retraining, gate, promotion, rollback, abstention
- Every new actionable alert starts retraining in a background process. Fewer than 312 matured labels (252 train + 60 validate) records a blocked attempt and retries on later events.
- Candidate trains on matured rows before the last 60; both candidate and incumbent are scored on those 60.
- Pass requires all of: Brier(candidate) <= Brier(incumbent); Brier(candidate) <= Brier(baseline) + 0.005; finite probabilities in [0.05, 0.95]; artifact reloads with identical output.
- The exact evaluated artifact is promoted by an atomic pointer swap; the previous one is kept. Load or hash failure rolls back. A rejected candidate never touches the pointer.
- Abstain: INVALID_DATA (invalid row among the last 21, or unverifiable snapshot), INSUFFICIENT_DATA (under 21 valid rows), MODEL_UNAVAILABLE. Older invalid rows are excluded and counted; features and labels then use the neighbouring valid rows (the specification defines truth on the next valid close), and such transitions are flagged. Ordinary drift does not cause abstention; DRIFT_UNSAFE only when the latest close differs from the previous one by more than 60% (a likely basis break; largest move seen is 29.8%).

### Agent
A deterministic policy over explicit tools (fetch, validate, drift_check, predict, submit, retrain, quality_check, promote/reject, deliver_evidence), chosen from observed state, each call traced to agent_events.jsonl. No LLM. SQLite (WAL) holds events, exact payloads, receipts, alert episodes and the evidence outbox, so restart resumes with the same payload. A mock instructor service implements the contract, including errors, malformed rows, repaired rows and synthetic drift.

### Services and delivery
- Compose: `app` (FastAPI and agent in one process, training in a subprocess), `mlflow` (SQLite, volume), `prometheus`, `alertmanager`, `grafana`; `mock` only under a dev profile. Named volumes for state, models, evidence, MLflow.
- DVC: two snapshots, v1 the first 1007 rows and v2 all 1259 rows; remote is a directory committed in the repository, so a fresh clone and CI need no credentials.
- Alertmanager Slack webhook from a file generated at container start from SLACK_WEBHOOK_URL.
- GitHub Actions: lint, tests, dvc pull, image build on push; publish to ghcr.io on main with commit-SHA tag.

## Chunks and time budget
Minutes are counted from approval and assume about 180 remain (see question 1). Marks in brackets.

| # | Chunk (branch) | Depends on | Owner | Min | Marks |
|---|---|---|---|---|---|
| 0 | plan commit, create repo, ruleset | approval | M | 0-8 | R01 (3) |
| 1 | data: extraction, validation, DVC (feat/data) | 0 | M | 8-25 | R05-07 (10) |
| 2 | model, evaluation, MLflow, registry (feat/model) | 1 | M | 25-50 | R08-13 (25) |
| 3 | thin path: API, agent, mock, compose (feat/thin-path) | 2 | M | 50-75 | R14, R18 (12) |
| 4 | submission and evidence client, mock errors (feat/submission) | interfaces in 3 | B | 75-105 | R19-20 (9) |
| 5 | CI, GHCR, monitoring, Slack (feat/ops) | 3 | A | 75-110 | R15-16, R21-22 (14) |
| 6 | drift, retrain, gate, promote/reject demos (feat/adaptation) | 3 | M | 75-115 | R23-24 (8) |
| 7 | integration, restart, test hardening | 4-6 | M, R | 115-135 | R17, R25 (6) |
| 8 | individual exercise (when issued) | | M | 135-150 | R04 (2) |
| 9 | clean clone, final gate, submission.json | all | M, R | last 30 | R26-31 and fixes |

Parallel: 4, 5 and 6 after chunk 3 fixes the interfaces (agent store, tool signatures, metric names, ports). Stream A owns `.github/`, `monitoring/`; stream B owns `src/nvda/central/`, `mock/` and their tests; the main stream owns everything else, `compose.yaml` and git. Reviewer checks each feature. Documentation is updated inside every chunk. Merges into main are asked for; GHCR publication needs the first one by minute 110.

If time runs short, cut in this order: Kubernetes (already excluded), Grafana panel polish, drift detector improvement. Never: tests, honest evidence, final verification.

## Sections and schedule (current; replaces the minute-based budget above)
Deadline 13:59 Asia/Karachi (08:59 UTC). Times are local targets. Each section ends with verification, review, documentation, commit, push and a pause.

| Section | Content | Chunks | Target | Marks |
|---|---|---|---|---|
| S1 | planning and repository | 0 | with S2 by 11:15 | R01-R02 |
| S2 | data and DVC; early test, Compose and CI skeleton | 1 | 11:15 | R05-R07 |
| S3 | ML and MLflow | 2 | 11:45 | R08-R13 |
| S4 | API and replay agent, submission and evidence client, mock | 3, 4 | with S5 by 12:15 | R10, R18-R20 |
| S5 | drift and lifecycle | 6 | 12:15 | R23-R24 |
| S6 | Compose and monitoring | 5 | with S7 by 12:45 | R14, R21-R22 |
| S7 | tests, CI and GHCR | 5, 7 | 12:45 | R15-R17, R25 |
| S8 | evidence, verification, deployment, submission | 8, 9 | start 13:15, final push 13:45 | R04, R26-R31 |

If 15 minutes behind, simplifications are proposed in order of marks at risk; no mandatory requirement is dropped. Kubernetes only if everything else passes. The one-week deployment must not endanger mandatory lab items.

### Drift improvement: targets fixed before testing
One time-boxed attempt (20 minutes) in S5, development rows only: no-drift control alarm rate at most 10% per 40 events; volatility x2 and mean shift detected within 40 events at least 70%; volume x2 at least 60%. Missed targets are reported as missed.

## Risks
| Risk | Response |
|---|---|
| No predictive skill; replay skill marks (2) may be zero | stay close to the base rate, never overconfident, report it |
| Unknown adjustment basis or level jump in replay data | scale-free features; snapshot authoritative; large jump at the join is flagged |
| Drift detector noisy or slow | measured; retraining is gated, so a false alarm cannot degrade serving by itself |
| 60-label gate is statistically weak | require non-inferiority to both incumbent and baseline; state the limit |
| Slack webhook or CI arrives late | ask now; start CI in chunk 5, not at the end |
| 7.6 GB RAM, kind cluster running | memory limits on services; parcel-lab untouched |

## Ambiguities
| # | Ambiguity | Options | Recommended |
|---|---|---|---|
| A1 | Adjustment basis of the supplied CSV | assume; verify externally; record unknown | record unknown, ask instructor; no re-adjustment |
| A2 | Dataset arrived multi-stock; spec says NVDA only | use as is; filter | filter (user decision, D001) |
| A3 | `trained_through` with next-day labels | last feature date; last close used by a label | last close used, always <= as_of |
| A4 | Promote the evaluated artifact or refit on all rows | evaluated; refit | evaluated: the served model is the gated one, at the cost of 60 sessions of recency |
| A5 | Incumbent may have trained on the validation window | compare anyway; wait for fresh labels | compare, and record that the comparison is not out-of-sample for the incumbent (favours keeping it); the baseline condition still binds |
| A6 | How much invalid data forces abstention | any invalid row; only rows the features use | only the last 21 rows |
| A7 | "New actionable alert" | every flagged event; once per episode | once per episode |
| A8 | "Accessible DVC storage" | cloud bucket; committed directory remote | committed directory remote (spec allows a packaged cache) |
| A9 | Template says "add drift configuration" but forbids runtime override | env settings; code constants | drift settings documented in .env.example and adjustable offline; replay ignores overrides and uses the frozen values; quality gate is constants |
| A10 | `make train` inside deployment | host tooling; container | container (`docker compose exec`) |
| A11 | Replay evidence location vs repository evidence/ | same; separate | runtime volume for logs, exported copies committed |
| A12 | `.gitignore` commit already precedes the plan | rewrite; keep | keep; it is not implementation and history is not rewritten |

## Questions (as asked; answers recorded in D011-D016)
1. How many of the 240 minutes are left, and when did the lab start? Recommended: give the exact deadline. Assumed about 180 left.
2. Approve this plan, including private repository `nvda-23I-0802` and the committed DVC remote? Recommended: yes.
3. Slack: is a webhook available? Recommended: you put `SLACK_WEBHOOK_URL` in `.env` yourself before minute 75; never paste it in chat.
4. Instructor's GitHub username for read access? Recommended: send it now; I ask again before inviting.
5. GHCR image visibility? Recommended: keep private and grant the instructor access.
6. Do you or the instructor know the adjustment basis? Recommended: ask the instructor; proceed as unknown meanwhile.
7. Merges into main: approve each as asked, or pre-approve merges whose tests and CI are green? Recommended: pre-approve.
8. Has the individual exercise been issued? Recommended: paste it when it is.

## Evolution
| When (UTC) | Change | Reason |
|---|---|---|
| 2026-12-05 | initial version | Phases 1 to 3 |
| 2026-12-05T05:54:28Z | approved; sections S1-S8 and deadline; drift targets; answers to questions | user response |
| 2026-12-05T05:57:34Z | review fixes: drift settings configurable offline, DRIFT_UNSAFE rule, invalid-row handling, holdout order, gate overlap wording | S1 review |
| 2026-12-05T05:59:16Z | repository public; instructor invited (D017, D018) | user instruction |
| 2026-12-05T06:33:33Z | deadline 14:29 PKT; priority order replaces section targets (D025); drift response design (D023, docs/drift_response.md) | user instruction |
| 2026-12-05T08:01:55Z | S5 reduced to detector experiment, probation rollback and rehearsal; guard, candidate set, follow-ups and reframing not built (D039) | time |
| 2026-12-05T08:01:55Z | Compose services: app, Prometheus, Alertmanager, Grafana; training runs in a thread; no separate MLflow service | as built |
| 2026-12-05T08:01:55Z | no Kubernetes and no deployment after submission; repository public (D041) | user instruction |
| 2026-12-05T08:11:29Z | corrections to the approved text above: the deadline is 14:29 PKT, and drift settings are code constants, not documented environment settings (supersedes A9) | as built |
| 2026-12-05T08:57:15Z | live page with pop-up and a one-week cloud deployment added; supersedes "no deployment after submission" | instructor request relayed by the user |
