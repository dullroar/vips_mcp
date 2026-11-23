---
id: 02-tool-boundary
status: done
depends_on: [01-backend-evidence]
touches:
  - server.py
  - mcp_tools/**
  - requirements.txt
  - Dockerfile
  - .dockerignore
  - scripts/test_docker.sh
  - scripts/AGENTS.md
  - .github/workflows/context.yml
  - tests/**
  - plans/sharpen-mcp/steps/02-tool-boundary.md
lane: none
requirements: [R2]
gate: test -s tests/test_tool_contract.py && bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: "The unchanged gate passed. Eight tests passed in the offline Docker container, including real MCP stdio discovery and resize."
---

# Enforce the FastMCP tool boundary

Remove `vips_passthrough` and every `extra_args` field. Replace free-form loader/saver/operator parameters and filename option suffixes with explicit fields and finite profiles. Keep the supported workflows behind existing names where possible, including conversion, resize, thumbnail, rotate, flip, profile handling, and inspection.

Keep the supported workflows reachable through the existing entry point. Declare precise tool schemas and deterministic error mapping. Test exact tool discovery, verify removal of passthrough names, and reject unknown fields and unsupported enum values before any native invocation. Update the existing smoke contract to reflect intentional changes.

Use the host and Docker entry points already documented for this repository. Keep all fixtures synthetic, small, and local. Run Docker tests without credentials or runtime network. No sibling repository may be a build or fixture dependency.

Validate all tool inputs before native dispatch. Accept only local paths beneath configured input/output roots. Resolve symlinks and reject escapes, URI schemes, native filename option syntax, and any argument syntax that can invoke unrelated native features. Use fixed argument arrays or direct library calls, never a shell. Reject unknown fields. Bound per-file and batch work, output volume, subprocess time, and concurrency. Keep deterministic input ordering and return per-file outcomes for partial batch failures. Reject collisions by default. Stage outputs and publish only on success. Tests must confirm invalid inputs never reach the backend. Use stable error codes for unsupported capabilities, invalid inputs, conflicts, and native failures.

Use version-controlled schemas and small Docker fixtures to verify tool discovery and protocol calls. Compare decoded media properties and measured results with stated tolerances. Document byte reproducibility only where the pinned backend demonstrably provides it. Decide and record defaults in the backend-supported catalog before implementation.

Put contract tests in `tests/test_tool_contract.py` and ensure the Docker test entry point actually runs them.

## Resume notes

The server exposes eight tools with strict schemas and fixed libvips
operations. Set `VIPS_MCP_INPUT_ROOT` and `VIPS_MCP_OUTPUT_ROOT` to select
the roots. Each defaults to the server's working directory. Paths use
forward slashes and are relative to their root. A glob can use `*` and
`?` in the final component. An image tool uses `output_file` as the
output directory for a glob. Single-file transforms write PNG. Use
`convert_image` to export JPEG or WebP.

The worker uses the installed libvips library through pyvips. It processes
a private input copy and limits encoded bytes during writes. The server
publishes each completed image with a hard link on the output filesystem.
The output filesystem must support hard links.

The eight tests also passed on the Linux host outside the execution
sandbox. Stdio timed out inside the execution sandbox. Windows was not
tested.
