# Audit record

base-commit: cab7716bb180511e334f4aaba2e470dd4ba6efc5
python-version: 3.12.3
suite-command: bash scripts/test_docker.sh
id-format: unittest-verbose
runs: 3
ci-command: context.yml: python3 scripts/check_context.py
ci-command: context.yml: python3 scripts/secret_guard.py --tracked
ci-command: context.yml: python3 scripts/secret_guard.py --range "$BASE_SHA..$HEAD_SHA"
ci-command: context.yml: python3 scripts/secret_guard.py --tracked
ci-command: context.yml: python3 scripts/secret_guard.py --range "$BASE_SHA..$HEAD_SHA"
ci-command: context.yml: python3 scripts/check_context.py
ci-command: context.yml: python3 scripts/plan_preflight.py --all
ci-command: context.yml: bash scripts/test_docker.sh
run-1-seconds: 71.7
run-1-exit: 0
run-1-ids: none
run-1-id-hash: none
run-2-seconds: 62.0
run-2-exit: 0
run-2-ids: none
run-2-id-hash: none
run-3-seconds: 62.2
run-3-exit: 0
run-3-ids: none
run-3-id-hash: none
report-split: yes
report-split-action: the Declare step writes the runner report to its own stream, with the same discovery and exit status
collect-refused: inventory does not match the suite summary: tests parsed 41, summary 51
collect-refused: inventory does not match the suite summary: tests parsed 41, summary 51
collect-refused: inventory does not match the suite summary: tests parsed 41, summary 51
median-seconds: 62.2
ids-equal: unknown
result: fail (ids not read)

## Notes

- Hosted CI runs `bash scripts/test_docker.sh`. It runs `python -m unittest discover -s tests -v` in the container. All six files in `tests/` match the discovery pattern. No test is outside hosted CI.
- The three runs passed (exit 0). The runner could not read the IDs, because the logs of the server interleave with the report (41 tests parsed, 51 in the summary). This is the `report-split: yes` case. The step `p02-declare` fixes it.
- The first audit try ran on the commit before the index entry of this plan. The container check `build_indexes.py` failed (exit 1). The audit reads the committed state, so the index change was committed first (`cab7716`). The record is from the second try.
- The record file is the tool output. It was written with the Write tool, because `cp` from the scratch directory was refused.
