# Measure record

base-commit: 25b53c137ba91faedab391560d18e9e53adf13d5
python-version: 3.12.3
baseline-runner-commit: 2791d4af56684bdeb22976959b17341b9b688ea6 (full arm: the old runner, no declaration)
full-commands: python3 scripts/secret_guard.py --tracked && python3 scripts/check_context.py && python3 scripts/plan_preflight.py --all && bash scripts/test_docker.sh
regression-commands: python3 scripts/check_context.py && python3 scripts/secret_guard.py --tracked && python3 scripts/plan_preflight.py --all
steps: 6 script steps, step 03 changes the shared fixture tests/fixtures/plan_preflight/clean/steps/s1.md
regression-every: 3

| arm | repeat | exit | steps done | full runs | regression runs | seconds |
| --- | --- | --- | --- | --- | --- | --- |
| full | 1 | 0 | 6/6 | 6 | 0 | 413.46 |
| full | 2 | 0 | 6/6 | 6 | 0 | 410.13 |
| full | 3 | 0 | 6/6 | 6 | 0 | 409.55 |
| new | 1 | 0 | 6/6 | 3 | 2 | 215.91 |
| new | 2 | 0 | 6/6 | 3 | 2 | 215.4 |
| new | 3 | 0 | 6/6 | 3 | 2 | 216.63 |

new-runs-repeat-1: full acceptance 1, full escalation 2, regression checkpoint 2
new-runs-repeat-2: full acceptance 1, full escalation 2, regression checkpoint 2
new-runs-repeat-3: full acceptance 1, full escalation 2, regression checkpoint 2

median-full: full runs 6, regression runs 0, seconds 410.13
median-new: full runs 3, regression runs 2, seconds 215.91
full-run-reduction-percent: 50.0
median-faster: yes
acceptance-ids-equal: yes
criterion-7: met
hosted-ci: not measured by this tool

## Notes

- Criterion 7 is met: the new schedule runs 3 full runs and 2 regression runs, and the old schedule runs 6 full runs.
- The Docker suite dominates the time of a full run (about 68 seconds each), so each full run avoided saves most of the time.
- The regression runs take under one second each.
- Hosted CI time is not measured.
