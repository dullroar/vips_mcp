"""MCPServer entry point for bounded local libvips operations."""

import argparse
import json
from importlib.metadata import version as package_version
from pathlib import Path

import anyio
from mcp import types
from mcp.server import MCPServer
from pydantic import ValidationError

import mcp_fs_policy as fs
from mcp_tools import suite_advertise
from mcp_tools.boundary import policy_error, run_job
from mcp_tools.contracts import TOOLS, ToolError

DESCRIPTORS = json.loads(
    Path(suite_advertise.__file__).with_name("descriptors.json").read_text(encoding="utf-8")
)


def schema(name, model):
    result = model.model_json_schema()
    if name == "capabilities":
        # The reviewed discovery schema excludes Pydantic's display labels.
        result.pop("title")
        result.pop("description")
        for field in result["properties"].values():
            field.pop("title")
    elif name not in {"list_roots", "list_image_formats"}:
        result["properties"].update(fs.properties())
    return result


def dispatch(name, request, options):
    with fs.scope(**options):
        return run_job(name, request)


def tool_result(result):
    return types.CallToolResult(
        is_error=result["status"] == "error",
        structured_content=result,
        content=[types.TextContent(type="text", text=json.dumps(result))],
    )


class VipsMCP(MCPServer):
    async def list_tools(self) -> list[types.Tool]:
        return [
            types.Tool(name=name, description=model.__doc__, input_schema=schema(name, model))
            for name, model in TOOLS.items()
        ]

    async def call_tool(self, name: str, arguments: dict, context=None) -> types.CallToolResult:
        try:
            if name not in TOOLS:
                raise ToolError("unsupported_capability", "This tool is not available.")
            try:
                options = {}
                if name not in {"capabilities", "list_roots", "list_image_formats"}:
                    arguments = arguments.copy()
                    options = fs.pop_options(arguments)
                request = TOOLS[name].model_validate(arguments)
            except ValidationError as exc:
                if name == "capabilities":
                    return tool_result(suite_advertise.error("vips", "invalid_request"))
                # Field names and values from invalid requests must stay out of responses.
                kinds = {error["type"] for error in exc.errors(include_input=False)}
                message = "A tool argument is invalid or missing."
                if "extra_forbidden" in kinds:
                    message = "Unknown tool argument."
                raise ToolError("invalid_input", message) from exc
            if name == "capabilities" and arguments:
                protocol = suite_advertise.REVIEWED_PROTOCOL if context is None else context.protocol_version
                if not protocol:
                    return tool_result(suite_advertise.error("vips", "invalid_request"))
                tools = await self.list_tools()
                schemas = {tool.name: (tool.input_schema, tool.output_schema) for tool in tools}
                if len(schemas) != len(tools):
                    return tool_result(suite_advertise.error("vips", "listing_changed"))
                result = suite_advertise.page("vips", DESCRIPTORS, schemas, protocol, arguments)
            else:
                result = await anyio.to_thread.run_sync(dispatch, name, request, options)
        except fs.Denied as exc:
            result = policy_error(exc)
        except ToolError as exc:
            result = exc.response()
        return tool_result(result)


mcp = VipsMCP("libvips Image Processing Server", version=package_version("mcp"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="libvips MCP server")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "sse"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.transport == "sse":
        mcp.run(transport="sse", host=args.host, port=args.port)
    else:
        mcp.run()
