---
id: 01-probe-failure
status: pending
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
evidence: ""
---

# Bound failed HEIC checks within a review

## Change

Add a forced worker failure case beside SparseReview.test_heic_probe_once_and_denials. Exercise mixed authorized, denied, JPEG and repeated HEIC rows and a second request. Keep the result of the first attempt in request-local state. Return the appropriate row error without exposing private details. Update the guide only after the implementation passes.

## Do not change

No changes to public schemas, access checks, decoder priority, limits or caching across requests. Preserve existing checks and the gate.

## Done when

A forced worker failure on two eligible HEIC rows causes one probe and two explicit row errors. JPEG processing still works. A later request can probe again.

## Resume notes

No implementation yet.
