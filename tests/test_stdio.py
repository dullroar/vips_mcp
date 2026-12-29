import asyncio
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def native_header(path, fields):
    """Read requested fields from one independent libvips header inspection."""
    output = subprocess.check_output(
        ["vipsheader", "-a", str(path)], text=True, timeout=10
    )
    found = {}
    # The first line summarizes the image and starts with the input path.
    for line in output.splitlines()[1:]:
        key, separator, value = line.partition(": ")
        if separator and key in fields:
            if key in found:
                raise ValueError(f"Duplicate vipsheader field: {key}")
            found[key] = value
    missing = set(fields) - found.keys()
    if missing:
        raise ValueError(f"Missing vipsheader fields: {sorted(missing)}")
    return tuple(found[field] for field in fields)


async def with_server(directory, check):
    server = Path(__file__).resolve().parents[1] / "server.py"
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(server)],
        cwd=directory,
        env={"VIPS_MCP_INPUT_ROOT": str(directory), "VIPS_MCP_OUTPUT_ROOT": str(directory)},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            assert info.server_info.version, "Missing implementation version"
            await check(session)


class StdioTest(unittest.IsolatedAsyncioTestCase):
    async def test_resize_image(self):
        with tempfile.TemporaryDirectory(prefix="vips-mcp-") as directory:
            source = Path(directory) / "source.png"
            output = Path(directory) / "resized.png"
            subprocess.run(
                ["vips", "black", str(source), "40", "30"], check=True, timeout=10
            )

            async def check(session):
                result = await session.call_tool(
                    "resize_image",
                    {"input_path": source.name, "scale_percent": 50, "output_file": output.name},
                )
                self.assertFalse(result.is_error, result)
                self.assertEqual(
                    result.structured_content,
                    {
                        "status": "ok", "output_file": output.name, "mime_type": "image/png",
                        "width": 20, "height": 15, "bands": 1,
                        "has_alpha": False, "icc_present": False,
                    },
                )

            await asyncio.wait_for(with_server(directory, check), timeout=30)

            self.assertEqual(native_header(output, ("width", "height")), ("20", "15"))
