# suite-contracts-v1 execution agreement for vips

Status: draft for operator dispatch

## Goal and exclusions

Keep all native calls and expose the [paired contract](handoff.md).
Do not grant routes or permit removal. Use synthetic inputs only.

## Requirements

### R1. Discover the complete local contract

- Basis: documented in mcp-suite-contracts S2 and S3 and the supplied
  [request and response](fixtures/discovery.json).
- Example: `capabilities({"contract_version":1,"tool":"capabilities","limit":20})`
  returns one vips descriptor. An empty request keeps the native result.
  Reject a stale cursor and a schema change with the same version.
- Acceptance check: `tests/test_suite_discovery.py` and
  `tests/test_tool_contract.py`. Test all pages, filters and legacy calls.

### R2. Preserve native behavior and enforce the handoff

- Basis: documented in mcp-suite-contracts S3, S4 and S6 and
  [the handoff](handoff.md). The signatures there are proposed additions
  for this wave. The operator must resolve any conflict before dispatch.
- Example: use input_path and output_file for convert_image.
  Keep lossless_checked metadata-free and metadata_policy set to
  sidecar_required. A profile choice cannot prove preservation.
  Reject a failed item as an input. Reject a pair across two roots.
- Acceptance check: `tests/test_suite_discovery.py`, `tests/test_webp_pixels.py`
  and the unchanged checked WebP and long GIF tests in
  `tests/test_core_workflows.py`.

### R3. Check pixels after the final write

- Basis: documented in mcp-suite-contracts S6 and the pixels member of
  [the proof schema](fixtures/webp-proof.schema.json).
- Example: compare an upright, unprofiled JPEG or PNG still with the
  final lossless WebP. Check all RGBA8 samples including transparent RGB.
  Reject altered samples, motion, animation, invalid structure, ICC,
  rotation and incomplete reads. Keep page zero of a long GIF available
  for inspection only. Keep the 32-page limit for decoding and export.
- Acceptance check: `tests/test_webp_pixels.py` and the original
  `test_checked_webp_requires_all_samples` in `tests/test_decode.py`.

## Constraints and assumptions

Use [the examples](fixtures/webp.json) as interface fixtures. They cannot
prove a native conversion. Check actual bytes with installed backends.
Use the existing filesystem policy and resource limits. Keep raw values
and approvals private. Fail closed on missing evidence.

## Domain challenge

A matching pixel digest with a valid source record and only a matching
title contradicts the confirmed S6 rule for complete proof. The parent
requires `hold`. A failed read cannot establish absence.

## Delegated authority

Edit only the named paths and step evidence. The only permitted edits
to existing tests are the exact catalog additions listed in the steps.
Preserve every existing assertion and negative case.
Never change grants, controls, gates, workflows or other repositories.

## Acceptance and evidence

Protect every check named above and each full gate command. Run the
combined full level in `test-levels.toml` including
`bash scripts/test_docker.sh`. Record evidence per step. A skip or
missing backend cannot establish success.

## Escalate when

Record a conflict, required scope change or impossible protected check
in Resume notes. Ask the operator for an amendment. Fix failures in scope.

## Exceptions and retirements

None. Require a separate decision for a test or documentation error,
a withdrawn requirement or a tolerated violation. Use the repository
exception record for an approved violation. Keep the original rule.
