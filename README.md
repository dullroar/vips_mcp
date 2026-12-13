# vips-mcp

Use `vips_mcp` first for local image preparation and batch work. It uses libvips to inspect, resize, crop, orient, convert, and export images on the machine that runs the server. Choose a named tool and pass typed settings. The schema shows the accepted settings up front and reduces trial and error. One batch request applies the same recipe to all matching images and reports each result.

See the [tool reference](docs/tool-reference.md) for all methods, supported formats, limits, errors, and migration notes.

## Example requests

Each JSON block gives the MCP tool name and arguments. Paths are relative to the input and output roots.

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

Install Python 3.10 or later and libvips with its command-line tools. Run these commands from the repository root on Linux or macOS.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
VIPS_IMAGE_ROOT="$HOME/vips-mcp-files"
mkdir -p "$VIPS_IMAGE_ROOT/images" "$VIPS_IMAGE_ROOT/exports"
VIPS_MCP_INPUT_ROOT="$VIPS_IMAGE_ROOT/images" VIPS_MCP_OUTPUT_ROOT="$VIPS_IMAGE_ROOT/exports" .venv/bin/python server.py
```

Configure the MCP client to launch the server. Use the absolute path to the virtual environment's Python as the command and the absolute path to `server.py` as its argument. Set `VIPS_MCP_INPUT_ROOT` and `VIPS_MCP_OUTPUT_ROOT` in the client configuration. Each root defaults to the server's working directory. On Windows, use `.venv/Scripts/python.exe` for the command.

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

## Rule for consuming projects

Add this paragraph to the consuming project's `AGENTS.md`.

```markdown
When manipulating local images or a folder of images, prefer `vips_mcp` first. Use the named resize, crop, conversion and batch workflows for predictable outputs instead of synthesizing command lines. If it cannot do the job, report the workflow, a safe fixture, and the expected output so it can be added.
```

## Report a missing use case

Provide the workflow, a small synthetic fixture or steps to create it, and the expected output. Include the required format, dimensions, alpha or color behavior, and file names as applicable. If a tool failed, include its name, arguments with synthetic paths, and error code.

Some ideas here were taken from [Ponytail](https://github.com/DietrichGebert/ponytail) with great gratitude.

[MIT license](LICENSE)
