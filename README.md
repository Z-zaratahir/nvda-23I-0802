# nvda-23I-0802

Daily next-session direction estimate for NVDA (roll number 23I-0802). Research simulation, not investment advice.
**No implementation yet.** Start, test, train, architecture, limitations, deployment and rollback sections are added as they are built and verified.

See [PLAN.md](PLAN.md), [DECISIONS.md](DECISIONS.md) and [docs/traceability.md](docs/traceability.md).

## Decision log
Timestamp is when the entry was recorded. Commit is filled once the entry is committed.

| ID | Timestamp (UTC) | Status | Decision | Alternatives | Reason | Evidence | Commit |
|---|---|---|---|---|---|---|---|
| D001 | 2026-12-05T05:46:41Z | accepted (user) | data/nvda.csv holds only Name=NVDA rows of the shared multi-stock CSV, Name dropped, 1259 rows. User decision, not an instructor instruction | use the multi-stock file; keep the Name column | specification requires NVDA only with six columns | evidence/phase1/inspect.txt (byte-identical extraction) | pending |
| D002 | 2026-12-05T05:46:41Z | accepted | price adjustment basis recorded as unknown; no re-adjustment | assume adjusted or unadjusted; check external prices | no basis supplied; external market data not allowed | none available | pending |
| D003 | 2026-12-05T05:46:41Z | proposed | ten scale-free features from information up to t | raw prices and volume; large indicator set | price level changes about 20x over the file | evidence/phase1/inspect.txt, explore.py | pending |
| D004 | 2026-12-05T05:46:41Z | proposed | L2 logistic regression C=0.01, trailing 500 rows | C=1; random forest; hist gradient boosting; expanding window; constant rate | best fitted model; skill +0.0056 is not distinguishable from zero; constant rate scored +0.0090 but is not a trained supervised model | evidence/phase1/explore.txt | pending |
| D005 | 2026-12-05T05:46:41Z | proposed | expanding-origin walk-forward, 21-session blocks, last 252 rows scored once at the end; Brier and skill vs specified baseline | random split; single holdout | prevents leakage and selection on the final period | evidence/phase1/explore.py | pending |
| D006 | 2026-12-05T05:46:41Z | proposed | drift: data statistics (W=20 vs 252) and matured-label calibration z (n=40, 2.5), 2-event persistence; thresholds not yet frozen | PSI; KS; performance only; data only | data checks react before labels; label check measures actual error | evidence/phase1/explore.txt; data detector is weak | pending |
| D007 | 2026-12-05T05:46:41Z | proposed | gate: candidate Brier <= incumbent and <= baseline+0.005 on last 60 matured labels; promote evaluated artifact; keep previous for rollback | strict improvement margin; accuracy gate; refit after gate | daily noise makes large margins unreachable; serve exactly what was tested | not yet tested | pending |
| D008 | 2026-12-05T05:46:41Z | proposed | abstain only for invalid recent data, too few rows, no model, or features beyond 10 training standard deviations | abstain on any drift; never abstain | missing or abstained scored events get Brier loss 1 | docs/task specification | pending |
| D009 | 2026-12-05T05:46:41Z | proposed | deterministic agent policy, SQLite state, local mock; no LLM | LLM agent; Airflow | reproducible, no paid keys, restart-safe | not yet tested | pending |
| D010 | 2026-12-05T05:46:41Z | proposed | Compose services app, mlflow, prometheus, alertmanager, grafana; DVC remote as committed directory; images on ghcr.io | cloud DVC remote; separate trainer service; Docker Hub | no extra credentials; fits 7.6 GB | not yet tested | pending |

## Implementation log

| Step | Reason | Commands | Observed result | Evidence | Commit |
|---|---|---|---|---|---|
