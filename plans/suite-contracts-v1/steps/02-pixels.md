---
id: 02-pixels
status: pending
depends_on: [01-discovery]
touches:
  - mcp_tools/contracts.py
  - mcp_tools/boundary.py
  - mcp_tools/worker.py
  - tests/test_webp_pixels.py
  - mcp_tools/descriptors.json
  - tests/test_suite_discovery.py
  - tests/test_tool_contract.py
lane: none
gate: PYTHONPATH=tests python3 -m unittest -v test_webp_pixels test_suite_discovery test_tool_contract test_core_workflows.CoreWorkflowsTest.test_checked_webp test_core_workflows.CoreWorkflowsTest.test_long_gif_inspection test_decode.Integrity.test_checked_webp_requires_all_samples
requirements: [R2, R3]
test_level: full
claimed_by: ""
claimed_at: ""
evidence: ""
---

# Verify the final WebP in a fresh worker

## Change

Match the host policy. The new private operation has a 1800 second timeout.

Add only `verify_webp_pixels` from [the handoff](../handoff.md).
Register a strict two-file request in TOOLS. Use boundary.locate,
snapshot and invoke_worker under one scope, scratch budget and deadline.
Use separate stems. Reject wrong hashes, changed files, links, extra
options and different roots before accepting results. Write no output.

Reuse select_page, rgba_samples and verify_samples. Keep save_still_webp
and its exact, metadata-free checked encoding. Reopen the final files
with libvips independently of the Pillow encoder. Require complete
structure, lossless VP8L, one frame, upright orientation and unprofiled
sRGB. Reject lossy encoding even when the samples match. Compare width,
height and all straight RGBA8 bytes in row order before transforms.
Include RGB under zero alpha. Hash the same bytes and check the sample
count. Report real versions and distinguish staged and final results.

Add only the new SCHEMAS entry and its exact common-field setup in
test_tool_contract.py. Keep all filesystem fields and closed schemas.
Add a reviewed private read descriptor and a fixed digest for the new
schema. Extend discovery tests only for this addition. Exercise the
real tool over stdio with a synthetic tagged final WebP. Change one
transparent RGB value, alpha, dimensions, orientation, profile, hash
and frame count separately. Reject truncated, animated, over-budget
and post-write changes. Test unavailable readers and missing approval.
Preserve the page-zero GIF inspection exception and the 32-page limit.

## Do not change

Keep the gate, scope and existing assertions intact. Add no permissions.
Do not modify the seed fixtures or the shared filesystem policy.

## Already done by earlier steps

01-discovery supplies the roster, proof examples and discovery tests.

## Done when

Only an exact final match supplies pixels with full coverage. A staged
match cannot approve the file. Existing checked WebP and long GIF tests
still run unchanged.

## Record

Record the command, result, date, revision and skips in evidence. Follow
the [goal](../goal.md) for incomplete work. Commit on the step branch.

## Resume notes

(none)
