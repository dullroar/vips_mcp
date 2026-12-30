---
id: 01-probe-failure
status: done
depends_on: []
touches:
  - mcp_tools/boundary.py
  - tests/test_decode.py
  - docs/tool-reference.md
lane: none
gate: python3 -m unittest discover -s tests -p test_decode.py
requirements: [R1]
claimed_by: ""
claimed_at: ""
evidence: "R1 passed on 2026-12-30 at tree 2ee7164d163658a9e5d790212e0ef9459a53cc96. See results below."
---

# Bound failed HEIC checks within a review

## Change

Add a forced worker failure case beside SparseReview.test_heic_probe_once_and_denials. Exercise mixed authorized, denied, JPEG and repeated HEIC rows and a second request. Keep the result of the first attempt in request-local state. Return the appropriate row error without exposing private details. Update the guide only after the implementation passes.

## Do not change

No changes to public schemas, access checks, decoder priority, limits or caching across requests. Preserve existing checks and the gate.

## Done when

A forced worker failure on two eligible HEIC rows causes one probe and two explicit row errors. JPEG processing still works. A later request can probe again.

## Results

On 2026-12-30 the new test failed on the original code at `f88926f`.
It counted two probes instead of one. The implementation, tests and guide
at the tree above passed these checks in order.

- `python3 -m unittest discover -s tests -p test_decode.py` passed all 4 tests.
- `python3 scripts/check_context.py` passed all checks.
- `bash scripts/test_docker.sh` passed all 77 tests with no skips.

The denied input alone caused zero probes. The mixed review made one
attempt. Both accepted HEIC rows reported `native_failure`, the decoder
report stayed null and the JPEG succeeded. A new review checked again
and returned a completed report with no decoder selected.

## Resume notes

R1 is complete. All prior assertions and gates remain in place.
