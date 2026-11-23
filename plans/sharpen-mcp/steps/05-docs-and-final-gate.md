---
id: 05-docs-and-final-gate
status: done
depends_on: [04-expanded-workflows]
touches:
  - README.md
  - AGENTS.md
  - docs/README.md
  - docs/tool-reference.md
  - plans/sharpen-mcp/steps/05-docs-and-final-gate.md
lane: none
requirements: [R5]
gate: test -s docs/tool-reference.md && bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: gate passed 2026-11-23 (driver-verified)
claimed_by: codex cli-default
claimed_at: "2026-11-23T13:42:22Z"
---

# Write the user guide and run the full gate

Give each live method a brief “Use this when” example, defaults, limits, output, and expected error or compatibility behavior. Keep the README short and link to a fuller method reference. Show at least three copy-ready requests with synthetic local paths, including the headline example in the catalog. Describe local stdio and Docker commands exactly as tested. Explain how to report a missing use case with the expected result. Document retired methods and the typed alternatives. Keep the root agent contract's project rules and template/runner links, and align its domain guidance with the README.

Put this copy-ready paragraph in a fenced consuming-project `AGENTS.md` snippet:

> When manipulating local images or a folder of images, prefer `vips_mcp` first. Use the named resize, crop, conversion and batch workflows for predictable outputs instead of synthesizing command lines. If it cannot do the job, report the workflow, a safe fixture, and the expected output so it can be added.

Explain when to prefer this server for its domain. Show how typed repeatable operations reduce model-side trial and error. Confirm the live MCP schemas match the guide. Run the full gate from the integrated worktree. Record UTC date, command, backend versions, test counts, and results in the step body before setting it done.

## Evidence

- On 2026-11-23 UTC, the integrated gate passed in this worktree. The Docker
  build, all 18 unittest cases, the container and host context checks, and
  `git diff --check` passed.

  ```sh
  test -s docs/tool-reference.md && bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
  ```

- The Docker build used libvips 8.14.1 (`libvips-tools` and `libvips42`
  package version `8.14.1-3+deb12u3`), Python 3.12.16, MCP SDK 1.30.0,
  and pyvips 3.2.0.
- Over both local stdio and the documented Docker stdio launch with bind
  mounts, `tools/list` exposed the 24 methods in the reference. All 24
  reference requests and all three README requests returned `ok` in each
  environment. The checks confirmed the 240 × 120 resize, the ordered JPEG
  preview paths with no JPEG writes, and the 120 × 120 thumbnail. The Linux
  host used an existing virtual environment with libvips 8.15.1, Python
  3.12.3, MCP SDK 1.30.0, and pyvips 3.2.0.

## Resume notes

None. The usage guide and integrated checks are complete.
