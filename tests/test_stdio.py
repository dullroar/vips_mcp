import asyncio
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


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
            await session.initialize()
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
                self.assertFalse(result.isError, result)
                self.assertEqual(
                    result.structuredContent,
                    {
                        "status": "ok", "output_file": output.name, "mime_type": "image/png",
                        "width": 20, "height": 15, "bands": 1,
                        "has_alpha": False, "icc_present": False,
                    },
                )

            await asyncio.wait_for(with_server(directory, check), timeout=30)

            for field, expected in (("width", "20"), ("height", "15")):
                header = subprocess.check_output(
                    ["vipsheader", "-f", field, str(output)], text=True, timeout=10
                )
                self.assertEqual(header.strip(), expected, field)
