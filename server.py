"""FastMCP entry point for bounded local libvips operations."""

import argparse
import json

import anyio
from mcp import types
from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

import mcp_fs_policy as fs
from mcp_tools.boundary import run_job
from mcp_tools.contracts import TOOLS, ToolError


def schema(name, model):
    result = model.model_json_schema()
    if name not in {"capabilities", "list_roots"}:
        result["properties"].update(fs.properties())
    return result


def dispatch(name, request, options):
    with fs.scope(**options):
        return run_job(name, request)


class VipsMCP(FastMCP):
    async def list_tools(self) -> list[types.Tool]:
        return [
            types.Tool(name=name, description=model.__doc__, inputSchema=schema(name, model))
            for name, model in TOOLS.items()
        ]

    async def call_tool(self, name: str, arguments: dict) -> types.CallToolResult:
        try:
            if name not in TOOLS:
                raise ToolError("unsupported_capability", "This tool is not available.")
            try:
                arguments = arguments.copy()
                options = {} if name in {"capabilities", "list_roots"} else fs.pop_options(arguments)
                request = TOOLS[name].model_validate(arguments)
            except ValidationError as exc:
                # Field names and values from invalid requests must stay out of responses.
                kinds = {error["type"] for error in exc.errors(include_input=False)}
                message = "A tool argument is invalid or missing."
                if "extra_forbidden" in kinds:
                    message = "Unknown tool argument."
                raise ToolError("invalid_input", message) from exc
            result = await anyio.to_thread.run_sync(dispatch, name, request, options)
        except fs.Denied as exc:
            code = exc.code if exc.code in {"hydration_required", "hydration_limit"} else "invalid_input"
            result = ToolError(code, exc.code).response()
        except ToolError as exc:
            result = exc.response()
        return types.CallToolResult(
            isError=result["status"] == "error",
            structuredContent=result,
            content=[types.TextContent(type="text", text=json.dumps(result))],
        )


mcp = VipsMCP("libvips Image Processing Server")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="libvips MCP server")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "sse"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.transport == "sse":
        mcp.settings.host = args.host
        mcp.settings.port = args.port
    mcp.run(transport=args.transport)
