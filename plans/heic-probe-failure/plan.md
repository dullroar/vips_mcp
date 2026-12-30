---
gist: "Read me when: you handle a failed HEIC capability check during review_images."
---

# Bound failed HEIC checks within a review

## Approach

At `9f7996e`, `review_decoder` in `mcp_tools/boundary.py` updates state only
after the worker returns. The review saw two `capabilities` calls for two
HEIC rows when both raised `native_failure`. The tool reference describes
this retry. Apply [R1](./spec.md) to the request state in `review_images`.
Keep the failure state separate from the public decoder report. A completed
check with no decoder still returns a report with `selected` set to null.

## Steps and parallelism

One independent step, [01-probe-failure](./steps/01-probe-failure.md). No dependencies.

## Risks

Caching a transient failure defers recovery to the next request. Do not share exception objects, tracebacks or paths across rows. A denied file must never initiate a probe. Use the project environment with native libvips.
