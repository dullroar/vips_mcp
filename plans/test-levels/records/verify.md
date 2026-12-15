---
gist: "Read me when: you need the result of the full-level check of the pilot."
---

# Verify record

verified-head: aa38718b55131ed47d420a55728e028b865e6b1b
runner-commit: 4162044395e9462b2be3dc353fada4c81501f4a9
verdict: fresh

The head holds the steps p01 to p04. The check ran in a fresh clone of the step worktree. The clone is in `<scratch>/fresh`. The runner is in `<runner>`. The runner has `lib/levels.py`, `lib/checkpoint.py` and `lib/evidence.py`.

## Commands and results

| Command | Result |
| --- | --- |
| `git clone <worktree> <scratch>/fresh` | Clone at `aa38718b55131ed47d420a55728e028b865e6b1b`. The tree was clean before the clone. |
| `python3 -I <runner>/lib/levels.py validate test-levels.toml` | `levels: ok` |
| `python3 -I <runner>/lib/checkpoint.py check <scratch>/fresh test-levels <scratch>/rt/fresh/test-levels <verified-head> --level full` | `CHECK PASSED: full at aa38718b5513 tree bd2f4dcb5298` |
| `python3 -I <runner>/lib/evidence.py status <scratch>/fresh test-levels <scratch>/rt/fresh/test-levels` | `verdict fresh: all conditions hold`; 0 commits since the last fresh record |

## Time of the full level

Total 69.1 seconds. The exclusive lock wait was 0.0 seconds. The load average was 0.85.

| Command of the level | Seconds |
| --- | --- |
| `python3 scripts/secret_guard.py --tracked` | 0.2 |
| `python3 scripts/check_context.py` | 0.3 |
| `python3 scripts/plan_preflight.py --all` | 0.0 |
| `bash scripts/test_docker.sh` | 68.6 |

## Test IDs

From `evidence.jsonl`, the `ids` object: passed 59, failed 0, skipped 0, duplicate 0. The ID digest is `97f190de88b0181ec6f308c37f5bad00670604139da5723ef9aabb5c8f763b08`.

## Checks of the target

The full level includes the existing checks of the target. All passed in the clone: the secret guard on tracked files, the context check, the preflight of all plans, and the Docker suite (`scripts/test_docker.sh`).

## Skipped checks and remaining risk

- Skipped test IDs: none (0 skipped).
- Not run: hosted CI on the exact head. This check did not run `python3 scripts/secret_guard.py --range` (declared `ci_only`). Next verification: read the `check` and `controls` jobs of CI for the merge candidate.
- The Docker suite used the host daemon. A different daemon or image cache can change the time. It cannot change the test IDs.
- The parity test and the other gate commands of this step ran in the worktree. See the step file for their results.
