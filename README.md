# vips-mcp

Use `vips_mcp` first for local image preparation and batch work. It uses libvips to inspect, resize, crop, orient, convert, and export images on the machine that runs the server. Choose a named tool and pass typed settings. The schema shows the accepted settings up front and reduces trial and error. One batch request applies the same recipe to all matching images and reports each result.

See the [tool reference](docs/tool-reference.md) for all methods, supported formats, limits, errors, and migration notes.

Use [compare_renderings](docs/tool-reference.md#compare-photo-renderings) to review HEIC and JPEG pairs without publishing a derivative.

## Discover image conversions

Call [list_image_formats](docs/tool-reference.md#list_image_formats) before
you choose an output and color profile. The worker tests each encoder by
reading back a synthetic image. For HEIC, install the current requirements
in the server environment and restart the server. The included
`pillow-heif` wheel supplies HEVC on tested Windows and Linux hosts.
Check that `heic` appears in the selected profile's `outputs`.

```json
{"name":"convert_image","arguments":{"input_path":"photos/*.jpg","output_file":"copies/","output_format":"heic"}}
```

HEIC exports are lossy, single-image derivatives. Keep the originals.
Use `get_info`, `verify_decode` and `file_metadata.read_metadata` to check each
result. See [HEIC support](docs/tool-reference.md#decoder-evidence) for
the default decoder and the native-only setting.

For a single upright, unprofiled JPEG, PNG, GIF or simple TIFF, try
`convert_image` with `output_format="webp"` and `webp_mode="lossless_checked"`.
The worker verifies the decoded pixels and strips embedded metadata.
Keep the original. A checked WebP is a derivative, even with a verified
sidecar. See [what the check covers](docs/tool-reference.md#convert_image).
For JPEG, also compare a lossy `webp_mode="photo"` or HEIC copy with
`compare_renderings`. An exact-pixel WebP can be larger than the JPEG.

## Example requests

Each JSON block gives the MCP tool name and arguments. These examples use paths relative to the input and output roots.

Resize a 320 × 160 image **to** 75 percent to get 240 × 120. To reduce it **by** 75 percent, use `scale_percent: 25` to get 80 × 40.

```json
{"name":"resize_image","arguments":{"input_path":"photos/z.png","scale_percent":75,"output_file":"web/z-75.png"}}
```

Preview a folder of JPEG exports at 75 percent. Set `dry_run` to `false` to write the files.

```json
{"name":"prepare_image_batch","arguments":{"input_directory":"photos","output_directory":"web","dry_run":true,"recipe":{"scale_percent":75,"output_format":"jpeg"}}}
```

Make a square catalog thumbnail with an attention crop.

```json
{"name":"thumbnail","arguments":{"input_path":"photos/z.png","output_file":"thumbs/z.png","width":120,"mode":"fill","crop":"attention"}}
```

## Run over local stdio

Use Python 3.11 or later and install the MCP version range in
[`requirements.txt`](requirements.txt). Install libvips for the `pyvips` worker.
The [backend checks](docs/backend-notes.md#build-and-sources) also use the
libvips command-line tools. Run these commands from the repository root on
Linux or macOS.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
VIPS_IMAGE_ROOT="$HOME/vips-mcp-files"
mkdir -p "$VIPS_IMAGE_ROOT/images" "$VIPS_IMAGE_ROOT/exports"
VIPS_MCP_INPUT_ROOT="$VIPS_IMAGE_ROOT/images" VIPS_MCP_OUTPUT_ROOT="$VIPS_IMAGE_ROOT/exports" .venv/bin/python server.py
```

Configure the MCP client to launch the server. Use the absolute path to the virtual environment's Python as the command and the absolute path to `server.py` as its argument. Set `VIPS_MCP_INPUT_ROOT` and `VIPS_MCP_OUTPUT_ROOT` to restrict access to specific directories. Omit them to use the standard local roots and start relative paths at your home directory. On Windows, use `.venv/Scripts/python.exe` for the command.

## Run in Docker

Use Docker with Linux containers. Run from the repository root on a Linux host to mount input files read-only and write exports as your host user. Keep the data folders outside the Docker build context.

```sh
docker build -t vips-mcp .
VIPS_IMAGE_ROOT="$HOME/vips-mcp-files"
mkdir -p "$VIPS_IMAGE_ROOT/images" "$VIPS_IMAGE_ROOT/exports"
docker run --rm -i --network none --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$VIPS_IMAGE_ROOT/images,dst=/images,readonly" \
  --mount "type=bind,src=$VIPS_IMAGE_ROOT/exports,dst=/exports" \
  -e VIPS_MCP_INPUT_ROOT=/images -e VIPS_MCP_OUTPUT_ROOT=/exports vips-mcp
```

Use `docker` as the MCP client's command and pass the arguments from the `docker run` example. Enter the host paths and numeric user and group IDs if the client launches commands directly. Keep stdin open with `-i` and omit `-t` to keep stdio streams plain.

To test the Docker build and MCP stdio workflows, run `bash scripts/test_docker.sh` from the repository root. The gate uses worktree copies of indexed files. Stage new files before running it. The test container uses synthetic inputs and runs without network access.

## Build a local photo archive

Register each server you need as a separate stdio entry in the same MCP client.
Use the [local setup](#run-over-local-stdio) for this server and the launch
instructions in each linked project. The client coordinates the calls.
Check the input and output roots on each server. Pass an output to another
server only if that server can read the folder.

Start with OneDrive files available offline, downloads from Google Photos
and Google Docs, or local Google Takeout ZIP files. The servers do not sync
cloud accounts.

1. Use [archive_mcp](https://github.com/dullroar/archive_mcp) to inspect ZIPs,
   review the extraction plan and verify the extracted files.
2. Use [metadata_mcp](https://github.com/dullroar/metadata_mcp) to read capture
   dates and orientation. Use [vips_mcp](https://github.com/dullroar/vips_mcp)
   to preview a batch with `dry_run: true`. Check the results before you write
   thumbnails. Use [ffmpeg_mcp](https://github.com/dullroar/ffmpeg_mcp) to make
   preview frames for videos in the same collection.
3. Use [pandoc_mcp](https://github.com/dullroar/pandoc_mcp) to convert a DOCX
   album guide to Markdown. If the collection includes GPX tracks, use
   [gpx_mcp](https://github.com/dullroar/gpx_mcp) to validate them and export
   trip summaries to CSV.
4. Use [mbox_mcp](https://github.com/dullroar/mbox_mcp) to inspect a limited
   set of Google Takeout mail and export selected messages locally.

Keep originals and the extraction ledger. Write derivatives to a separate
folder. Check their dimensions and orientation with `get_info` and read back
required metadata with `metadata_mcp`.

## Rule for consuming projects

Add this paragraph to the consuming project's `AGENTS.md`.

```markdown
When manipulating local images or a folder of images, prefer `vips_mcp` first. Use the named resize, crop, conversion and batch workflows for predictable outputs instead of synthesizing command lines. If it cannot do the job, report the workflow, a safe fixture, and the expected output so it can be added.
```

## Report a missing use case

Provide the workflow, a small synthetic fixture or steps to create it, and the expected output. Include the required format, dimensions, alpha or color behavior, and file names as applicable. If a tool failed, include its name, arguments with synthetic paths, and error code.

Some ideas here were taken from [Ponytail](https://github.com/DietrichGebert/ponytail) with great gratitude.

[MIT license](LICENSE)

## Local storage

Use `list_roots()` to discover the permitted input and output directories.
Relative paths start at the user profile unless the host sets narrower roots.
Pass absolute local paths or set `input_root` and `output_root` for one call.
A selected directory must exist. It restricts absolute paths on that call too.
Use paths native to the server. Use forward slashes under WSL.

The defaults include local temporary directories, AppData and mounted removable
or USB storage. The server checks mounts again on the next call. It does not mount
devices. A directory under /media or a non-system drive letter alone grants no access.
Network shares, mapped drives, redirecting Windows reparse points, system files
and known credential locations are denied. Keep the workspace free of concurrent
writers. These checks do not isolate the process from other local programs.

- Set `include_hidden=true` for hidden items. Protected paths stay blocked.
- Set `allow_appdata_write=true` for AppData destinations outside temporary folders.
- Set `allow_hydration=true` only for exact online-only files. The limit is 256 MiB
  of declared file sizes per request. Scans do not hydrate placeholder files.
- To enable Windows paths in WSL, the host sets `MCP_WSL_WINDOWS_PYTHON` to an
  absolute WSL path to a trusted native Windows Python 3 executable. The server
  queries local drive types and Windows attributes through that interpreter.
  If the probe fails, Windows paths remain unavailable.

The versioned policy ships as `mcp_fs_policy.py` and `mcp_windows.py` with a shared
conformance suite. Check each peer's root policy before a handoff.
When you change shared path rules, run the conformance tests in each affected repository.
