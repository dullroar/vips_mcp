---
id: 01-discovery
status: done
depends_on: []
touches:
  - plans/AGENTS.md
  - server.py
  - mcp_tools/suite_advertise.py
  - mcp_tools/descriptors.json
  - tests/fixtures/discovery.json
  - tests/fixtures/webp.json
  - tests/fixtures/webp-proof.schema.json
  - tests/test_suite_discovery.py
  - mcp_tools/contracts.py
  - tests/test_tool_contract.py
lane: none
gate: python3 scripts/build_indexes.py && PYTHONPATH=tests python3 -m unittest -v test_suite_discovery test_tool_contract
requirements: [R1, R2]
test_level: full
claimed_by: codex cli-default
claimed_at: "2027-01-02T04:10:36Z"
evidence: gate passed 2027-01-02 at tree 8c93d25f8c5d (driver-verified)
---

# Serve v1 discovery and preserve native calls

## Change

Run `python3 scripts/build_indexes.py`. Check the new entry in
`plans/AGENTS.md`. Copy the portable helper and descriptors from
`fixtures/` into `mcp_tools/`. Copy the two JSON examples and proof
schema into `tests/fixtures/` (discovery.json, webp.json and
webp-proof.schema.json). Load by module location. Test without the plan.

Use the exact input and output schemas in discovery.json. Keep the
native zero-argument call. Validate the raw v1 object before coercion.
Reject nulls, extra fields, booleans as integers, partial queries
without a version and unsupported versions. Call `suite_advertise.page`
with public descriptors, all actual list_tools schema pairs and the
negotiated protocol. Use REVIEWED_PROTOCOL for direct tests only.
Check both schemas at that revision before reporting session digests.
Never create the expected digests from the live request.

Run stdio tests for every original name, role, option, unit, proof,
effect, limit and schema digest. Replay the filtered example and collect
all pages in order. Reject a changed schema at the same version, a
swapped name and stale, expired or reused cursors across queries.
Test unknown tools and an untested backend. Keep availability unknown
without a positive native probe. Check that errors and pages leak no
paths, aliases, values or credentials. Keep native calls, warnings,
error codes and partial item order. Test the handoff with the supplied
receipts. Check the public proof shapes. Reject a missing reader,
pixel-only approval and a sidecar used as embedded evidence. Test
refusal when a pair cannot use one safe input root. Keep these as
fixture tests. The parent owns workflow approval and the final decision.

Use VipsMCP.list_tools and call_tool in server.py. Update Capabilities
in contracts.py. Keep the empty call on run_job. Preserve the separate
list_image_formats probe. In test_tool_contract.py update only the
capabilities field set in SCHEMAS. Keep all exact comparisons.

## Do not change

Keep the gate, scope and existing assertions intact. Add no permissions.
Do not modify the seed fixtures or the shared filesystem policy.

## Already done by earlier steps

No earlier step. Use the supplied files and existing native tests.

## Done when

The old call and opt-in contract both work. All pages match the reviewed
roster. The new tests work in Docker discovery and outside the plan.

## Record

Record the command, result, date, revision and skips in evidence. Follow
the [goal](../goal.md) for incomplete work. Commit on the step branch.

### Evidence for 2027-01-01

Base `2b88b6a`. Implementation `218dc52acec861fe552bf5c4cf2691520409c0b4`.

- `git status --short --branch` and `git log -5 --oneline` showed a clean
  step branch at the seed. `python3 scripts/plan_preflight.py plans/suite-contracts-v1`
  reported zero errors and zero notes.
- `cat`, `head`, `sed`, `rg`, `ls`, `wc` and `git ls-files` located the
  schemas, dispatch, probes, filesystem checks and test owners.
  `printenv REPOS_ROOT RALPH_WORK` found only one variable. Neither was
  needed. `date -I` gave the date above.
- `python3 -c` probes found MCP 2.4.1 and its jsonschema dependency.
  The first context lookup raised `AttributeError` for `mcp.server.Context`.
  Inspection of the call handler confirmed `context.protocol_version`.
  The initial digest comparison found one difference in 32 tools,
  `capabilities`. The new direct call returned 20 rows and no warnings.
  `sha256sum` confirmed that all five copies match the supplied files.
- `PYTHONPATH=tests python3 -m unittest -v test_suite_discovery.Discovery`
  ran two direct tests in the sandbox. Three stdio tests timed out.
  `pgrep` found no matching process in a separate sandbox.
  `timeout 5s python3 -c 'import anyio; anyio.run(anyio.to_thread.run_sync, lambda: 1)'`
  exited 124 inside the sandbox and 0 outside. The same discovery command
  ran all five tests outside the sandbox with no errors.
- `PYTHONPATH=tests python3 -m unittest -v test_suite_discovery.WebPHandoff`
  ran four tests with no errors. These tests use synthetic receipts.
  They do not authorize transfer or verify a final file.
- The gate ran once in order. `python3 scripts/build_indexes.py` exited 0.
  `git diff -- plans/AGENTS.md` showed only the new plan entry.
  `PYTHONPATH=tests python3 -m unittest -v test_suite_discovery test_tool_contract`
  exited 0 outside the sandbox. It ran 21 tests in 8.238 seconds with
  no skips. Stdio used private temporary working directories.
- `git add` staged the ten listed files. `git diff --check`,
  `git diff --cached --check` and `python3 scripts/check_context.py`
  exited 0. `git diff --cached --stat` showed ten files.
  `git commit` recorded the implementation. The secret guard found
  no issues. `git rev-parse HEAD` and `git diff --name-only 2b88b6a HEAD`
  confirmed the revision and scope. `git grep` found no plan references
  in the runtime, discovery tests or copied examples.

No focused check was skipped. The driver owns the full level, including
`bash scripts/test_docker.sh`. Docker packaging and full regression
coverage remain unverified until the driver runs that level.

## Resume notes

(none)
