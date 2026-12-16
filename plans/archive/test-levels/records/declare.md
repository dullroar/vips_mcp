---
gist: "Read me when: you need the result of the declaration check of the pilot."
---

# Declare record

runner-commit: d6330bd73ebfad28cdc2c0018b363fe3f08a5f11
validator: ok
full-level: passed
ids-equal-to-audit: yes
regression: python3 scripts/check_context.py && python3 scripts/secret_guard.py --tracked && python3 scripts/plan_preflight.py --all, about 0.4 seconds in total (0.22, 0.16 and 0.03 seconds)

## Commands

Head of the check: `63dc109`. `<runner>` is the runner checkout. `<scratch>` is a scratch directory.

- `python3 -I <runner>/lib/levels.py validate test-levels.toml` printed `levels: ok test-levels.toml`.
- `python3 -I <runner>/lib/checkpoint.py check . test-levels <scratch>/rt2/test-levels 63dc109 --level full` ended with `CHECK PASSED: full at 63dc10927ebc`. Total 71.8 seconds. The Docker suite took 71.4 seconds.
- `python3 -I <runner>/lib/suite_ids.py compare <scratch>/audit-run2/run1.tsv <scratch>/rt2/test-levels/ids/<tree>-full.tsv` printed `equal: 59 IDs before, 59 IDs after`.
- `python3 -I <runner>/plans/test-scheduling/pilot/audit.py --target . --suite-cmd "bash scripts/test_docker.sh" --out <scratch>/audit2.md --scratch <scratch>/audit-run2 --keep` printed `audit pass`. Median 62.2 seconds, 59 IDs in each of three runs.

## Notes

- The report split is fixed in `scripts/test_docker.sh`. The runner report goes to a file in the container and prints after the suite. Discovery (`discover -s tests -v`) and the outer command are the same.
- The first full-level check failed. The runner does not skip a `ci_only` command. The command `secret_guard.py --range` was in `commands`. It is now only in `ci_only`. The parity test checks this.
- The parity test adds one test, so the audit ran again on the final suite (59 IDs).
- `escalate` rules have no command, so no rule command needed a base-commit run.
- `tests/conftest.py` and `tests/__init__.py` do not exist, so no rule names them.
