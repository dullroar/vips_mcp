# HEIC decoder check

Status: approved (by the repository owner, 2026-12-30)

## Goal and exclusions

Bound decoder checks within one `review_images` request. Preserve access
checks, decoder priority, public schemas and resource limits. Do not share
state across requests.

## Requirements

### R1. Attempt one check per review with eligible HEIC input

The `review_decoder` docstring in `mcp_tools/boundary.py` documents one check
after authorization. The owner confirmed that a failed attempt counts.
The [tool reference](../../../docs/tool-reference.md) describes the earlier retry
behavior. Update it when the implementation passes.

For two eligible HEIC rows, force the first decoder check to fail with
`native_failure`. Expect one attempt, an explicit failure for each HEIC row
and a null `heic_decoder`. A denied input must never start a check. A valid
JPEG must still succeed. A new request can try again.

## Domain challenge and assumptions

A transient failure could clear before the next row. The owner accepted
recovery on the next request to bound work within this request.
A completed check that finds no decoder remains a distinct result.

## Delegated authority

Change only the files in [01-probe-failure](./steps/01-probe-failure.md).
Preserve the gate and all existing assertions. This plan grants no authority
to push or publish changes.

## Acceptance and evidence

Protect the denial and unavailable decoder cases in
`SparseReview.test_heic_probe_once_and_denials` and the other checks in
`tests/test_decode.py`. Add the mixed request and second request checks in R1.
Run `python3 -m unittest discover -s tests -p test_decode.py`, then
`python3 scripts/check_context.py` and `bash scripts/test_docker.sh`.
Record the candidate, date, commands and results in the step evidence.

## Escalate when

Report the specific decision if requirements conflict, scope must expand,
public error semantics must change or a protected check cannot pass as written.
No exceptions or check retirements are approved.
