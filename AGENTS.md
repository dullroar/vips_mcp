# Agent contract

A FastMCP adapter over the installed libvips backend. Prefer its named tools
for local image preparation and batch work. Use the
[tool reference](./docs/tool-reference.md) to choose typed inputs and check
the expected output.

## Standing rules

- Before changing this repository's structure, read [repo-template](https://github.com/dullroar/repo-template) and [ralph-looper](https://github.com/dullroar/ralph-looper). Account for their layout, plan format, generated indexes, worktree rules, and validation commands in the change.
- Do work on a branch. Use a separate worktree and branch for each Ralph step. Do not commit directly to `main`.
- Write in Simplified Technical English. Use short sentences, active voice and consistent terms.
- Do not weaken the controls. You may run the local checks at any time. CI runs them in all cases. Do not change or disable the controls, the pin (`scripts/controls-requirements.txt`), `controls.toml` or the workflows to make an unrelated task pass. The driver checks the gate and `touches` of each step. A change to the gate or a file outside `touches` fails the step. Send each piece of work to the cheapest executor that can do it, and let the gate decide if the work is done. The full policy is at https://github.com/dullroar/ralph-looper/blob/main/docs/routing.md.

<!-- BEGIN SHARED IMPLEMENTATION RULE -->
## Implementation rule

Before planning or changing code, confirm the need and trace the callers and data. Choose a solution in this order: existing repository code, standard library or platform features, installed dependencies, then a small complete implementation. Justify each new dependency, abstraction or option with a current requirement. Remove obsolete code when the contract permits it. Preserve security, accessibility, validation, error handling, correctness and effective tests.
<!-- END SHARED IMPLEMENTATION RULE -->

## Load context in this order

1. Read this file.
2. Read the short indexes in full. See [README.md](./README.md), [docs/README.md](./docs/README.md), [memory/AGENTS.md](./memory/AGENTS.md), [plans/AGENTS.md](./plans/AGENTS.md) and [scripts/AGENTS.md](./scripts/AGENTS.md).
3. Match the task against the routing entries in each index and open only matching documents.
4. For a large file, search its headings and read only the relevant ranges.
5. Stop loading when the decision, intended files, constraints and validation method are known.

User instructions take precedence over repository guidance. When sources conflict, prefer: user
instruction, this file, `docs/design/`, the named plan, domain documentation and references,
`memory/`, implementation and tests, historical notes.

## Context ownership

- Universal rules belong here.
- Architectural reasons belong in `docs/design/` (one premise per file).
- Non-obvious findings that cost time to discover belong in `memory/` (one topic per file; edit the existing topic, do not append a rival).
- Execution state belongs in `plans/`; deterministic automation in `scripts/`.
- Start each routed Markdown file with `gist: "Read me when: ..."` front matter. Start each script with a `Run me when:` comment or docstring in the first 25 lines. Run `python3 scripts/build_indexes.py` to update generated index sections.

Do not duplicate a fact across layers. Correct its canonical source.

## Planned work (spec-driven)

- Work only on a named plan in `plans/<plan>/` or an explicitly identified off-plan task. Copy [plans/for-each-plan/](./plans/for-each-plan/) to start a plan. Keep the goal and loop prompt in `goal.md`, the approach in `plan.md`, the requirements in `spec.md` and the steps in `steps/`.
- Once its spec is approved, proceed through the steps without asking permission for routine work. Failed tests and dead ends inside scope: diagnose, repair, continue. Return to the user only for a new decision: contradictory requirements, scope expansion, or an action outside the spec's delegated authority.
- Acceptance checks named in the spec are protected. Never weaken, skip or delete one to get green; if one cannot pass as written, escalate.
- Parallel steps must have no dependency between them and no overlapping `touches`; if independence is uncertain, serialize. After parallel steps merge, run the spec's combined validation.
- A step is done only with recorded evidence. Keep status, evidence and resume notes in the step file. Keep logs, locks and other runtime files outside the repository.
- Retiring a rule, correcting documentation, and tolerating a known violation are different outcomes; record which one. See the [spec template](./plans/for-each-plan/spec.md).

## Test maintenance

- Load and validate reusable immutable facts once per relevant snapshot or isolated worker. Do not cache mutable inputs across requests. Keep test outputs and other mutable state local to each test. Preserve resource-checked worker and process boundaries.
- Keep independent native checks of encoded output dimensions, metadata and pixels. Check the existing assertion owner before adding a test. If an assertion is retired, map its exact owner, invariant and every consuming requirement and gate to the retained check. Keep negative and failure-path tests.
- Run `bash scripts/test_docker.sh` for the full Docker gate. It uses indexed worktree files; stage new files first. Record the exact candidate and results. For hosted evidence, identify the exact candidate and the `check` and `controls` jobs. Report skipped, missing, failed or stale checks separately; none is a pass.

## Validation

Run the smallest check that proves the change, then `python3 scripts/check_context.py` for any change to context files.

## Safety

Do not commit credentials, personal data, personal filesystem paths, private host names or sensitive record-level examples. Use placeholders and aggregate evidence. Do not push, publish, force-push or add a remote without authorization. When the user says "PR it" or runs `/prit`, that is authorization to push the current branch, open a PR, merge it and delete the merged branch (see `docs/prit.md`). It does not cover other branches, force-push or a new remote.
