import asyncio
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

import pyvips

from mcp_tools import boundary, worker
from server import mcp
from test_stdio import with_server


class ExpandedWorkflowsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="vips-mcp-expanded-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def constant(self, name, values, width, height):
        bands = len(values)
        image = pyvips.Image.black(width, height, bands=bands).new_from_image(values)
        image = image.copy(interpretation="b-w" if bands < 3 else "srgb")
        if name:
            image.pngsave(str(self.root / name))
        return image

    def open(self, name):
        return pyvips.Image.new_from_file(str(self.root / name))

    def sample(self, name, x=0, y=0):
        return self.open(name).getpoint(x, y)

    async def check_server(self, check):
        await asyncio.wait_for(with_server(str(self.root), check), timeout=60)

    async def call(self, session, name, *, error=None, **args):
        reply = await session.call_tool(name, args)
        data = reply.structured_content
        self.assertEqual(reply.is_error, error is not None, data)
        if error:
            self.assertEqual(data["code"], error)
        else:
            self.assertEqual(data["status"], "ok")
        return data

    async def test_mcp_35_sparse_review(self):
        for folder, color in (("z", [255, 0, 0]), ("a", [0, 0, 255])):
            (self.root / folder).mkdir()
            self.constant(folder + "/same.png", color, 120, 60)
        self.constant(".hidden.png", [30], 48, 32)
        (self.root / "bad.png").write_bytes(b"invalid")
        paths = ["z/same.png", "missing.png", ".hidden.png", "a/same.png",
                 "../escape.png", "bad.png", "z/same.png"]
        request = dict(input_paths=paths, output_directory="review", width=48)

        async def check(session):
            for dry in (True, False):
                result = await session.call_tool("review_images", {**request, **({} if dry else {"dry_run": False})})
                data = result.structured_content
                self.assertEqual((data["status"], data["dry_run"], data["next_index"]), ("partial", dry, None))
                rows = data["results"]
                self.assertEqual([r["index"] for r in rows], list(range(len(paths))))
                self.assertEqual([r.get("code", r["status"]) for r in rows],
                                 ["ok", "invalid_input", "invalid_input", "ok", "invalid_input",
                                  "unsupported_capability", "ok"])
                self.assertNotIn(".hidden", str(data))
                self.assertNotIn("escape", str(data))
                self.assertEqual((self.root / "review").exists(), not dry)
                for i in (0, 3, 6):
                    row = rows[i]
                    self.assertEqual((row["input_root"], row["input_path"]), (str(self.root), paths[i]))
                    self.assertEqual(row["output_file"], f"review/review-{i + 1:04}.png")
                    self.assertEqual((row["source"]["width"], row["source"]["height"]), (120, 60))
                    self.assertEqual((row["width"], row["height"]), (48, 24))
                    if not dry:
                        image = self.open(row["output_file"])
                        self.assertEqual((image.width, image.height), (48, 24))
                        self.assertEqual(image.getpoint(20, 12), [0, 0, 255] if i == 3 else [255, 0, 0])
            self.assertEqual(len(list((self.root / "review").iterdir())), 3)
            await self.call(session, "create_contact_sheet", order="given", columns=3,
                            input_paths=[r.get("output_file") for r in rows], output_file="sheet.png",
                            tile_width=48, tile_height=24, spacing=0)
            self.assertEqual(self.sample("sheet.png", 24, 12), [255, 0, 0])
            self.assertEqual(self.sample("sheet.png", 72, 12), [0, 0, 0])
            self.assertEqual(self.sample("sheet.png", 24, 36), [0, 0, 255])
            self.assertEqual(self.sample("sheet.png", 24, 60), [255, 0, 0])

        await self.check_server(check)

    async def test_mcp_35_chunk_resume(self):
        self.constant("photo.png", [90, 30, 40], 120, 60)
        size = (self.root / "photo.png").stat().st_size

        async def check(session):
            for key, limit in [("max_input_pixels", 7200), ("max_input_bytes", size)]:
                args = {"input_paths": ["photo.png"] * 2, "output_directory": key,
                        key: limit, "dry_run": False}
                first = (await session.call_tool("review_images", args)).structured_content
                self.assertEqual(first["next_index"], 1)
                self.assertEqual([r["status"] for r in first["results"]], ["ok", "deferred"])
                self.assertEqual(first["input_pixels"], 7200)
                self.assertLessEqual(first["reserved_input_bytes"], args.get("max_input_bytes", 268435456))
                self.assertFalse((self.root / key / "review-0002.png").exists())
                second = await self.call(session, "review_images", start_index=first["next_index"], **args)
                self.assertIsNone(second["next_index"])
                self.assertEqual([r["index"] for r in second["results"]], [1])
                self.assertTrue((self.root / key / "review-0002.png").exists())
            too_big = await session.call_tool("review_images", {
                "input_paths": ["photo.png"], "output_directory": "small", "max_input_pixels": 7199})
            self.assertIsNone(too_big.structured_content["next_index"])
            self.assertEqual(too_big.structured_content["results"][0]["code"], "invalid_input")

        await self.check_server(check)

    async def test_mcp_29_numbered_selection(self):
        self.constant("z.png", [30, 70, 80], 48, 32)
        self.constant("a.png", [240, 10, 10], 48, 32)

        async def check(session):
            caps = await self.call(session, "capabilities")
            for operation in ("crop_image", "create_contact_sheet"):
                self.assertEqual(caps["output_extensions"][operation], [".png"])
            args = dict(input_paths=["z.png", None, "a.png"], output_file="sheet.png", columns=2,
                        order="given", tile_ids=[1, None, 33], tile_width=48, tile_height=32)
            for bad in ({"tile_ids": [1, None, 1]}, {"tile_ids": [1, 2, 3]}, {"order": "path"}):
                await self.call(session, "create_contact_sheet", **{**args, **bad}, error="invalid_input")
            await self.call(session, "create_contact_sheet", **args)
            self.assertEqual(self.sample("sheet.png", 4, 2), [255] * 3)
            self.assertEqual(self.sample("sheet.png", 24, 16), [30, 70, 80])
            self.assertEqual(self.open("sheet.png").crop(52, 0, 48, 32).max(), 0)
            self.assertEqual(self.sample("sheet.png", 24, 52), [240, 10, 10])
            self.assertEqual(self.sample("sheet.png", 76, 52), [255] * 3)

        await self.check_server(check)

    async def test_composition_and_trim(self):
        self.constant("z.png", [12, 40, 220], 16, 16)
        self.constant("a.png", [240, 10, 10], 16, 16)
        self.constant("mark.png", [240, 10, 10, 128], 8, 8)
        patch_image = self.constant(None, [240, 10, 10], 60, 100)
        patch_image.embed(4, 4, 68, 108, extend="white").pngsave(str(self.root / "border.png"))
        self.constant("white.png", [255], 16, 16)

        async def check(session):
            for output, inputs in (("sheet.png", ["z.png", "a.png", "mark.png"]),
                                   ("repeat.png", ["mark.png", "a.png", "z.png"])):
                result = await self.call(
                    session, "create_contact_sheet", input_paths=inputs, output_file=output,
                    columns=2, tile_width=16, tile_height=16, background=[0, 20, 50],
                )
                self.assertEqual((result["width"], result["height"], result["bands"]), (36, 36, 3))
                self.assertEqual(self.sample(output, 0, 0), [240, 10, 10])
                self.assertEqual(self.sample(output, 24, 4), [120, 14, 29])
                self.assertEqual(self.sample(output, 0, 20), [12, 40, 220])
                self.assertEqual(self.sample(output, 16, 0), [0, 20, 50])
                self.assertEqual(self.sample(output, 20, 20), [0, 20, 50])
            result = await self.call(session, "compose_overlay", input_path="z.png", overlay_path="mark.png",
                                     output_file="over.png", anchor="ne", inset=2, opacity_percent=50)
            self.assertTrue(result["icc_present"])
            self.assertEqual(self.sample("over.png", 5, 2), [12, 40, 220, 255])
            for value, expected in zip(self.sample("over.png", 6, 2), [69, 32, 167, 255]):
                self.assertLessEqual(abs(value - expected), 1)
            await self.call(session, "compose_overlay", input_path="z.png", overlay_path="mark.png",
                            output_file="bad.png", inset=9, error="invalid_input")
            await self.call(session, "compose_overlay", input_path="z.png", overlay_path="a.png",
                            output_file="bad.png", error="invalid_input")
            result = await self.call(session, "flatten_alpha", input_path="mark.png", output_file="flat.png",
                                     background=[0, 20, 50])
            self.assertFalse(result["has_alpha"])
            self.assertEqual(self.sample("flat.png"), [120, 14, 29])
            result = await self.call(session, "trim_border", input_path="border.png", output_file="trim.png")
            self.assertEqual(result["rectangle"], {"left": 4, "top": 4, "width": 60, "height": 100})
            self.assertEqual(self.sample("trim.png"), [240, 10, 10])
            for source, options in (("border.png", {"min_width": 61}), ("white.png", {}), ("mark.png", {})):
                await self.call(session, "trim_border", input_path=source, output_file="bad.png",
                                error="invalid_input", **options)
            self.assertFalse((self.root / "bad.png").exists())

        await self.check_server(check)

    async def test_filters_histogram_and_mask(self):
        self.constant("scan.png", [64, 128], 8, 8)
        values = bytes(
            value
            for y in range(160)
            for x in range(320)
            for value in ((240, 10, 10) if 240 <= x < 300 and 30 <= y < 130 else (x // 2, 60, 90))
        )
        photo = pyvips.Image.new_from_memory(values, 320, 160, 3, "uchar").copy(interpretation="srgb")
        alpha = photo.bandjoin(128)
        alpha.pngsave(str(self.root / "photo.png"))
        stripe = pyvips.Image.new_from_memory(bytes([0, 63, 64, 255]), 4, 1, 1, "uchar")
        stripe.bandjoin(0).pngsave(str(self.root / "stripe.png"))

        async def check(session):
            await self.call(session, "adjust_tone", input_path="scan.png", output_file="tone.png")
            self.assertEqual(self.sample("tone.png"), [92, 128])
            for name, options, x, y, rgb in (
                ("sharpen_image", {}, 239, 80, [104, 46, 76]),
                ("denoise_image", {"preset": "median3"}, 240, 30, [120, 60, 90]),
                ("denoise_image", {"preset": "blur_mild"}, 240, 30, [190, 31, 43]),
            ):
                output = options.get("preset", "sharp") + ".png"
                await self.call(session, name, input_path="photo.png", output_file=output, **options)
                pixel = self.sample(output, x, y)
                for value, expected in zip(pixel[:3], rgb):
                    self.assertLessEqual(abs(value - expected), 2)
                self.assertEqual(pixel[3], 128)
            for bins in (16, 32, 64, 256):
                result = await self.call(session, "image_histogram", input_path="stripe.png", bins=bins)
                predicted = [0] * bins
                for value in (0, 63, 64, 255):
                    predicted[value * bins // 256] += 1
                self.assertEqual(result["counts"], predicted)
                self.assertEqual((result["sample_count"], result["clipped_low"], result["clipped_high"]), (4, 1, 1))
            await self.call(session, "image_histogram", input_path="scan.png", channel="red", error="invalid_input")
            result = await self.call(session, "make_mask", input_path="stripe.png", output_file="mask.png", threshold=64)
            self.assertEqual(result["bands"], 1)
            self.assertFalse(result["icc_present"])
            self.assertEqual([self.sample("mask.png", x)[0] for x in range(4)], [0, 0, 255, 255])

        await self.check_server(check)

    async def test_pages_and_tiled_tiff(self):
        first = self.constant("base.png", [10, 20, 30, 128], 320, 160)
        second = self.constant(None, [240, 10, 10], 320, 160)
        stack = first.extract_band(0, n=3).join(second, "vertical")
        stack.tiffsave(str(self.root / "pages.tif"), page_height=160)
        stack.gifsave(str(self.root / "pages.gif"), page_height=160)
        stack.webpsave(str(self.root / "pages.webp"), page_height=160, lossless=True)
        tagged = first.icc_transform("srgb", input_profile="srgb")
        tagged.pngsave(str(self.root / "tagged.png"))

        async def check(session):
            for extension in ("tif", "gif", "webp"):
                source, output = f"pages.{extension}", f"{extension}.png"
                result = await self.call(session, "extract_page", input_path=source, page_index=1, output_file=output)
                self.assertEqual((result["page_index"], result["page_count"], result["width"], result["height"]),
                                 (1, 2, 320, 160))
                self.assertEqual(self.sample(output)[:3], [240, 10, 10])
                native = pyvips.Image.new_from_file(str(self.root / source), page=1, n=1)
                self.assertEqual(self.sample(output), native.getpoint(0, 0))
                await self.call(session, "extract_page", input_path=source, page_index=2,
                                output_file="bad.png", error="invalid_input")
            await self.call(session, "extract_page", input_path="base.png", page_index=0,
                            output_file="bad.png", error="unsupported_capability")
            for size, pyramid, levels in ((128, True, 3), (256, False, 1)):
                output = f"tiled-{size}.tif"
                result = await self.call(session, "make_tiled_tiff", input_path="tagged.png",
                                         output_file=output, tile_size=size, pyramid=pyramid)
                self.assertEqual((result["levels"], result["compression"], result["tile_width"], result["tile_height"]),
                                 (levels, "deflate", size, size))
                self.assertEqual(result["mime_type"], "image/tiff")
                self.assertTrue(result["icc_present"])
                self.assertEqual(self.sample(output), [10, 20, 30, 128])
                data = (self.root / output).read_bytes()
                endian = "<" if data[:2] == b"II" else ">"
                offset, = struct.unpack_from(endian + "I", data, 4)
                count, = struct.unpack_from(endian + "H", data, offset)
                tags = {}
                for index in range(count):
                    start = offset + 2 + index * 12
                    tag, kind, items = struct.unpack_from(endian + "HHI", data, start)
                    if items == 1 and kind in (3, 4):
                        tags[tag], = struct.unpack_from(endian + ("H" if kind == 3 else "I"), data, start + 8)
                self.assertEqual((tags[259], tags[322], tags[323]), (8, size, size))
                if pyramid:
                    layer = pyvips.Image.tiffload(str(self.root / output), subifd=0)
                    self.assertEqual((layer.width, layer.height), (160, 80))
            self.assertFalse((self.root / "bad.png").exists())

        await self.check_server(check)

    async def test_directory_results_and_repeat_calls(self):
        self.constant("base.png", [20, 40, 90, 128], 320, 160)
        self.constant("gray.png", [10], 1, 1)

        async def check(session):
            directory = {"input_path": "base.png", "output_directory": "nested/deep"}
            await self.call(session, "make_image_pyramid", **directory, error="invalid_input")
            self.assertFalse((self.root / "nested").exists())
            for destination in ("nested/deep", "again"):
                args = {**directory, "output_directory": destination, "background": "white"}
                result = await self.call(session, "make_image_pyramid", **args)
                self.assertEqual(result["descriptor"], f"{destination}/image.dzi")
                self.assertEqual(result["tile_count"], 11)
                self.assertEqual(result["levels"], [
                    {"level": level, "tile_count": 1 if level < 9 else 2} for level in range(10)
                ])
                descriptor = ElementTree.parse(self.root / result["descriptor"]).getroot()
                self.assertEqual(descriptor.attrib, {"Format": "jpg", "Overlap": "1", "TileSize": "256"})
                self.assertEqual(descriptor[0].attrib, {"Height": "160", "Width": "320"})
                path = f"{destination}/image_files/9/1_0.jpg"
                tile = self.open(path)
                self.assertEqual((tile.width, tile.height, tile.bands), (65, 160, 3))
                for sample, value in zip(tile.getpoint(0, 0), [137, 147, 172]):
                    self.assertLessEqual(abs(sample - value), 4)
                self.assertEqual(len(list((self.root / destination).rglob("*.jpg"))), 11)
                await self.call(session, "make_image_pyramid", **args, error="conflict")
            args = {"input_path": "base.png", "output_directory": "channels", "channels": ["alpha", "red", "luma"]}
            result = await self.call(session, "split_channels", **args)
            self.assertEqual([item["channel"] for item in result["channels"]], args["channels"])
            self.assertEqual([item["output_file"] for item in result["channels"]],
                             ["channels/alpha.png", "channels/red.png", "channels/luma.png"])
            self.assertEqual(self.sample("channels/alpha.png"), [128])
            self.assertEqual(self.sample("channels/red.png"), [20])
            self.assertTrue(all(item["bands"] == 1 and not item["icc_present"] for item in result["channels"]))
            await self.call(session, "split_channels", **args, error="conflict")
            await self.call(session, "split_channels", **{**args, "input_path": "gray.png",
                                                           "output_directory": "bad"}, error="invalid_input")
            self.assertFalse((self.root / "bad").exists())

        await self.check_server(check)

    async def test_limits_preflight_and_atomic_directory_conflict(self):
        self.constant("actual.png", [40, 50, 60, 64], 320, 160)
        self.constant("big.png", [20], 7100, 3000)
        (self.root / "outside").symlink_to(self.root.parent, target_is_directory=True)
        env = {"VIPS_MCP_INPUT_ROOT": str(self.root), "VIPS_MCP_OUTPUT_ROOT": str(self.root)}
        with patch.dict(os.environ, env):
            cases = (
                ("compose_overlay", {"input_path": "actual.png", "overlay_path": "outside/mark.png",
                                     "output_file": "missing.png"}),
                ("create_contact_sheet", {"input_paths": ["actual*.png"], "output_file": "missing.png"}),
                ("make_image_pyramid", {"input_path": "actual.png", "output_directory": "outside/deep"}),
            )
            with patch("mcp_tools.boundary.invoke_worker") as native:
                for name, args in cases:
                    await self.call(mcp, name, **args, error="invalid_input")
                native.assert_not_called()
            await self.call(mcp, "create_contact_sheet", input_paths=["big.png"] * 2,
                            output_file="missing.png", error="invalid_input")
            await self.call(mcp, "compose_overlay", input_path="big.png", overlay_path="big.png",
                            output_file="missing.png", error="invalid_input")
            with self.assertRaisesRegex(worker.ToolError, "1024-tile"):
                worker.pyramid_layout(8192, 8192)
            with patch.object(boundary, "MAX_OUTPUT_BYTES", 80):
                await self.call(mcp, "make_image_pyramid", input_path="actual.png", output_directory="pyramid",
                                background="white", error="invalid_input")
                await self.call(mcp, "make_tiled_tiff", input_path="actual.png", output_file="missing.tif",
                                error="invalid_input")
            with patch.object(boundary, "MAX_BATCH_BYTES", 210):
                await self.call(mcp, "split_channels", input_path="actual.png", output_directory="limited",
                                channels=["red", "alpha"], error="invalid_input")
            self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["actual.png", "big.png", "outside"])

            def race(*args):
                result = boundary_worker(*args)
                (self.root / "raced").mkdir()
                return result

            boundary_worker = boundary.invoke_worker
            with patch.object(boundary, "invoke_worker", side_effect=race):
                await self.call(mcp, "split_channels", input_path="actual.png", output_directory="raced",
                                channels=["red", "alpha"], error="conflict")
            self.assertEqual(list((self.root / "raced").iterdir()), [])
            self.assertFalse(list(self.root.glob(".vips-*")))
