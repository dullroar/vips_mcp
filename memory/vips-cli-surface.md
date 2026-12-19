---
gist: "Read me when: you run the vips command-line tools by hand, or build a vips command by analogy with ImageMagick or ffmpeg flags."
---

# The vips CLI differs from what subcommand names suggest

The server does not run the vips command-line tools. It calls libvips through pyvips (`mcp_tools/worker.py`).

- 2026-05-26 - Format conversion is driven by the output file's extension (`vips copy in.tiff out.jpg`), not a `vips save -o` flag. Resizing goes through `vips thumbnail in out WIDTH [height=H] [size=force|both|up|down]`, not a `vips resize --fit=` option. Header/metadata inspection is the separate `vipsheader` binary; `vips header` fails with "unknown action" (commits 6b4a180, 13f8185). Re-verify against `vips --help` / `man vips` rather than assuming flag names by analogy.
