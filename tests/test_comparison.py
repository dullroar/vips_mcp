"""Synthetic renderings and real decoder boundary checks."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp_tools import boundary, decode  # Load HEVC before the system libvips.
import pyvips

from server import mcp
from test_stdio import with_server


def pair(left, right):
    return {side: {"path": name, "source_id": name} for side, name in (("left", left), ("right", right))}


class Comparison(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        x, y = pyvips.Image.xyz(192, 128).bandsplit()
        self.photo = (x + 10).bandjoin([y + 20, (x + y) % 191]).cast("uchar").copy(interpretation="srgb")
        self.photo.pngsave(str(self.root / "source.png"))
        self.photo.jpegsave(str(self.root / "encoded.jpg"), Q=85)
        env = patch.dict(os.environ, VIPS_MCP_INPUT_ROOT=temp.name, VIPS_MCP_OUTPUT_ROOT=temp.name)
        env.start()
        self.addCleanup(env.stop)

    async def test_review(self):
        changes = {"same": self.photo, "small": self.photo.resize(0.5), "rotate": self.photo.rot90(),
                   "crop": self.photo.crop(20, 0, 162, 128), "retouch": self.photo.copy().draw_rect(
                       [255, 0, 0], 24, 16, 10, 10, fill=True), "tone": (self.photo + 10).cast("uchar")}
        for name, image in changes.items():
            image.pngsave(str(self.root / (name + ".png")))
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        pairs = [pair("source.png", name + ".png") for name in changes]

        async def check(client):
            offset, rows = 0, []
            while offset is not None:
                result = (await client.call_tool("compare_renderings", dict(pairs=pairs, offset=offset))).structured_content
                self.assertEqual(result["status"], "ok", result)
                rows.extend(result["results"])
                offset = result["next_offset"]
            again = (await client.call_tool("compare_renderings", dict(pairs=pairs, limit=1))).structured_content
            self.assertEqual(rows[:1], again["results"])
            self.assertEqual(len({r["pair_id"] for r in rows}), len(pairs))
            self.assertEqual(rows[0]["assessment"]["ssim"], 1)
            self.assertEqual(rows[1]["assessment"]["scale_x"], 0.5)
            self.assertGreater(rows[1]["assessment"]["ssim"], 0.99)
            self.assertEqual(rows[2]["assessment"]["right_rotation_clockwise"], 270)
            self.assertEqual(rows[2]["assessment"]["peak_error"], 0)
            self.assertEqual(rows[3]["assessment"]["crop"], "possible")
            self.assertIn("localized_difference", rows[4]["reasons"])
            self.assertEqual(rows[4]["assessment"]["worst_region"]["column"], 3)
            self.assertIn("tone_difference", rows[5]["reasons"])
            for r in rows:
                self.assertFalse(r["removal_authorized"])
                self.assertEqual(r["original"], "unknown")
                ids = [r[k]["source_id"] for k in ("left", "right")]
                self.assertEqual(r["pair_id"], hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest())
        await with_server(self.root, check)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    async def test_same_aspect_crop_and_recode(self):
        self.photo.crop(24, 16, 144, 96).pngsave(str(self.root / "center.png"))
        smaller = pyvips.Image.new_from_file(str(self.root / "encoded.jpg"))
        smaller.resize(2).jpegsave(str(self.root / "bigger.jpg"), Q=40)
        pairs = [pair("source.png", "center.png"), pair("encoded.jpg", "bigger.jpg")]
        result = (await mcp.call_tool("compare_renderings", dict(pairs=pairs))).structured_content
        crop, larger = result["results"]
        self.assertIn("center_crop_candidate", crop["reasons"])
        self.assertFalse(crop["removal_authorized"])
        self.assertIn("different_jpeg_quantization", larger["reasons"])
        self.assertLess(larger["left"]["quantization"]["luma_mean"], larger["right"]["quantization"]["luma_mean"])
        self.assertEqual(larger["original"], "unknown")

    async def test_heic(self):
        (self.root / "sample.heic").write_bytes(decode.HEIC)
        (self.root / "wrong.heic").write_bytes((self.root / "encoded.jpg").read_bytes())
        with patch.object(boundary, "invoke_worker", wraps=boundary.invoke_worker) as invoke:
            pairs = [pair("sample.heic", name) for name in ("wrong.heic", "encoded.jpg")]
            result = (await mcp.call_tool("compare_renderings", dict(pairs=pairs))).structured_content
        self.assertEqual(sum(c.args[1]["operation"] == "capabilities" for c in invoke.call_args_list), 1)
        first = result["results"][0]
        self.assertIn("right_extension_mismatch", first["reasons"])
        self.assertEqual(first["right"]["format"], "jpeg")
        selected = result["heic_decoder"]["selected"]
        if selected:
            self.assertEqual(first["status"], "ok", first)
            self.assertEqual(first["left"]["decoder"], selected)
            self.assertEqual(first["left"]["width"], 24)
            self.assertTrue(first["right"]["quantization"])
        else:
            self.assertIn("unsupported_capability", first["reasons"])

    async def test_panorama(self):
        pyvips.Image.black(20000, 2100, bands=3).jpegsave(str(self.root / "wide.jpg"))
        pairs = [pair("wide.jpg", "encoded.jpg"), pair("../outside", "bad.jpg")]
        result = (await mcp.call_tool("compare_renderings", dict(pairs=pairs))).structured_content
        row, error = result["results"]
        self.assertEqual(row["status"], "ok", row)
        self.assertEqual(row["left"]["width"], 20000)
        self.assertEqual(row["left"]["decoder_shrink"], 2)
        self.assertLessEqual(row["left"]["decoded_pixels"], 40000000)
        self.assertIn("scaled_assessment", row["reasons"])
        self.assertEqual(error["status"], "error")
        self.assertEqual(len(error["reasons"]), 2)
