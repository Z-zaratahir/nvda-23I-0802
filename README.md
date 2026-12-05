# nvda-23I-0802

Daily next-session direction estimate for NVDA (roll number 23I-0802). Research simulation, not investment advice.
**No implementation yet.** Start, test, train, architecture, limitations, deployment and rollback sections are added as they are built and verified.

See [PLAN.md](PLAN.md), [DECISIONS.md](DECISIONS.md) and [docs/traceability.md](docs/traceability.md).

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
