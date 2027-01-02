"""Check the private pixel receipt against synthetic files and independent RGBA bytes."""

import asyncio
import hashlib
import json
import os
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import PIL
import pyvips
from jsonschema import Draft202012Validator
from PIL import Image

import mcp_fs_policy as fs
from mcp_tools import boundary, worker
from mcp_tools.contracts import ToolError, VerifyWebpPixels
from test_stdio import with_server


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pinned(path):
    data = path.read_bytes()
    return dict(size=len(data), sha256=digest(data))


def exif(orientation=1):
    tags = Image.Exif()
    tags[274] = orientation
    tags[270] = "Test title"
    return tags


class WebpPixels(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / "source.png"
        self.final = self.root / "final.webp"
        self.picture = Image.new("RGBA", (3, 2), (7, 23, 41, 255))
        self.picture.putpixel((1, 0), (4, 5, 6, 127))
        self.picture.putpixel((2, 1), (90, 80, 70, 0))
        self.picture.save(self.source)
        self.picture.save(self.final, lossless=True, exact=True, exif=exif())

    def pair(self):
        return dict(source=self.source.name, final=self.final.name,
                    source_sha256=pinned(self.source)["sha256"], final_sha256=pinned(self.final)["sha256"],
                    preview_sha256=digest(b"synthetic private preview"))

    async def rejected(self, client, args):
        reply = await client.call_tool("verify_webp_pixels", args)
        self.assertTrue(reply.is_error, reply)
        error = reply.structured_content
        self.assertEqual(set(error), {"status", "code", "message"})
        self.assertEqual(error["status"], "error")
        self.assertIn(error["code"], {"invalid_input", "unsupported_capability", "native_failure"})
        self.assertEqual(json.loads(reply.content[0].text), error)
        for value in (self.root.name, self.source.name, self.final.name, args.get("source_sha256")):
            if isinstance(value, str) and len(value) > 4:
                self.assertNotIn(value, reply.content[0].text)

    async def test_staged_and_tagged_final(self):
        async def check(client):
            staged = self.root / "staged.webp"
            call = await client.call_tool("convert_image", dict(
                input_path=self.source.name, output_file=staged.name, output_format="webp",
                profile="preserve", webp_mode="lossless_checked"))
            self.assertTrue(call.structured_content["pixels_verified"], call)
            args = self.pair()
            del args["preview_sha256"]
            args.update(final=staged.name, final_sha256=pinned(staged)["sha256"])
            before = {p.name: pinned(p) for p in self.root.iterdir()}
            reader = dict(id="libvips", version=".".join(str(pyvips.version(i)) for i in range(3)))
            reply = await client.call_tool("verify_webp_pixels", args)
            self.assertEqual(reply.structured_content, dict(
                status="ok", encoder=dict(id="pillow", version=PIL.__version__),
                pixel_reader=reader, staged=pinned(staged)))
            self.assertNotEqual(pinned(staged), pinned(self.final))
            with Image.open(self.final) as tagged:
                self.assertEqual(tagged.getexif()[270], "Test title")
            request = self.pair()
            reply = await client.call_tool("verify_webp_pixels", dict(request, input_root=str(self.root)))
            raw = self.picture.tobytes()
            record = dict(layout="png", structure_valid=True, width=3, height=2, frames=1,
                          orientation=1, color="unprofiled_srgb", samples=len(raw), rgba_sha256=digest(raw))
            self.assertEqual(reply.structured_content, dict(status="ok", pixels=dict(
                status="verified", reader=reader, source=record, final=dict(record, layout="webp"),
                source_sha256=request["source_sha256"], final_sha256=request["final_sha256"],
                preview_sha256=request["preview_sha256"], lossless=True,
                coverage="full_rgba8_including_transparent_rgb")))
            fixtures = Path(__file__).parent / "fixtures"
            schema = json.loads((fixtures / "webp-proof.schema.json").read_text(encoding="utf-8"))
            evidence = json.loads((fixtures / "webp.json").read_text(encoding="utf-8"))["tagged_still"]
            evidence["pixels"] = reply.structured_content["pixels"]
            Draft202012Validator(schema).validate(evidence)
            self.assertEqual({p.name: pinned(p) for p in self.root.iterdir()}, before)
            # The pixel bytes still match, but the old file digest is now stale.
            updated = exif()
            updated[270] = "Changed title"
            self.picture.save(self.final, lossless=True, exact=True, exif=updated)
            await self.rejected(client, request)

        await asyncio.wait_for(with_server(self.root, check), 60)

    async def test_jpeg_and_matching_lossy_webp(self):
        self.source = self.root / "source.jpg"
        black = Image.new("RGB", (8, 8))
        black.save(self.source, quality=100)
        black.save(self.final, lossless=True)

        async def check(client):
            reply = await client.call_tool("verify_webp_pixels", self.pair())
            self.assertFalse(reply.is_error, reply)
            record = reply.structured_content["pixels"]["source"]
            self.assertEqual(record["layout"], "jpeg")
            self.assertEqual(record["rgba_sha256"], digest(black.convert("RGBA").tobytes()))
            data = self.source.read_bytes()
            for bad in (data[:-1], data + b"video", data + data):
                self.source.write_bytes(bad)
                await self.rejected(client, self.pair())
            self.source.write_bytes(data)
            black.save(self.final, lossless=False, quality=100)
            with Image.open(self.final) as lossy:
                self.assertEqual(lossy.convert("RGB").tobytes(), black.tobytes())
            await self.rejected(client, self.pair())

        await asyncio.wait_for(with_server(self.root, check), 60)

    async def test_independent_changes(self):
        async def check(client):
            for name, value in (("transparent RGB", (91, 80, 70, 0)), ("alpha", (90, 80, 70, 1))):
                with self.subTest(name=name):
                    changed = self.picture.copy()
                    changed.putpixel((2, 1), value)
                    changed.save(self.final, lossless=True, exact=True, exif=exif())
                    with Image.open(self.final) as image:
                        self.assertEqual(image.tobytes(), changed.tobytes())
                    await self.rejected(client, self.pair())
            self.picture.crop((0, 0, 2, 2)).save(self.final, lossless=True, exact=True, exif=exif())
            await self.rejected(client, self.pair())
            self.picture.save(self.final, lossless=True, exact=True, exif=exif())
            for path in (self.source, self.final):
                original = path.read_bytes()
                for options in (dict(exif=exif(6)), dict(icc_profile=b"test profile"),
                                dict(save_all=True, append_images=[Image.new("RGBA", (3, 2), "red")])):
                    with self.subTest(path=path.name, option=next(iter(options))):
                        self.picture.save(path, lossless=True, exact=True, **options)
                        await self.rejected(client, self.pair())
                for bad in (original[:-1], original + b"extra"):
                    path.write_bytes(bad)
                    await self.rejected(client, self.pair())
                path.write_bytes(original)

        await asyncio.wait_for(with_server(self.root, check), 60)

    async def test_invalid_structure_with_matching_hashes(self):
        async def check(client):
            png = self.source.read_bytes()
            pos = png.index(b"IDAT")
            size = int.from_bytes(png[pos - 4:pos], "big")
            # Keep the complete container and a correct CRC but omit the end of the zlib stream.
            chunk = png[pos:pos + 4 + size - 2]
            self.source.write_bytes(png[:pos - 4] + (size - 2).to_bytes(4, "big") + chunk
                                    + zlib.crc32(chunk).to_bytes(4, "big") + png[pos + 8 + size:])
            await self.rejected(client, self.pair())
            self.source.write_bytes(png)
            webp = self.final.read_bytes()
            pos = webp.index(b"VP8L")
            size = int.from_bytes(webp[pos + 4:pos + 8], "little")
            duplicate = webp + webp[pos:pos + 8 + size + size % 2]
            self.final.write_bytes(b"RIFF" + (len(duplicate) - 8).to_bytes(4, "little") + duplicate[8:])
            await self.rejected(client, self.pair())
            self.picture.save(self.final, lossless=True, exact=True,
                              xmp=b'<x:xmpmeta xmlns:x="adobe:ns:meta/" title="Test"/>')
            reply = await client.call_tool("verify_webp_pixels", self.pair())
            self.assertFalse(reply.is_error, reply)
            self.picture.save(self.final, lossless=True, exact=True,
                              xmp=b'<x:xmpmeta xmlns:x="adobe:ns:meta/" MotionPhoto="1"/>')
            await self.rejected(client, self.pair())

        await asyncio.wait_for(with_server(self.root, check), 60)

    async def test_reject_invalid_requests(self):
        async def check(client):
            args = self.pair()
            for change in (
                dict(source_sha256="a" * 64), dict(final_sha256="b" * 64), dict(source_sha256=True),
                dict(preview_sha256=None), dict(preview_sha256="F" * 64), dict(preview_sha256=""),
                dict(include_hidden=True), dict(allow_hydration=True), dict(allow_appdata_write=True),
                dict(page_index=0), dict(output_file="copy.webp"), dict(source="*.png"),
                dict(source=str(self.source)), dict(final=args["source"]), dict(source={"status": "error"}),
            ):
                with self.subTest(keys=change.keys()):
                    await self.rejected(client, dict(args, **change))
            for key in args:
                await self.rejected(client, {k: v for k, v in args.items() if k != key})
            link = self.root / "link.webp"
            link.symlink_to(self.final)
            await self.rejected(client, dict(args, final=link.name))
            (self.root / "alias.png").hardlink_to(self.source)
            await self.rejected(client, args)

        await asyncio.wait_for(with_server(self.root, check), 60)

    def test_scope_and_budgets(self):
        request = VerifyWebpPixels(**self.pair())
        with patch.dict(os.environ, VIPS_MCP_INPUT_ROOT=str(self.root)), fs.scope():
            with patch.object(boundary, "invoke_worker") as invoke:
                with patch.object(boundary, "locate", side_effect=[
                    (self.root, Path(request.source)), (self.root / "other", Path(request.final)),
                ]), self.assertRaises(ToolError):
                    boundary.run_job("verify_webp_pixels", request)
                total = self.source.stat().st_size + self.final.stat().st_size
                with patch.object(boundary, "MAX_SCRATCH_BYTES", 65536 + total - 1), self.assertRaises(ToolError):
                    boundary.run_job("verify_webp_pixels", request)
                with patch.object(boundary, "MAX_SOURCE_BYTES", 10), self.assertRaises(ToolError):
                    boundary.run_job("verify_webp_pixels", request)
                invoke.assert_not_called()
            with patch.object(boundary, "MAX_BATCH_PIXELS", 11):
                result = boundary.run_job("verify_webp_pixels", request)
                self.assertEqual(result["code"], "invalid_input")
            with patch.object(boundary, "invoke_worker", return_value=dict(status="ok", pixels={"lossless": True})):
                with self.assertRaisesRegex(ToolError, "incomplete evidence"):
                    boundary.run_job("verify_webp_pixels", request)

    def test_change_during_worker(self):
        invoke = boundary.invoke_worker
        request = VerifyWebpPixels(**self.pair())

        def race(scratch, payload, deadline):
            self.assertAlmostEqual(deadline - boundary.time.monotonic(), 1800, delta=5)
            result = invoke(scratch, payload, deadline)
            self.assertEqual(result["status"], "ok")
            self.final.write_bytes(self.final.read_bytes() + b"changed")
            return result

        with patch.dict(os.environ, VIPS_MCP_INPUT_ROOT=str(self.root)), fs.scope():
            with patch.object(boundary, "invoke_worker", side_effect=race), self.assertRaisesRegex(ToolError, "changed"):
                boundary.run_job("verify_webp_pixels", request)

    def test_unavailable_reader_and_short_read(self):
        payload = dict(operation="verify_webp_pixels", assets=dict(source="png", final="webp"),
                       staged=False, pixel_limit=12)
        for failure in (patch.object(worker, "select_page", side_effect=pyvips.Error("private")),
                        patch.object(pyvips.Image, "write_to_memory", return_value=b"short")):
            with failure:
                result = worker.execute(self.root, payload)
                self.assertEqual(result["code"], "native_failure")
                self.assertNotIn("private", result["message"])
                self.assertNotIn("pixels", result)
