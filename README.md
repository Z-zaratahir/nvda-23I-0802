# nvda-23I-0802

Daily next-session direction estimate for NVDA (roll number 23I-0802). Research simulation, not investment advice.
Built so far: data ingestion, validation, DVC versions, and a service skeleton (liveness and readiness only). Training, prediction, replay and monitoring are not built yet.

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
| D007 | 2026-12-05T05:46:41Z | approved (plan) | gate: candidate Brier <= incumbent and <= baseline+0.005 on last 60 matured labels; promote evaluated artifact; keep previous for rollback | strict improvement margin; accuracy gate; refit after gate | daily noise makes large margins unreachable; serve exactly what was tested | not yet tested | f0be924 |
| D008 | 2026-12-05T05:46:41Z | approved (plan) | abstain only for invalid recent data, too few rows, no model, or a close-to-close move above 60% | abstain on any drift; never abstain | missing or abstained scored events get Brier loss 1 | assignment scoring rule | f0be924 |
| D009 | 2026-12-05T05:46:41Z | approved (plan) | deterministic agent policy, SQLite state, local mock; no LLM | LLM agent; Airflow | reproducible, no paid keys, restart-safe | not yet tested | f0be924 |
| D010 | 2026-12-05T05:46:41Z | approved (plan) | Compose services app, mlflow, prometheus, alertmanager, grafana; DVC remote as committed directory; images on ghcr.io | cloud DVC remote; separate trainer service; Docker Hub | no extra credentials; fits 7.6 GB | not yet tested | f0be924 |
| D011 | 2026-12-05T05:54:28Z | accepted (user) | sectioned delivery S1-S8 against a 13:59 Asia/Karachi deadline, pause after each section | continuous chunked execution | user instruction; allows review at each boundary | PLAN.md sections | 38cddd4 |
| D012 | 2026-12-05T05:54:28Z | accepted (user) | private repository nvda-23I-0802; DVC storage packaged in the repository, NVDA data only | cloud DVC remote; public repository | no extra credentials; fresh clone and CI can retrieve | not yet verified | 38cddd4 |
| D013 | 2026-12-05T05:54:28Z | accepted (user) | container image kept private; instructor access to be documented | public image | private submission | not yet published | 38cddd4 |
| D014 | 2026-12-05T05:54:28Z | accepted (user) | merge into main only when tests and CI pass and review finds no blockers | ask before each merge | saves time without dropping the check | CI not yet built | 38cddd4 |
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

## Limitations (so far)
- The price and volume adjustment basis of the supplied data is unknown.
- No fitted model has shown skill distinguishable from zero in exploration.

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
