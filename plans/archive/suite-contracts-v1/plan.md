---
gist: "Read me when: you add v1 discovery and final WebP pixel checks to vips."
---

# suite-contracts-v1 for vips

## Approach

Start from the [requirements](spec.md) and [paired contract](handoff.md).
Use the reviewed descriptors for the original 32 tools. Change only the
capabilities signature in that set. For each new tool add one static
descriptor with exact native roles, option types, units, limits, proof
scope, approval and effect. Pin the digest of both schemas with the
reviewed protocol. Review the delta against live tools/list. Keep the
original fixture checks. Never infer a host route from a tool name.

## Steps

| Step | Goal | Depends on |
| --- | --- | --- |
| [01-discovery](steps/01-discovery.md) | Serve v1 discovery and preserve native calls | none |
| [02-pixels](steps/02-pixels.md) | Verify the final WebP in a fresh worker | 01-discovery |

## Parallelism

Run in order. Each step extends the same discovery contract. Use Bash
with the repository requirements and native tools from the Dockerfile.
Run `python3 scripts/plan_preflight.py plans/suite-contracts-v1` first.
Use the regression and full levels in `test-levels.toml`. Each step
owes full verification before merge. The driver runs the broader checks.

## Risks

Stage new files for the indexed Docker snapshot. Keep runtime files
in `mcp_tools/`. Put new `test_*.py` modules in `tests/` for discovery.
Keep tests independent of the plan and other checkouts. Run
`bash scripts/test_docker.sh` at full verification.
If a backend or receipt is missing, hold the item. Keep the source and
evidence intact. Require a new preview after a change.
