# Probe record

base-commit: a8ce7e99cf5819e16443cce1a56b146bdf659e5a
python-version: 3.12.3

fixture-fault-caught-at: escalation-before-merge
fixture-fault-exit: 11
fixture-fault-merged: no

cross-fault-caught-at: regression-checkpoint
cross-fault-exit: 13
cross-fault-named-merge: 02-edit
cross-fault-expected-merge: 02-edit

exclusive-overlaps: 0
exclusive-lock-wait-ms: alpha 62255, beta 0
exclusive-duration-alone-seconds: 71.31
exclusive-duration-under-load-seconds: alpha 125.69, beta 62.23
exclusive-exits: [0, 0, 0]
exclusive-interval-source: evidence records; end = record time (UTC, precision 1 second), start = end minus the sum of the command durations
result: pass

## Notes

- Fixture fault: the command wrote the word `broken` into `tests/fixtures/plan_preflight/clean/steps/s1.md`. The escalation rules caught it before the merge.
- Cross fault: the command appended a Markdown link to a file that does not exist to `docs/prit.md`. The regression checkpoint caught it and named merge `02-edit`.
- Lock waits: the first exclusive check (alpha) waited 62255 ms for the lock. The second (beta) did not wait. The two checks did not overlap.
