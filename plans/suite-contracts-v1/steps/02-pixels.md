---
id: 02-pixels
status: done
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
claimed_by: codex cli-default
claimed_at: "2027-01-02T04:23:06Z"
evidence: gate passed 2027-01-02 at tree db7941c8a8ad (driver-verified)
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

### Evidence for 2027-01-01

Base `6a85b0aa61fa6abdcbf6dff656c88d4e5dbfcb91`.
Implementation `fd9d0549f8c74a762ff8c705ad2d4a96e65e0fc3`.
Gate tree `d266ed97a32cdb43ed5a37f3458436edf0b208b3`.

- `git status --short --branch` and `git log -5 --oneline` showed a clean
  step branch after 01-discovery. `date -I` gave the date above.
  `python3 scripts/plan_preflight.py plans/suite-contracts-v1` reported
  zero errors and zero notes.
- `cat`, `ls`, `head`, `tail`, `sed` and `rg` located the contract, the
  filesystem scope, the worker and the test owners. The initial memory
  search found no entry. `python3 -c` probes confirmed pyvips 3.2.0,
  libvips 8.15.1, Pillow 13.0.0 and WebP 1.6.0. They also showed the new
  live schema and computed the fixed schema and descriptor digests.
  The reviewed protocol was `2025-11-25`.
- `timeout 5s python3 -c "import anyio; anyio.run(anyio.to_thread.run_sync, lambda: 1)"`
  exited 124 in the sandbox and 0 outside it. Stdio tests ran outside
  the sandbox with synthetic images in private temporary directories.
- `PYTHONPATH=tests python3 -m unittest -v test_webp_pixels` ran the
  first seven tests without errors.
  `PYTHONPATH=tests python3 -m unittest -v test_webp_pixels.WebpPixels.test_change_during_worker test_webp_pixels.WebpPixels.test_unavailable_reader_and_short_read`
  ran two tests without errors.
- `PYTHONPATH=tests python3 -m unittest -v test_webp_pixels.WebpPixels.test_invalid_structure_with_matching_hashes`
  first exited 1. libvips returned all pixels from a PNG with a valid
  chunk checksum and an incomplete zlib trailer. A bounded check now
  requires the end of the compressed stream. The same test then exited 0.
  `PYTHONPATH=tests python3 -m unittest -v test_webp_pixels test_suite_discovery.Discovery.test_stdio_catalog`
  ran nine tests without errors.
- `git add` for the seven listed files and `git write-tree` each exited
  128 in the sandbox. The worktree index was read-only. Both commands
  exited 0 outside it. `git diff --check`, `git diff --cached --check`
  and `git diff --exit-code` exited 0 after staging. `git diff`,
  `git diff --stat` and `git diff --cached --stat` showed the intended edits.
- The exact gate ran once before the implementation commit.
  `PYTHONPATH=tests python3 -m unittest -v test_webp_pixels test_suite_discovery test_tool_contract test_core_workflows.CoreWorkflowsTest.test_checked_webp test_core_workflows.CoreWorkflowsTest.test_long_gif_inspection test_decode.Integrity.test_checked_webp_requires_all_samples`
  exited 0. It ran 32 tests in 21.939 seconds with no skips. These
  included a tagged final WebP, a staged check without approval, a
  metadata-only change, a lossy match, and the original GIF and checked
  WebP tests. Only the host can check the saved approval.
- `git commit` recorded the implementation. The secret guard found
  no issues. `git rev-parse HEAD HEAD^{tree}` and
  `git diff --name-only 6a85b0a HEAD` confirmed the candidate and scope.
- For the step record, `python3 scripts/check_context.py` and
  `git diff --check` exited 0. `git status --short --branch` showed
  only this file. `git add plans/suite-contracts-v1/steps/02-pixels.md`
  and `git commit` save the evidence separately for driver review.

No focused check was skipped. The driver runs the full level, including
`bash scripts/test_docker.sh`. Full regression and Docker packaging
remain unverified until that run.

## Resume notes

(none)
