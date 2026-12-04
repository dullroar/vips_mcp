---
id: 04-expanded-workflows
status: done
depends_on: [03-core-workflows]
touches:
  - server.py
  - mcp_tools/**
  - tests/**
  - requirements.txt
  - Dockerfile
  - scripts/test_docker.sh
  - docs/backend-notes.md
  - plans/sharpen-mcp/steps/04-expanded-workflows.md
lane: none
requirements: [R4]
gate: bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: gate passed 2026-11-23 (driver-verified)
claimed_by: codex cli-default
claimed_at: "2026-11-23T13:35:03Z"
---

# Deliver the expanded workflows

Implement the Expanded rows of the [catalog](../catalog.md) as distinct bounded workflows over shared server helpers. Group tests by operation family. Verify output limits, deterministic ordering, and repeat calls. Retain checks and supported behavior from earlier steps.

If a pinned backend lacks a capability, record the actual failing probe and safe alternatives. Block or obtain a documented disposition before claiming the row complete. Never expose a raw backend argument as an escape hatch. Keep documented backend capabilities true of the shipped Docker image.

## Resume notes

All 13 expanded tools use the shared request, path and worker limits.
The Docker tests call each tool through MCP stdio and check decoded
samples, dimensions, histogram bins, page selection, TIFF tags and
Deep Zoom tile layout. They also check path and schema rejection,
byte and pixel limits, output order, repeat calls and directory collisions.

On libvips 8.14.1, the Deep Zoom ZIP writer stalled when its write
callback returned an error at the byte limit. The adapter now discards
excess writes and returns `invalid_input` when the writer finishes.
The worker deadline applies while the writer runs. See the
[backend notes](../../../../docs/backend-notes.md#pages-and-pyramids).
