---
gist: "Read when: adding a typed image tool, changing batch behavior, or considering Python image processing."
---

# Delegate image operations to libvips

**Decision.** Send image operations to libvips instead of loading large images
into Python arrays. Expose named tools with typed options. Expand globs only
where the tool documents batch support. Do not accept arbitrary libvips
arguments through MCP. See the [tool reference](../tool-reference.md) for the
available operations.

**Boundary.** The server does not replace the full libvips interface. The host
must provide libvips. Callers choose supported output formats and verify the
image properties they need.
