import asyncio
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_stdio import native_header, with_server


class CoreWorkflowsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="vips-mcp-core-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def native(self, *args):
        return subprocess.check_output(args, cwd=self.root, text=True, timeout=10).strip()

    def vips(self, *args):
        return self.native("vips", *args)

    def header(self, path, field):
        return self.native("vipsheader", "-f", field, path)

    def shape(self, path):
        return tuple(int(value) for value in native_header(self.root / path, ("width", "height", "bands")))

    def sample(self, path, x=0, y=0):
        return tuple(int(value) for value in self.vips("getpoint", path, str(x), str(y)).split())

    def photo(self, path="photo.png"):
        # The red patch sits right of the center. The gradient distinguishes mirror directions.
        samples = bytes(
            value
            for y in range(160)
            for x in range(320)
            for value in ((240, 10, 10) if 240 <= x < 300 and 30 <= y < 130 else (x // 2, 60, 90))
        )
        (self.root / "photo.ppm").write_bytes(b"P6\n320 160\n255\n" + samples)
        self.vips("pngsave", "photo.ppm", path)

    async def call(self, session, name, *, error=None, **args):
        result = await session.call_tool(name, args)
        self.assertEqual(result.is_error, error is not None, result.structured_content)
        if error:
            self.assertEqual(result.structured_content["code"], error)
            if "output_file" in args:
                self.assertFalse((self.root / args["output_file"]).exists())
        return result.structured_content

    async def test_checked_webp(self):
        from PIL import Image
        photo = Image.new("RGB", (31, 19), (7, 40, 127))
        photo.putpixel((30, 18), (199, 31, 39))
        photo.save(self.root / "photo.jpg", quality=96)
        (self.root / "motion.jpg").write_bytes((self.root / "photo.jpg").read_bytes() + b"extra")
        for suffix in ("png", "gif", "tiff"):
            photo.save(self.root / f"in.{suffix}")
            photo.save(self.root / f"pages.{suffix}", save_all=True,
                       append_images=[Image.new("RGB", photo.size, "white")])

        async def check(session):
            for suffix in ("png", "gif", "tiff"):
                output = f"{suffix}.webp"
                options = dict(output_format="webp", webp_mode="lossless_checked")
                result = await self.call(session, "convert_image", input_path=f"in.{suffix}",
                                         output_file=output, **options)
                self.assertTrue(result["pixels_verified"] and result["full_decode"])
                self.assertEqual(result["metadata_policy"], "sidecar_required")
                with Image.open(self.root / output) as decoded:
                    self.assertNotIn("exif", decoded.info)
                    self.assertEqual(decoded.convert("RGB").tobytes(), photo.tobytes())
                await self.call(session, "convert_image", input_path=f"pages.{suffix}",
                                output_file="bad.webp", error="unsupported_capability", **options)
            await self.call(session, "convert_image", input_path="motion.jpg", output_file="motion.webp",
                            error="unsupported_capability", **options)
            for mode in ("lossless_checked", "photo"):
                output = mode + ".webp"
                result = await self.call(session, "convert_image", input_path="photo.jpg", output_file=output,
                                         webp_mode=mode, output_format="webp")
                self.assertEqual(result["lossy"], mode == "photo")
                self.assertEqual(result["pixels_verified"], mode != "photo")
                pair = dict(left=dict(source_id="jpeg", path="photo.jpg"),
                            right=dict(source_id="webp", path=output))
                report = await self.call(session, "compare_renderings", pairs=[pair])
                row = report["results"][0]
                self.assertFalse(row["removal_authorized"])
                self.assertEqual(row["status"], "ok", row)
                if mode == "lossless_checked":
                    self.assertEqual(row["assessment"]["peak_error"], 0)

        await asyncio.wait_for(with_server(str(self.root), check), timeout=90)

    async def test_headline_percentage_and_directory_recipe(self):
        (self.root / "photos").mkdir()
        self.photo("photos/z.png")
        self.vips("jpegsave", "photos/z.png", "photos/a.jpg")
        (self.root / "photos" / "readme.txt").write_text("Synthetic fixture.")
        (self.root / "photos" / "nested").mkdir()
        self.vips("copy", "photos/z.png", "photos/nested/ignored.png")
        self.vips("extract_area", "photos/z.png", "odd.png", "0", "0", "7", "5")

        async def check(session):
            for source, percent, output, expected in (
                ("photos/z.png", 75, "to-75.png", (240, 120, 3)),
                ("photos/z.png", 25, "by-75.png", (80, 40, 3)),
                ("odd.png", 50, "round.png", (4, 3, 3)),
            ):
                await self.call(session, "resize_image", input_path=source,
                                scale_percent=percent, output_file=output)
                self.assertEqual(self.shape(output), expected)
            await self.call(session, "resize_image", input_path="photos/z.png",
                            fit={"width": 80, "height": 60}, output_file="fit.png")
            self.assertEqual(self.shape("fit.png"), (80, 40, 3))
            await self.call(session, "resize_image", error="invalid_input", input_path="photos/z.png",
                            scale_percent=0, output_file="bad.png")
            glob = await self.call(session, "resize_image", input_path="photos/*.*g",
                                   output_file="glob", scale_percent=75)
            self.assertEqual([item["output_file"] for item in glob["results"]], ["glob/a.png", "glob/z.png"])
            self.assertEqual(self.shape("glob/a.png"), (240, 120, 3))
            self.assertEqual(self.shape("glob/z.png"), (240, 120, 3))

            request = {
                "input_directory": "photos", "output_directory": "web",
                "recipe": {"scale_percent": 75, "output_format": "jpeg"},
            }
            preview = await self.call(session, "prepare_image_batch", dry_run=True, **request)
            self.assertTrue(preview["dry_run"])
            self.assertEqual([item["input_path"] for item in preview["results"]], ["photos/a.jpg", "photos/z.png"])
            self.assertEqual([item["output_file"] for item in preview["results"]], ["web/a.jpg", "web/z.jpg"])
            self.assertEqual([item["status"] for item in preview["results"]], ["ok", "ok"])
            self.assertFalse((self.root / "web").exists())
            self.assertEqual((await self.call(session, "prepare_image_batch", **request))["status"], "ok")
            self.assertEqual(self.shape("web/a.jpg"), (240, 120, 3))
            self.assertEqual(self.shape("web/z.jpg"), (240, 120, 3))

            (self.root / "photos" / "broken.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            partial = await self.call(session, "prepare_image_batch", **{**request, "output_directory": "partial"})
            self.assertEqual(partial["status"], "partial")
            self.assertEqual([item["status"] for item in partial["results"]], ["ok", "error", "ok"])
            self.assertEqual(partial["results"][1]["code"], "native_failure")
            self.assertFalse((self.root / "partial" / "broken.jpg").exists())
            self.vips("copy", "photos/z.png", "photos/a.png")
            await self.call(session, "prepare_image_batch", error="conflict",
                            **{**request, "output_directory": "collision"})
            self.assertFalse((self.root / "collision").exists())

        await asyncio.wait_for(with_server(str(self.root), check), timeout=90)

    async def test_orientation_geometry_and_thumbnail(self):
        self.photo()
        self.vips("jpegsave", "photo.png", "plain.jpg")
        jpeg = (self.root / "plain.jpg").read_bytes()
        exif = b"Exif\0\0" + struct.pack("<2sHIHHHIII", b"II", 42, 8, 1, 274, 3, 1, 6, 0)
        (self.root / "oriented.jpg").write_bytes(
            jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + jpeg[2:]
        )
        self.vips("black", "gray.png", "7", "5")
        self.vips("bandjoin_const", "gray.png", "gray-alpha.png", "128")

        async def check(session):
            call = self.call
            info = await call(session, "get_info", input_path="oriented.jpg")
            self.assertEqual((info["stored_width"], info["stored_height"]), (320, 160))
            self.assertEqual((info["width"], info["height"], info["orientation"]), (160, 320, 6))
            self.assertEqual(self.header("oriented.jpg", "orientation"), "6")
            self.assertEqual((info["mime_type"], info["page_count"]), ("image/jpeg", 1))
            await call(session, "get_info", error="invalid_input", input_path="oriented.jpg", page_index=1)
            await call(session, "rotate_image", input_path="oriented.jpg", output_file="upright.png")
            self.assertEqual(self.shape("upright.png"), (160, 320, 3))
            await call(session, "rotate_image", input_path="oriented.jpg", rotation=90, output_file="turned.png")
            self.assertEqual(self.shape("turned.png"), (320, 160, 3))
            await call(session, "rotate_image", error="invalid_input", input_path="photo.png",
                       rotation=17, output_file="bad.png")
            await call(session, "flip_image", input_path="photo.png", direction="horizontal", output_file="flip.png")
            self.assertEqual(self.sample("flip.png"), (159, 60, 90))
            await call(session, "flip_image", error="invalid_input", input_path="photo.png",
                       direction="both", output_file="bad.png")
            await call(session, "crop_image", input_path="oriented.jpg", output_file="crop.png",
                       left=40, top=250, width=10, height=10)
            self.assertEqual(self.shape("crop.png"), (10, 10, 3))
            self.assertEqual(self.sample("crop.png"), self.sample("upright.png", 40, 250))
            self.assertGreater(self.sample("crop.png")[0], 220)
            await call(session, "crop_image", error="invalid_input", input_path="oriented.jpg",
                       output_file="bad.png", left=155, top=0, width=10, height=10)
            await call(session, "pad_image", input_path="gray-alpha.png", output_file="padded.png",
                       width=10, height=8, background="white")
            self.assertEqual(self.shape("padded.png"), (10, 8, 2))
            self.assertEqual(self.sample("padded.png"), (255, 255))
            self.assertEqual(self.sample("padded.png", 1, 1), (0, 128))
            self.assertEqual(self.sample("padded.png", 8, 6), (255, 255))
            await call(session, "pad_image", input_path="gray.png", output_file="transparent.png",
                       width=10, height=8, background="transparent")
            self.assertEqual(self.sample("transparent.png"), (0, 0))
            self.assertEqual(self.sample("transparent.png", 1, 1), (0, 255))
            await call(session, "pad_image", error="invalid_input", input_path="photo.png",
                       width=10, height=8, background=[256, 0, 0], output_file="bad.png")
            await call(session, "thumbnail", input_path="oriented.jpg", output_file="thumb.png",
                       width=80, height=60)
            self.assertEqual(self.shape("thumb.png"), (30, 60, 3))
            for crop in ("centre", "attention"):
                await call(session, "thumbnail", input_path="photo.png", output_file=f"{crop}.png",
                           width=64, mode="fill", crop=crop)
                self.assertEqual(self.shape(f"{crop}.png"), (64, 64, 3))
            self.assertLess(self.sample("centre.png", 32, 32)[0], 100)
            self.assertGreater(self.sample("attention.png", 32, 32)[0], 220)
            await call(session, "thumbnail", error="invalid_input", input_path="photo.png", width=512,
                       mode="fill", output_file="bad.png")

        await asyncio.wait_for(with_server(str(self.root), check), timeout=90)

    async def test_codecs_alpha_and_color(self):
        self.photo()
        self.vips("bandjoin_const", "photo.png", "alpha.png", "128")
        self.vips("icc_transform", "alpha.png", "p3.png", "p3", "--input-profile", "srgb")
        self.vips("black", "gray.png", "4", "4")
        self.vips("bandjoin_const", "gray.png", "gray-alpha.png", "128")
        (self.root / "edge.ppm").write_bytes(
            b"P6\n32 4\n255\n" + (b"\xff\0\0" * 16 + b"\0\0\xff" * 16) * 4
        )
        (self.root / "edge.pgm").write_bytes(b"P5\n32 4\n255\n" + (bytes(16) + b"\xff" * 16) * 4)
        self.vips("bandjoin", "edge.ppm edge.pgm", "edge.png")
        self.vips("cast", "gray.png", "wide.v", "ushort")
        self.vips("pngsave", "wide.v", "wide.png", "--bitdepth", "16")

        async def check(session):
            call = self.call
            for output, codec, options in (
                ("export.png", "png", {}),
                ("export.webp", "webp", {"webp_mode": "lossless"}),
                ("lossy.webp", "webp", {}),
                ("export.jpg", "jpeg", {"background": "white"}),
            ):
                data = await call(session, "convert_image", input_path="alpha.png",
                                  output_file=output, output_format=codec, **options)
                self.assertEqual(data["mime_type"], f"image/{codec}")
                self.assertEqual(self.shape(output), (320, 160, 3 if codec == "jpeg" else 4))
            self.assertEqual(self.sample("export.png"), self.sample("alpha.png"))
            self.assertEqual(self.sample("export.webp"), self.sample("alpha.png"))
            lossy = self.sample("lossy.webp")
            self.assertEqual(lossy[3], 128)
            self.assertTrue(all(abs(a - b) <= 8 for a, b in zip(lossy[:3], (0, 60, 90))))
            self.assertTrue(all(abs(a - b) <= 5 for a, b in zip(self.sample("export.jpg"), (127, 157, 172))))
            await call(session, "convert_image", error="invalid_input", input_path="alpha.png",
                       output_format="jpeg", output_file="bad.jpg")

            for tool, args in (
                ("thumbnail", {"width": 2}),
                ("resize_image", {"scale_percent": 6}),
            ):
                output = f"edge-{tool}.png"
                await call(session, tool, input_path="edge.png", output_file=output, **args)
                red, green, blue, alpha = self.sample(output)
                self.assertEqual((red, green), (0, 0))
                self.assertGreater(blue, 245)
                self.assertGreater(alpha, 0)
                self.assertLess(alpha, 64)

            preserved = await call(session, "convert_color_profile", profile="preserve",
                                   input_path="p3.png", output_file="preserved.png")
            self.assertTrue(preserved["icc_present"])
            self.assertEqual(self.header("preserved.png", "icc-profile-data"), self.header("p3.png", "icc-profile-data"))
            converted = await call(session, "convert_color_profile", input_path="p3.png", output_file="srgb.png")
            self.assertTrue(converted["icc_present"])
            self.assertNotEqual(self.header("srgb.png", "icc-profile-data"), self.header("p3.png", "icc-profile-data"))
            sample = self.sample("srgb.png")
            self.assertEqual(sample[3], 128)
            self.assertTrue(all(abs(a - b) <= 3 for a, b in zip(sample[:3], (0, 60, 90))))
            await call(session, "convert_color_profile", input_path="gray-alpha.png", output_file="gray-srgb.png")
            self.assertEqual(self.sample("gray-srgb.png"), (0, 0, 0, 128))
            stripped = await call(session, "strip_icc", input_path="p3.png", output_file="stripped.png")
            self.assertFalse(stripped["icc_present"])
            self.vips("subtract", "p3.png", "stripped.png", "delta.v")
            self.vips("abs", "delta.v", "absolute.v")
            self.assertEqual(float(self.vips("max", "absolute.v")), 0)
            info = await call(session, "get_info", input_path="wide.png")
            self.assertEqual(info["capability_notices"], ["unsupported_pixel_layout"])
            for tool in ("convert_color_profile", "strip_icc"):
                await call(session, tool, error="unsupported_capability",
                           input_path="wide.png", output_file="bad.png")

        await asyncio.wait_for(with_server(str(self.root), check), timeout=90)

    async def test_long_gif_inspection(self):
        from PIL import Image
        frames = [Image.new("RGB", (8, 6), (i, 10, 20)) for i in range(164)]
        for count in (32, 33, 164):
            frames[0].save(self.root / f"{count}.gif", save_all=True, duration=30,
                           append_images=frames[1:count], optimize=False)
        frames[0].save(self.root / "pages.tif", save_all=True, append_images=frames[1:33])

        async def check(session):
            for count in (32, 33, 164):
                info = await self.call(session, "get_info", input_path=f"{count}.gif")
                self.assertEqual((info["page_index"], info["page_count"]), (0, count))
                self.assertEqual((info["width"], info["height"]), (8, 6))
                self.assertEqual(info["capability_notices"], ["gif_inspection_only"] if count > 32 else [])
            await self.call(session, "extract_page", input_path="32.gif", page_index=31, output_file="last.png")
            await self.call(session, "get_info", input_path="33.gif", page_index=1, error="invalid_input")
            await self.call(session, "get_info", input_path="pages.tif", error="invalid_input")
            await self.call(session, "verify_decode", input_path="33.gif", error="invalid_input")
            await self.call(session, "extract_page", input_path="33.gif", page_index=0,
                            output_file="blocked.png", error="invalid_input")
            for dry in (True, False):
                reply = await session.call_tool("review_images", dict(
                    input_paths=["164.gif", "32.gif"], output_directory="review", width=48, dry_run=dry))
                result = reply.structured_content
                self.assertEqual(result["status"], "partial")
                long, short = result["results"]
                self.assertEqual(long["code"], "invalid_input")
                self.assertEqual(long["source"]["page_count"], 164)
                self.assertEqual(long["source"]["capability_notices"], ["gif_inspection_only"])
                self.assertFalse((self.root / "review/review-0001.png").exists())
                self.assertEqual(short["status"], "ok")
                self.assertEqual((self.root / "review/review-0002.png").exists(), not dry)

        await asyncio.wait_for(with_server(str(self.root), check), timeout=90)

    async def test_select_single_page(self):
        self.vips("black", "black.png", "8", "6")
        self.vips("invert", "black.png", "white.png")
        self.vips("join", "black.png", "white.png", "stack.v", "vertical")
        self.vips("tiffsave", "stack.v", "pages.tif", "--page-height", "6")
        self.vips("gifsave", "stack.v", "pages.gif", "--page-height", "6")
        self.vips("webpsave", "stack.v", "pages.webp", "--page-height", "6", "--lossless")

        async def check(session):
            for extension in ("tif", "gif", "webp"):
                source = f"pages.{extension}"
                self.assertEqual(self.header(source, "n-pages"), "2")
                for page in (0, 1):
                    args = {"input_path": source}
                    if page:
                        args["page_index"] = page
                    info = await self.call(session, "get_info", **args)
                    self.assertEqual((info["page_index"], info["page_count"]), (page, 2))
                    output = f"{extension}-{page}.png"
                    await self.call(session, "rotate_image", output_file=output, **args)
                    self.assertEqual(self.shape(output)[:2], (8, 6))
                    self.assertEqual(self.sample(output)[0], page * 255)
                await self.call(session, "get_info", error="invalid_input", input_path=source, page_index=2)

        await asyncio.wait_for(with_server(str(self.root), check), timeout=90)
