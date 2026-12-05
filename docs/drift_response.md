# Drift response plan

Status (D037-D039): **partly built.** Built and tested: alert naming and episodes, immediate retraining, the gate (step 5), probation with rollback (step 7). Not built: the guard (2), candidate set and selection window (3, 4), follow-ups (6) and reframing. The detector missed its targets. 
As built: training runs in a background thread; an alert episode closes at the first event below threshold or after 20 events; the fallback during probation is the last proven model. The rollback false-trigger target (at most 10% of no-drift runs) was **not measured**.

## What the specification requires
Every new actionable alert starts retraining automatically; a blocked retrain is recorded and resumed; a candidate serves only after passing fixed checks; a failing one never replaces the incumbent; triggers, results and decisions are recorded; events are still answered within the deadline or with a justified abstention.

## The problem a plain "alert, retrain, gate" loop leaves open
1. A chronological gate holds out the newest labels, so the first candidate has hardly seen the new regime.
2. Labels arrive one per event, so adaptation is blind at the moment of the alert.
3. A 60-label gate is noisy: it can promote a model that then does worse.
4. Different kinds of change call for different remedies.

## Response, in order
**0. Rule out bad data.** Invalid rows are a data-quality event, never drift. They are excluded from every statistic.

**1. Name the change.** The alert records which statistic fired: `VOLATILITY`, `RETURN_MEAN`, `VOLUME`, `CALIBRATION` (matured labels) or `BASIS_BREAK` (close-to-close move above 60%). One alert episode per type; simultaneous types share one retrain.

**2. Guard while the model is unproven.** The served probability is damped toward the causal base rate b (the specified baseline): `p = b + lambda * (p_model - b)`, lambda = 0.5 while an episode is open and no candidate has been promoted, otherwise 1. Raw and served probabilities, lambda and b are all logged. It cannot push a probability past what the model said, and it limits Brier loss against the baseline when the model is wrong about a new regime. `BASIS_BREAK` abstains with `DRIFT_UNSAFE`.

**3. Retrain immediately, with a small candidate set declared in advance** (same logistic family):

| Candidate | Training data | Aimed at |
|---|---|---|
| standard | trailing 500 labels | confirming the incumbent recipe |
| recent | trailing 252 labels | a changed relationship |
| weighted | trailing 500, half-life 126 | gradual change |
| recalibrated | incumbent with refitted intercept | calibration drift |

**4. Select and gate on different data.** Candidates train on rows before both windows. The best is chosen on a **selection window** (60 labels), then judged once on a later **gate window** (60 labels) it was not chosen on. This needs 252 + 60 + 60 matured labels; with fewer, the attempt is recorded as blocked and retried.

**5. Gate (unchanged from D007).** Brier(candidate) <= Brier(incumbent) and <= Brier(baseline) + 0.005; probabilities finite in [0.05, 0.95]; reloaded artifact gives identical output. Otherwise reject: the incumbent keeps serving and the guard stays on.

**6. Follow up as the new regime matures.** Re-run steps 3 to 5 after 20 and 40 further matured labels of the episode, because only then do the windows contain much post-change data.

**7. Probation and automatic rollback.** The replaced model is shadow-scored on the same events. If, after 20 matured labels, the promoted model's Brier is worse than the shadow's by more than 0.01, the previous model is restored and the rollback recorded. No second rollback to the rejected model.

**8. Close the episode** when the statistic stays below threshold for 5 events, or after 20 sessions. Only then can the same type alert again.

Throughout: training runs in a separate process, prediction never waits for it, and episode state, pending retrains and the shadow model survive restarts.

## Reframing: when retraining the same way is not enough
**Triggers** (any one, within an episode): two consecutive retrain attempts rejected by the gate; a probation rollback; or the serving model's Brier over the last 40 matured labels worse than the baseline by more than 0.01.

**Action:** the next retrain adds a second candidate set, declared in advance, that changes how the problem is modelled rather than only which rows are used:

| Reframed candidate | Change | When it should help |
|---|---|---|
| volatility view | only volatility, range and gap features | the change is in risk, and direction features add noise |
| price-only view | volume features removed | volume level or reporting has shifted |
| volatility-scaled | returns divided by trailing 20-day volatility | the scale of moves changed but not their pattern |
| prior only | intercept-only logistic model on the last 120 labels | no feature carries signal any more |

**Rules**
- The target (next close higher than this close), the output contract and the gate do not change. A reframed candidate is selected and gated exactly like any other.
- Nothing is invented at run time: features and candidates are fixed in the submitted source, so replay stays frozen and auditable.
- The record names the trigger and the framing tried. A promoted reframed model gets the same probation and rollback.
- If all reframed candidates fail, the incumbent keeps serving with the guard on, and the episode is marked `unresolved`.

**Test before adoption:** a synthetic case in which two ordinary retrains are rejected must trigger reframing; on the no-drift control it must trigger in at most 5% of runs.

## Alternatives considered
| Option | Why not |
|---|---|
| retrain and always deploy | no protection against a worse model |
| retrain only, no guard | leaves the weakest period unprotected |
| abstain while drifting | a missing scored forecast costs Brier 1 |
| online updating every event | hard to gate, version and roll back |
| select and gate on one window | the gate would be optimistic |
| gate on interleaved or random rows | breaks chronology |
| different model family per drift type | too little data and time to validate |

## Targets, fixed before any test
Detector (D015): control alarms at most 10% of 40-event runs; volatility and mean shift detected at least 70%; volume at least 60%.
Guard: on development data, damping changes no-drift mean Brier by at most +0.0005 and does not increase it under synthetic drift; otherwise lambda stays 1.
Rollback: fires in at most 10% of no-drift control runs.
Mechanics (tests): one promoted and one rejected candidate, a blocked-then-resumed retrain, a rollback, and restart in the middle of an episode.

Synthetic series are always labelled synthetic. Development rows only; the holdout is never used here.

## Limits
Replay may be too short for steps 6 and 7 to fire. The gate and probation samples are small, so decisions are noisy. The model has no demonstrated skill to begin with; this plan limits damage and keeps an audit trail rather than promising recovery.
