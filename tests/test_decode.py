"""MCP-21, MCP-22 and MCP-24. No collection inputs."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp_tools.decode import HEIC  # Load HEVC before the system libvips.
import pyvips

from server import mcp
from test_stdio import with_server


class Integrity(unittest.IsolatedAsyncioTestCase):
    def test_checked_webp_requires_all_samples(self):
        from mcp_tools.worker import ToolError, verify_samples
        gray = pyvips.Image.black(2, 2).copy(interpretation="b-w")
        rgb = pyvips.Image.black(2, 2, bands=3).copy(interpretation="srgb")
        verify_samples(gray, rgb.bandjoin(255))
        with self.assertRaises(ToolError):
            verify_samples(rgb.bandjoin(0), rgb.new_from_image([1, 0, 0]).bandjoin(0))
        with self.assertRaises(ToolError):
            verify_samples(gray, rgb.bandjoin(254))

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


class SparseReview(unittest.IsolatedAsyncioTestCase):
    async def test_failed_heic_probe_is_limited_to_one_review(self):
        from mcp_tools import boundary

        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, VIPS_MCP_INPUT_ROOT=tmp, VIPS_MCP_OUTPUT_ROOT=tmp,
        ):
            root = Path(tmp)
            (root / ".denied.heic").write_bytes(HEIC)
            (root / "same.heic").write_bytes(HEIC)
            pyvips.Image.black(40, 20, bands=3).jpegsave(str(root / "same.jpg"))
            real = boundary.invoke_worker
            probes = 0

            def fail_first(scratch, payload, deadline):
                nonlocal probes
                if payload["operation"] != "capabilities":
                    return real(scratch, payload, deadline)
                probes += 1
                if probes == 1:
                    raise boundary.ToolError("native_failure", "The image worker did not complete.")
                return {"formats": {"heic": "decode_unavailable"},
                        "heic_fallback": {"configured": False, "decoded": False}}

            with patch.object(boundary, "invoke_worker", side_effect=fail_first):
                request = dict(input_paths=[".denied.heic"], output_directory="review")
                denied_only = (await mcp.call_tool("review_images", request)).structured_content
                self.assertEqual(probes, 0)
                self.assertIsNone(denied_only["heic_decoder"])

                request["input_paths"] += ["same.heic", "same.jpg", "same.heic"]
                report = (await mcp.call_tool("review_images", request)).structured_content
                self.assertEqual(probes, 1)
                self.assertEqual(report["status"], "partial")
                self.assertIsNone(report["heic_decoder"])
                denied, first, jpeg, repeated = report["results"]
                self.assertEqual(denied["code"], "invalid_input")
                self.assertEqual(jpeg["status"], "ok")
                for row in (first, repeated):
                    self.assertEqual(row["status"], "error")
                    self.assertEqual(row["code"], "native_failure")
                    self.assertNotIn("reason", row)
                    self.assertNotIn("source_sha256", row)

                retry = (await mcp.call_tool("review_images", request)).structured_content
                self.assertEqual(probes, 2)
                self.assertIsNone(retry["heic_decoder"]["selected"])
                for index in (1, 3):
                    self.assertEqual(retry["results"][index]["reason"], "decoder_unavailable")

    async def test_heic_probe_once_and_denials(self):
        import hashlib
        from mcp_tools import boundary, worker

        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, VIPS_MCP_INPUT_ROOT=tmp, VIPS_MCP_OUTPUT_ROOT=tmp,
        ):
            root = Path(tmp)
            (root / "same.heic").write_bytes(HEIC)
            (root / ".denied.heic").write_bytes(HEIC)
            pyvips.Image.black(40, 20, bands=3).jpegsave(str(root / "same.jpg"))
            request = dict(input_paths=["same.heic", "same.jpg", "same.heic", ".denied.heic"],
                           output_directory="review", dry_run=False)
            real = boundary.invoke_worker
            probes = []

            def missing(scratch, payload, deadline):
                if payload["operation"] == "capabilities":
                    probes.append(1)
                    return {"formats": {"heic": "decode_unavailable"},
                            "heic_fallback": {"configured": False, "decoded": False}}
                return real(scratch, payload, deadline)

            with patch.object(boundary, "invoke_worker", side_effect=missing):
                report = (await mcp.call_tool("review_images", request)).structured_content
            self.assertEqual(probes, [1])
            self.assertIsNone(report["heic_decoder"]["selected"])
            a, jpeg, b, denied = report["results"]
            self.assertEqual(jpeg["status"], "ok")
            self.assertEqual([a["index"], b["index"]], [0, 2])
            for row in (a, b):
                self.assertEqual(row["reason"], "decoder_unavailable")
                self.assertEqual(row["source_sha256"], hashlib.sha256(HEIC).hexdigest())
            self.assertNotIn("source_sha256", denied)
            self.assertNotIn("reason", denied)
            self.assertEqual(denied["status"], "error")
            self.assertEqual(worker.heic_problem(ValueError("unsupported profile"))["reason"], "unsupported_profile")
            self.assertEqual(worker.heic_problem(ValueError("truncated box"))["reason"], "corrupt_source")
            self.assertEqual(worker.heic_problem(ValueError("unknown"))["reason"], "decode_failed")

            request.update(dry_run=True, output_directory="another")
            live = (await mcp.call_tool("review_images", request)).structured_content
            self.assertEqual(live["results"][1]["status"], "ok")
            for index in (0, 2):
                row = live["results"][index]
                if live["heic_decoder"]["selected"]:
                    self.assertEqual((row["width"], row["height"]), (24, 16))
                else:
                    self.assertEqual(row["reason"], "decoder_unavailable")


class ArchiveImages(unittest.TestCase):
    def test_bitmap_and_portable_graymap_to_tiff(self):
        from PIL import Image
        from mcp_tools.boundary import run_job
        from mcp_tools.contracts import Convert
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, VIPS_MCP_INPUT_ROOT=tmp, VIPS_MCP_OUTPUT_ROOT=tmp,
        ):
            for suffix, mode in (("bmp", "RGB"), ("pgm", "L")):
                source = Path(tmp) / ("image." + suffix)
                Image.new(mode, (43, 29), "white").save(source, "BMP" if suffix == "bmp" else "PPM")
                out = source.name + ".tif"
                result = run_job("convert_image", Convert(input_path=source.name, output_file=out,
                                                          output_format="tiff"))
                self.assertEqual(result["status"], "ok", result)
                with Image.open(Path(tmp) / out) as derivative:
                    self.assertEqual(derivative.size, (43, 29))
                    self.assertEqual(derivative.convert("RGB").getpixel((1, 1)), (255, 255, 255))

    def test_gray_profile_thumbnail(self):
        import ctypes as c
        from ctypes.util import find_library
        from mcp_tools.boundary import run_job
        from mcp_tools.contracts import Thumbnail
        cms = c.CDLL(find_library("lcms2"))
        for name in ("cmsD50_xyY", "cmsBuildGamma", "cmsCreateGrayProfile"):
            getattr(cms, name).restype = c.c_void_p
        gamma = c.c_void_p(cms.cmsBuildGamma(None, c.c_double(2.2)))
        profile = c.c_void_p(cms.cmsCreateGrayProfile(c.c_void_p(cms.cmsD50_xyY()), gamma))
        buf = c.create_string_buffer(8192)
        size = c.c_uint32(len(buf))
        try:
            self.assertTrue(cms.cmsSaveProfileToMem(profile, buf, c.byref(size)))
        finally:
            cms.cmsCloseProfile(profile)
            cms.cmsFreeToneCurve(gamma)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, VIPS_MCP_INPUT_ROOT=tmp, VIPS_MCP_OUTPUT_ROOT=tmp,
        ):
            image = pyvips.Image.black(64, 48).new_from_image(128).copy(interpretation="b-w")
            image.set_type(pyvips.GValue.blob_type, "icc-profile-data", buf.raw[:int.from_bytes(buf.raw[:4], "big")])
            image.jpegsave(str(Path(tmp) / "gray.jpg"))
            result = run_job("thumbnail", Thumbnail(input_path="gray.jpg", output_file="small.png", width=32))
            self.assertEqual(result["status"], "ok", result)
            output = pyvips.Image.new_from_file(str(Path(tmp) / "small.png"))
            self.assertEqual((output.width, output.height, output.bands), (32, 24, 3))
            self.assertAlmostEqual(output.avg(), 128, delta=6)


class Conversion(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_heic_round_trip_and_batch(self):
        import pillow_heif
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            source = assets / "blue.png"
            Image.new("RGB", (63, 44), (23, 124, 201)).save(source)
            original = source.read_bytes()
            Image.new("RGBA", (64, 32), (10, 50, 90, 128)).save(assets / "alpha.png")

            async def check(session):
                async def call(tool, **args):
                    result = await session.call_tool(tool, args)
                    return result.structured_content

                listing = await call("list_image_formats")
                caps = await call("capabilities")
                self.assertEqual(caps["conversions"]["outputs"], listing["outputs"])
                self.assertTrue({"heic", "pgm", "ppm"} <= set(listing["inputs"]))
                self.assertIn(".heic", caps["output_extensions"]["convert_image"])
                for profile in ("preserve", "use_srgb"):
                    support = listing["profiles"][profile]
                    self.assertEqual(set(support["outputs"]), {"png", "jpeg", "webp", "tiff", "heic"})
                    extra = ["lossless_checked", "photo"] if profile == "preserve" else []
                    self.assertEqual(support["webp_modes"], ["lossy", "lossless", *extra])
                self.assertEqual(listing["formats"]["heic"]["compression"], "hevc")

                options = dict(input_path="assets/blue.png", output_format="heic", profile="use_srgb")
                mismatch = await call("convert_image", **options, output_file="wrong.avif")
                self.assertEqual(mismatch["code"], "invalid_input")
                self.assertFalse((root / "wrong.avif").exists())
                result = await call("convert_image", **options, output_file="test.heic")
                self.assertTrue(result["full_decode"] and result["lossy"], result)
                self.assertEqual(result["mime_type"], "image/heic")
                data = (root / "test.heic").read_bytes()
                self.assertEqual(data[4:12], b"ftypheic")
                heic = pillow_heif.open_heif(data)
                self.assertEqual((heic.size, heic.info["bit_depth"]), ((63, 44), 8))
                self.assertTrue(heic.info["icc_profile"])
                for actual, expected in zip(heic.to_pillow().getpixel((0, 0)), (23, 124, 201)):
                    self.assertAlmostEqual(actual, expected, delta=5)
                conflict = await call("convert_image", **options, output_file="test.heic")
                self.assertEqual(conflict["code"], "conflict")
                self.assertEqual((root / "test.heic").read_bytes(), data)
                back = await call("convert_image", input_path="test.heic", output_format="png",
                                  output_file="back.png")
                self.assertTrue(back["primary_only"])
                with Image.open(root / "back.png") as picture:
                    self.assertEqual(picture.size, (63, 44))
                    self.assertEqual(picture.info["icc_profile"], heic.info["icc_profile"])

                recipe = dict(input_directory="assets", output_directory="ready",
                              recipe=dict(output_format="heic", scale_percent=50, background="white"))
                preview = await call("prepare_image_batch", **recipe, dry_run=True)
                self.assertEqual(preview["status"], "ok", preview)
                self.assertFalse((root / "ready").exists())
                (assets / "broken.heic").write_bytes(b"invalid")
                applied = await call("prepare_image_batch", **recipe)
                self.assertEqual(applied["status"], "partial", applied)
                self.assertEqual([row["status"] for row in applied["results"]], ["ok", "ok", "error"])
                self.assertFalse((root / "ready/broken.heic").exists())
                image = pillow_heif.open_heif(root / "ready/alpha.heic").to_pillow()
                self.assertEqual((image.size, image.mode), ((32, 16), "RGB"))
                for actual, expected in zip(image.getpixel((0, 0)), (132, 152, 172)):
                    self.assertAlmostEqual(actual, expected, delta=5)
                glob = await call("convert_image", input_path="assets/*.png", output_format="heic",
                                  output_file="converted/")
                self.assertEqual(glob["status"], "partial")
                self.assertEqual(glob["results"][0]["code"], "invalid_input")
                self.assertFalse((root / "converted/alpha.heic").exists())
                self.assertTrue((root / "converted/blue.heic").exists())
                self.assertEqual(source.read_bytes(), original)

            await asyncio.wait_for(with_server(tmp, check), timeout=60)

    async def test_encoder_absent_bad_output_and_limits(self):
        from mcp_tools import decode, worker
        from mcp_tools.contracts import ToolError
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, VIPS_MCP_INPUT_ROOT=tmp, VIPS_MCP_OUTPUT_ROOT=tmp,
        ):
            root = Path(tmp)
            sample = pyvips.Image.black(32, 24, bands=3).copy(interpretation="srgb")
            sample.pngsave(str(root / "sample.png"))
            with patch.object(decode, "pillow_heif", None):
                caps = worker.conversion_formats(root, {"formats": {"heic": "decoded"},
                                                        "heic_fallback": {"decoded": False}})
                self.assertIn("heic", caps["inputs"])
                self.assertNotIn("heic", caps["outputs"])
                self.assertFalse(caps["formats"]["heic"]["available"])
                with self.assertRaises(ToolError) as missing:
                    worker.prepare_output(sample, "heic", {})
                self.assertEqual(missing.exception.code, "unsupported_capability")

            def avif(mode, size, data, target, **options):
                target.write(b"\0\0\0\x20ftypavif")

            with patch.object(decode.pillow_heif, "encode", side_effect=avif):
                with self.assertRaises(ToolError) as invalid:
                    worker.save_heic(sample, root / "wrong", 4096)
                self.assertEqual(invalid.exception.code, "native_failure")
            with patch("mcp_tools.boundary.MAX_OUTPUT_BYTES", 32):
                result = await mcp.call_tool("convert_image", dict(
                    input_path="sample.png", output_file="too-big.heic", output_format="heic"))
                self.assertEqual(result.structured_content["code"], "invalid_input", result)
                self.assertFalse((root / "too-big.heic").exists())
