---
id: 03-core-workflows
status: done
depends_on: [02-tool-boundary]
touches:
  - server.py
  - mcp_tools/**
  - tests/**
  - requirements.txt
  - Dockerfile
  - scripts/test_docker.sh
  - plans/sharpen-mcp/steps/03-core-workflows.md
lane: none
requirements: [R3]
gate: bash scripts/test_docker.sh && python3 scripts/check_context.py && git diff --check
evidence: gate passed 2026-11-23 (driver-verified)
claimed_by: codex cli-default
claimed_at: "2026-11-23T03:41:53Z"
---

# Deliver the core workflows

Implement every Core row of the [catalog](../catalog.md) with the schema and defaults documented in step 01. Preserve output semantics from supported existing workflows or record a migration mapping where the new contract is deliberately different.

Offer aspect-preserving scale and fit by default, explicit crop-to-fill or padding, bounded target dimensions, and deterministic rounding. Explain that reducing by 75 percent leaves 25 percent of each dimension, while resizing to 75 percent leaves 75 percent. Honor orientation before geometry, with deterministic page/frame defaults and explicit selection for multi-page formats. Publish chosen MIME/profile/alpha handling and limits for decoded pixels, frames, batch files, time, temp space, and output sizes. Limit named loader/saver formats to capabilities tested in the image. Verify with vipsheader plus chosen pixel/alpha/color fixtures.

Each workflow needs a successful real backend case and at least one applicable failure or unsupported case. Use MCP stdio to test representative calls and validate generated file contents or measured properties. Cover the explicitly named headline scenario end to end.

## Resume notes

All eleven Core tools use the shared path and worker boundary. The Docker
gate checks tool discovery, real MCP stdio calls, failure cases, and
decoded output with `vipsheader` and pixel samples. It verifies orientation
before crop, TIFF/GIF/WebP page selection, ICC conversion and removal,
premultiplied resampling, and transparent and opaque padding.

Use `scale_percent=75` to resize to 75 percent of each dimension. A
320 × 160 image becomes 240 × 120. Use `scale_percent=25` to reduce
each dimension by 75 percent. The image becomes 80 × 40.
The gate covers single files, globs and directory recipes.

`prepare_image_batch` checks one directory level and uses page 0.
Use `.` in a directory field to select its configured root. A dry run
checks headers, geometry and destinations and returns ordered per-file
results and proposed output paths. It does not run the saver or create
directories. Full decode and encoding errors can occur when the recipe runs.

See [backend notes](../../../../docs/backend-notes.md) for MIME types, saver
profiles, alpha and ICC policy, and work limits. The worker keeps one
source snapshot and one staged export at a time. It also bounds the
temporary copy used for atomic publication.

### Migration from the original tools

- For resize boxes, use `fit` with `width` and `height`. Use
  `allow_upscale=true` to match the former default that allowed enlargement.
  Use thumbnail fill for an exact cropped box or pad for an exact canvas.
  The contract has no forced stretch mode.
- Use `rotation` for quarter turns or `auto` for EXIF orientation.
  Supply `direction` explicitly when flipping.
- Use a relative output path with a matching extension. Transforms write
  PNG. Use `convert_image` or a directory recipe for JPEG or WebP.
  For glob input, supply a directory as `output_file` even for one match.
- Replace extra native flags with typed tool options. Inspection returns
  finite fields. Image results refer to local files.
