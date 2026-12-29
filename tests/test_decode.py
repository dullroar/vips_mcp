"""MCP-21, MCP-22 and MCP-24. No collection inputs."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyvips

from mcp_tools.decode import HEIC
from server import mcp
from test_stdio import with_server


class Integrity(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_21_24_decode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = pyvips.Image.black(640, 480)
            raw = image.jpegsave_buffer()
            (root / "intact.jpg").write_bytes(raw)
            damaged = bytes(raw)[:-300]
            (root / "bad.jpg").write_bytes(damaged)
            (root / "broken.jpg").write_bytes(b"\xff\xd8\xffbad")
            (root / "probe.heic").write_bytes(HEIC)
            pyvips.Image.black(10000, 3).pngsave(str(root / "pano.png"))
            pyvips.Image.black(17000, 1).pngsave(str(root / "too-wide.png"))
            image.cast("ushort").pngsave(str(root / "deep.png"), bitdepth=16)

            async def check(client):
                caps = (await client.call_tool("capabilities", {})).structured_content
                self.assertEqual(caps["limits"]["files"], 32)
                self.assertEqual(caps["formats"]["jpeg"], "decoded")
                self.assertIn(caps["formats"]["heic"], {"decoded", "decode_unavailable"})
                for name in ("intact.jpg", "bad.jpg", "pano.png", "deep.png"):
                    reply = await client.call_tool("verify_decode", {"input_path": name})
                    facts = reply.structured_content
                    self.assertEqual(facts["header"], "ok")
                    self.assertEqual(facts["preservation_ok"], name in ("intact.jpg", "pano.png"), facts)
                    if name == "bad.jpg":
                        self.assertTrue(facts["truncated"])
                        self.assertIn("missing_terminal_eoi", facts["warnings"])
                    if name == "deep.png":
                        self.assertIn("unsupported_layout", facts["warnings"])
                oversized = await client.call_tool("verify_decode", {"input_path": "too-wide.png"})
                self.assertEqual(oversized.structured_content["warnings"], ["oversized"])
                self.assertEqual(oversized.structured_content["width"], 17000)
                broken = await client.call_tool("verify_decode", {"input_path": "broken.jpg"})
                self.assertTrue(broken.is_error)
                partial = {"input_path": "bad.jpg", "width": 128, "output_file": "recovery.png"}
                self.assertTrue((await client.call_tool("recover_preview", partial)).is_error)
                partial["acknowledge_partial"] = True
                result = (await client.call_tool("recover_preview", partial)).structured_content
                self.assertEqual(result["warnings"], ["PARTIAL_PREVIEW_ONLY"], result)
                self.assertFalse(result["preservation_ok"])
                self.assertEqual((root / "bad.jpg").read_bytes(), damaged)

            await asyncio.wait_for(with_server(tmp, check), timeout=40)

    async def test_mcp_21_fallback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, VIPS_MCP_INPUT_ROOT=tmp, VIPS_MCP_OUTPUT_ROOT=tmp, VIPS_MCP_HEIF_FALLBACK="pillow-heif",
        ):
            (Path(tmp) / "source.heic").write_bytes(HEIC)
            settings = (await mcp.call_tool("capabilities", {})).structured_content
            args = {"input_path": "source.heic", "output_file": "out.png", "width": 12}
            result = await mcp.call_tool("thumbnail", args)
            if settings["heic_fallback"]["decoded"]:
                self.assertEqual(result.structured_content["primary_index"], 0)
                import pillow_heif
                from PIL import Image
                exif = Image.Exif()
                exif[274] = 6
                images = pillow_heif.from_pillow(Image.new("RGB", (24, 16)))
                images.save(Path(tmp) / "rotated.heic", exif=exif.tobytes())
                images.add_from_pillow(Image.new("RGB", (48, 32)))
                images.save(Path(tmp) / "multi.heic", save_all=True, primary_index=1)
                for name, index, shape in [("rotated", 0, (16, 24)), ("multi", 1, (48, 32))]:
                    reply = await mcp.call_tool("verify_decode", {"input_path": name + ".heic"})
                    facts = reply.structured_content
                    self.assertEqual(facts["primary_index"], index)
                    self.assertEqual((facts["width"], facts["height"]), shape)
                high = pillow_heif.from_pillow(Image.new("I;16", (24, 16), 1000))
                high.save(Path(tmp) / "deep.heic")
                reply = await mcp.call_tool("verify_decode", {"input_path": "deep.heic"})
                self.assertEqual(reply.structured_content["code"], "unsupported_capability")
                self.assertEqual((result.structured_content["width"], result.structured_content["height"]), (12, 8))
            else:
                self.assertTrue(result.is_error)
                self.assertFalse((Path(tmp) / "out.png").exists())
