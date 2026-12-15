---
id: p04-probe
status: done
depends_on: [p02-declare]
touches:
  - plans/test-levels/records/probe.md
  - plans/test-levels/steps/p04-probe.md
lane: none
requirements: [R4]
gate: test -s plans/test-levels/records/probe.md && grep -q '^fixture-fault-caught-at: escalation-before-merge$' plans/test-levels/records/probe.md && grep -q '^cross-fault-caught-at: regression-checkpoint$' plans/test-levels/records/probe.md && grep -q '^exclusive-overlaps: 0$' plans/test-levels/records/probe.md && grep -q '^exclusive-lock-wait-ms: ' plans/test-levels/records/probe.md && grep -q '^exclusive-duration-alone-seconds: ' plans/test-levels/records/probe.md && grep -q '^result: pass$' plans/test-levels/records/probe.md && python3 scripts/build_indexes.py --check && python3 scripts/plan_preflight.py plans/test-levels && python3 scripts/check_context.py && git diff --check
claimed_by: ""
claimed_at: ""
evidence: "Gate command of this step passed on 2026-12-14. Probe result: pass (both faults caught as planned, 0 overlaps). See Resume notes."
---

# Inject two faults and run two exclusive checks at the same time

## Change

- Find the runner as in `p01-audit`. Check that `plans/test-scheduling/pilot/probe.py` exists there.
- The tool needs a regression command. If `test-levels.toml` has no regression level, set this step `blocked` and write the reason in "Resume notes". The owner decides.
- Choose the fault commands from the target. They change tracked files in a scratch clone only.
  - `--fixture-break`: a command that breaks the shared fixture (for example, it writes invalid content in `--fixture-file`).
  - `--cross-file` and `--cross-break`: a file that a test of the regression level depends on, and a command that breaks it so that the regression command fails. A focused check of the marker line still passes. The cross-file must not match an `escalate` rule, else the first check catches it.
- Run the tool. The exclusive checks use the full command of the declaration, so Docker runs there too.
  `python3 -I <runner>/plans/test-scheduling/pilot/probe.py --target . --fixture-file <F> --files <F1> <F2> --fixture-break "<cmd>" --cross-file <G> --cross-break "<cmd>" --out <scratch>/probe.md --scratch <new empty directory>`
  The tool reads the committed state, so commit your work first.
- Copy the record to `plans/test-levels/records/probe.md`. Do not edit a line. Add a section `## Notes` with the fault commands that you used and the lock waits in plain words.
- If a fault is not caught at the planned point, the tool exits 1. Do not change the tool or the fault to hide it. Set this step `blocked` and write the record lines in "Resume notes".

## Do not change

- The tools of the runner and any file of the target.
- A line of the record.

## Already done by earlier steps

- p02: the declaration. The levels and the escalate rules exist.

## Done when

- The gate passes.
- Record the revision, the command and the result in "Resume notes".

## Record

Set `status: done`. Fill `evidence` with the gate command, the result and the date.
If you cannot finish, write "Resume notes" below. Keep the status `in_progress`.

Worker note (orchestrator): read `RALPH_RUNNER`, `REPOS_ROOT` and `RALPH_WORK` with `env` or `python3 -c "import os; print(os.environ.get('RALPH_RUNNER'))"`, then write the literal path into each later command. The agent allowlist refuses `printenv`, commands that expand a variable such as `$RALPH_RUNNER`, and `ls`, `mkdir` or `cd` on paths outside this worktree. `python3 <literal path>/plans/test-scheduling/pilot/<tool>.py ...` is allowed, and the tools make their own scratch directories. A refused command is not a refused Bash: try the allowed form before you report `blocked`.

## Resume notes

Operator amendment 3: attempt 3 was blocked by two causes, both fixed outside this step.

- The exclusive probe added commands to `levels.full.commands`, so the parity test failed. The runner has a repaired probe now (parent step 14c): it reads each check from the evidence records and never changes `test-levels.toml`.
- The cross fault: no regression command reads `scripts/check_links.py` (the context check runs the pinned library), and a break command that contains a Markdown link puts that link into the fixture plan's own step file, so the link check fails before step 02. The operator verified this cross fault in a scratch run (caught at the regression checkpoint, merge `02-edit` named): `--cross-file docs/prit.md --cross-break "printf '%s(./%s.md)\n' '[probe]' no-such-file-probe >> docs/prit.md"`. Use it. The text must not contain `](`.

Attempt 4 result:

- Revision probed: `a8ce7e99cf5819e16443cce1a56b146bdf659e5a`.
- Command: `python3 -I <runner>/plans/test-scheduling/pilot/probe.py --target . --fixture-file tests/fixtures/plan_preflight/clean/steps/s1.md --files tests/fixtures/plan_preflight/clean/steps/s1.md docs/prit.md --fixture-break "printf 'broken\n' > tests/fixtures/plan_preflight/clean/steps/s1.md" --cross-file docs/prit.md --cross-break "printf '%s(./%s.md)\n' '[probe]' no-such-file-probe >> docs/prit.md" --out <scratch>/probe.md --scratch <new dir>`
- Result: `probe pass`. Fixture fault caught at `escalation-before-merge`. Cross fault caught at `regression-checkpoint`, merge `02-edit`. Overlaps: 0.
- Record copied unchanged to `plans/test-levels/records/probe.md`, with a `## Notes` section added.

Keep the fixture fault of attempt 3 (`--fixture-file tests/fixtures/plan_preflight/clean/steps/s1.md`); it was caught as planned. Do not change the tool, the declaration or a test.
