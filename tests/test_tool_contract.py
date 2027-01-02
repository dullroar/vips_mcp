import asyncio
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import mcp
from test_stdio import with_server

INPUT = {"input_path": "source.png", "output_file": "out.png"}
SCHEMAS = {
    "compare_renderings": {"pairs", "offset", "limit"},
    "recover_preview": {"width", "acknowledge_partial"},
    "preflight_publish": {"output_file", "operation"},
    "list_roots": set(), "capabilities": {"contract_version", "tool", "limit", "cursor"},
    "list_image_formats": set(), "verify_decode": {"input_path", "page_index"},
    "verify_webp_pixels": {"source", "final", "source_sha256", "final_sha256", "preview_sha256"},
    "get_info": {"input_path", "page_index"},
    "review_images": {"input_paths", "output_directory", "width", "dry_run", "start_index",
                      "max_input_pixels", "max_input_bytes"},
    "convert_image": {"output_format", "webp_mode", "profile", "background"},
    "resize_image": {"scale_percent", "fit"},
    "thumbnail": {"width", "height", "mode", "crop", "allow_upscale"},
    "rotate_image": {"rotation"},
    "flip_image": {"direction"},
    "crop_image": {"left", "top", "width", "height"},
    "pad_image": {"width", "height", "background", "allow_upscale"},
    "prepare_image_batch": {"input_directory", "output_directory", "dry_run", "recipe"},
    "convert_color_profile": {"profile"},
    "strip_icc": set(),
    "create_contact_sheet": {"input_paths", "output_file", "columns", "tile_width", "tile_height",
                             "spacing", "background", "order", "tile_ids"},
    "compose_overlay": {"overlay_path", "anchor", "inset", "opacity_percent"},
    "flatten_alpha": {"background"},
    "trim_border": {"background", "threshold", "min_width", "min_height"},
    "adjust_tone": {"preset"},
    "sharpen_image": {"preset"},
    "denoise_image": {"preset"},
    "image_histogram": {"input_path", "page_index", "channel", "bins"},
    "extract_page": set(),
    "make_image_pyramid": {"input_path", "page_index", "output_directory", "background"},
    "split_channels": {"input_path", "page_index", "output_directory", "channels"},
    "make_mask": {"threshold"},
    "make_tiled_tiff": {"tile_size", "compression", "pyramid"},
}


class ContractTest(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_discovery_and_rejection(self):
        async def check(session):
            catalog = (await session.list_tools()).tools
            tools = {tool.name: tool.input_schema for tool in catalog}
            for tool in catalog:
                if tool.name in {"crop_image", "create_contact_sheet"}:
                    self.assertIn(".png", tool.description)
            self.assertEqual(set(tools), set(SCHEMAS))
            for name, fields in SCHEMAS.items():
                with self.subTest(name=name):
                    common = {"input_path", "output_file", "page_index"}
                    if name in {"list_roots", "list_image_formats", "preflight_publish", "capabilities", "verify_decode", "get_info", "prepare_image_batch", "create_contact_sheet",
                                "verify_webp_pixels", "review_images", "compare_renderings", "image_histogram", "make_image_pyramid", "split_channels"}:
                        common = set()
                    if name not in {"list_roots", "capabilities", "list_image_formats"}:
                        common.update({"input_root", "output_root", "include_hidden",
                                       "allow_hydration", "allow_appdata_write"})
                    self.assertEqual(set(tools[name]["properties"]), common | fields)
                    self.assertIs(tools[name]["additionalProperties"], False)
            roots = await session.call_tool("list_roots", {})
            self.assertFalse(roots.is_error, roots)
            self.assertIn(work, roots.structured_content["input_roots"])
            self.assertEqual(
                tools["convert_image"]["properties"]["output_format"]["enum"],
                ["jpeg", "png", "webp", "tiff", "heic"],
            )
            self.assertIs(tools["resize_image"]["$defs"]["Fit"]["additionalProperties"], False)
            recipe = tools["prepare_image_batch"]["$defs"]["BatchRecipe"]
            self.assertIs(recipe["additionalProperties"], False)
            self.assertEqual(recipe["required"], ["output_format"])
            self.assertIn("page_index", tools["extract_page"]["required"])
            for name, args, code in (
                ("vips_passthrough", {}, "unsupported_capability"),
                ("flip_image", {**INPUT, "direction": "diagonal"}, "invalid_input"),
                ("resize_image", {**INPUT, "scale_percent": 50, "extra_args": []}, "invalid_input"),
            ):
                result = await session.call_tool(name, args)
                self.assertTrue(result.is_error)
                self.assertEqual(result.structured_content["code"], code)

        with tempfile.TemporaryDirectory() as work:
            await asyncio.wait_for(with_server(work, check), timeout=30)

    async def test_invalid_schema_never_enters_job(self):
        cases = (
            ("resize_image", {**INPUT, "scale_percent": "75"}),
            ("resize_image", {**INPUT, "scale_percent": 75, "fit": {"width": 5, "height": 5}}),
            ("resize_image", {**INPUT, "fit": {"width": 5, "height": 5, "argument": True}}),
            *(("review_images", {"input_paths": ["a.png"], "output_directory": "out", **fields})
              for fields in ({"input_paths": ["a.png"] * 33}, {"input_paths": []}, {"start_index": 1},
                             {"max_input_bytes": 268435457}, {"max_input_pixels": 160000001},
                             {"max_input_pixels": 0}, {"width": 1025}, {"dry_run": "false"})),
            ("thumbnail", {**INPUT, "width": 8193}),
            ("thumbnail", {**INPUT, "width": 8192, "mode": "fill"}),
            ("thumbnail", {**INPUT, "width": 20, "crop": "attention"}),
            ("rotate_image", {**INPUT, "rotation": 90.0}),
            ("rotate_image", {**INPUT, "rotation": 17}),
            ("convert_image", {**INPUT, "output_format": "pdf"}),
            ("convert_image", {**INPUT, "output_format": "png", "webp_mode": "lossless"}),
            ("convert_image", {**INPUT, "output_format": "jpeg", "background": [300, 0, 0]}),
            ("crop_image", {**INPUT, "left": -1, "top": 0, "width": 2, "height": 2}),
            ("pad_image", {**INPUT, "width": 8192, "height": 8192}),
            ("prepare_image_batch", {
                "input_directory": "in", "output_directory": "out",
                "recipe": {"output_format": "png", "extra_args": []},
            }),
            ("create_contact_sheet", {"input_paths": ["source.png"] * 33, "output_file": "sheet.png"}),
            ("create_contact_sheet", {"input_paths": ["source.png"] * 16, "output_file": "sheet.png",
                                      "columns": 1, "tile_height": 1024}),
            ("compose_overlay", {**INPUT, "overlay_path": "mark.png", "opacity_percent": 101}),
            ("compose_overlay", {**INPUT, "overlay_path": "mark.png", "anchor": "centre", "inset": 1}),
            ("flatten_alpha", {**INPUT, "background": "transparent"}),
            ("trim_border", {**INPUT, "threshold": 65}),
            ("adjust_tone", {**INPUT, "gamma": 1.1}),
            ("sharpen_image", {**INPUT, "preset": "strong"}),
            ("denoise_image", {**INPUT, "preset": "kernel"}),
            ("image_histogram", {"input_path": "source.png", "bins": 16.0}),
            ("extract_page", INPUT),
            ("extract_page", {**INPUT, "page_index": 32}),
            ("make_image_pyramid", {"input_path": "source.png", "output_directory": "deep",
                                    "tile_size": 128}),
            ("split_channels", {"input_path": "source.png", "output_directory": "channels",
                                "channels": ["red", "red"]}),
            ("make_mask", {**INPUT, "threshold": -1}),
            ("make_tiled_tiff", {**INPUT, "tile_size": 127}),
        )
        with patch("server.run_job") as job:
            for name, args in cases:
                with self.subTest(name=name, args=args):
                    response = await mcp.call_tool(name, args)
                    self.assertTrue(response.is_error)
                    self.assertEqual(response.structured_content["code"], "invalid_input")
            job.assert_not_called()


class FilesystemContractTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.inputs = self.work / "inputs"
        self.outputs = self.work / "outputs"
        self.inputs.mkdir()
        self.outputs.mkdir()
        env = patch.dict(
            os.environ, VIPS_MCP_INPUT_ROOT=str(self.inputs), VIPS_MCP_OUTPUT_ROOT=str(self.outputs)
        )
        env.start()
        self.addCleanup(env.stop)

    def image(self, name, *options):
        subprocess.run(
            ["vips", "black", str(self.inputs / name), "40", "30", *options],
            check=True, timeout=10,
        )

    async def test_paths_conflicts_and_formats_rejected_before_native_dispatch(self):
        self.image("source.png")
        (self.inputs / "document.png").write_bytes(b"<svg/>")
        (self.work / "outside.png").write_bytes(b"Outside")
        (self.inputs / "escape.png").symlink_to(self.work / "outside.png")
        (self.outputs / "escape").symlink_to(self.work, target_is_directory=True)
        (self.outputs / "existing.png").write_bytes(b"Keep this file.")
        cases = [
            ({"input_path": value}, "invalid_input")
            for value in ("", "../outside.png", "/source.png", "https://example.org/a.png",
                          "source.png[page=2]", "a\\source.png", "source.png\0",
                          str(self.work / "outside.png"), "é" * 257, "escape.png")
        ]
        cases += [
            ({"input_path": "document.png"}, "unsupported_capability"),
            ({"output_file": "escape/new.png"}, "invalid_input"),
            ({"output_file": "existing.png"}, "conflict"),
            ({"output_file": "out.svg"}, "invalid_input"),
            ({"page_index": 1}, "invalid_input"),
        ]
        with patch("mcp_tools.boundary.invoke_worker") as worker:
            for changes, code in cases:
                with self.subTest(changes=changes):
                    result = await mcp.call_tool("resize_image", {**INPUT, "scale_percent": 75, **changes})
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.structured_content["code"], code)
            worker.assert_not_called()
        self.assertEqual((self.outputs / "existing.png").read_bytes(), b"Keep this file.")
        self.assertFalse((self.work / "new.png").exists())

    async def test_scoped_absolute_paths_and_hidden_batch(self):
        album = self.inputs / "album"
        exports = self.outputs / "exports"
        album.mkdir()
        exports.mkdir()
        self.image("album/visible.png")
        self.image("album/.hidden.png")
        self.image("other.png")
        options = {"input_root": str(album), "output_root": str(exports)}
        request = {**options, "input_directory": ".", "output_directory": ".",
                   "dry_run": False, "recipe": {"output_format": "png"}}
        response = await mcp.call_tool("prepare_image_batch", request)
        self.assertFalse(response.is_error, response)
        self.assertEqual([item.name for item in exports.iterdir()], ["visible.png"])
        absolute = {"input_path": str(album / ".hidden.png")}
        self.assertTrue((await mcp.call_tool("get_info", absolute)).is_error)
        explicit = await mcp.call_tool("get_info", {**absolute, "include_hidden": True})
        self.assertFalse(explicit.is_error, explicit)
        with patch("mcp_tools.boundary.invoke_worker") as worker:
            wrong = str(self.inputs / "other.png")
            for tool, args in [
                ("get_info", {"input_path": wrong}),
                ("get_info", {**absolute, "include_hidden": "true"}),
                ("compose_overlay", {"input_path": "visible.png", "overlay_path": wrong, "output_file": "o.png"}),
                ("create_contact_sheet", {"input_paths": ["visible.png", wrong], "output_file": "sheet.png"}),
                ("resize_image", {"input_path": "visible.png", "scale_percent": 50,
                                  "output_file": str(self.outputs / "elsewhere.png")}),
            ]:
                with self.subTest(tool=tool):
                    self.assertTrue((await mcp.call_tool(tool, {**options, **args})).is_error)
            worker.assert_not_called()
        self.assertFalse((await mcp.call_tool("get_info", {"input_path": wrong})).is_error)

    async def test_mcp_35_scoped_inspection_and_preflight(self):
        album = self.inputs / "album"
        album.mkdir()
        self.image("album/photo.png")
        absolute = str(album / "photo.png")
        for root, path in [(album, "photo.png"), (self.inputs, "album/photo.png")]:
            args = {"input_root": str(root)}
            for value in (absolute, path, path.replace("photo", "*")):
                result = await mcp.call_tool("get_info", {**args, "input_path": value})
                data = result.structured_content
                item = data["results"][0] if "*" in value else data
                self.assertEqual((item["input_root"], item["input_path"]), (str(root), path))
        request = {"input_paths": [absolute, "photo.png"], "input_root": str(album),
                   "output_directory": ".", "dry_run": False}
        (self.outputs / "review-0001.png").write_bytes(b"keep")
        with patch("mcp_tools.boundary.invoke_worker") as worker:
            small = await mcp.call_tool("review_images", {**request, "max_input_bytes": 1})
            self.assertEqual([r["code"] for r in small.structured_content["results"]], ["invalid_input"] * 2)
            worker.assert_not_called()
        reply = (await mcp.call_tool("review_images", request)).structured_content
        first, second = reply["results"]
        self.assertEqual(first["code"], "conflict")
        self.assertEqual(second["status"], "ok")
        self.assertEqual(second["input_root"], str(album))
        self.assertEqual((self.outputs / "review-0001.png").read_bytes(), b"keep")
        self.assertEqual(reply["published_bytes"], (self.outputs / "review-0002.png").stat().st_size)

    async def test_mcp_29_publish_preflight(self):
        args = {"operation": "crop_image", "output_file": "crop.png"}
        with patch("mcp_tools.boundary.invoke_worker") as worker:
            result = await mcp.call_tool("preflight_publish", args)
            self.assertTrue(result.structured_content["publishable"], result)
            self.assertEqual(list(self.outputs.iterdir()), [])
            with patch("mcp_tools.boundary.os.link", side_effect=PermissionError(13, "locked")):
                locked = await mcp.call_tool("preflight_publish", args)
            self.assertEqual(locked.structured_content["code"], "permission_denied")
            self.assertEqual(list(self.outputs.iterdir()), [])
            (self.outputs / "crop.png").write_bytes(b"keep")
            conflict = await mcp.call_tool("preflight_publish", args)
            self.assertEqual(conflict.structured_content["code"], "conflict")
            self.assertEqual((self.outputs / "crop.png").read_bytes(), b"keep")
            for tool, values in [
                ("preflight_publish", {"operation": "create_contact_sheet"}),
                ("create_contact_sheet", {"input_paths": ["a.png"]}),
                ("crop_image", {"input_path": "a.png", "width": 1, "height": 1, "left": 0, "top": 0}),
            ]:
                rejected = await mcp.call_tool(tool, {**values, "output_file": "out.jpg"})
                self.assertEqual(rejected.structured_content["code"], "invalid_input")
                self.assertIn(".png", rejected.structured_content["message"])
            (self.inputs / "raw.heic").write_bytes(b"\0\0\0\x20ftypheic")
            heic = await mcp.call_tool("create_contact_sheet", {
                "input_paths": ["raw.heic"], "output_file": "sheet.png"})
            self.assertEqual(heic.structured_content["code"], "unsupported_capability")
            worker.assert_not_called()

    async def test_batch_orders_one_directory_and_keeps_per_file_errors(self):
        self.image("z.png")
        self.image("a.png")
        (self.inputs / "b.png").write_bytes(b"<svg/>")
        result = await mcp.call_tool(
            "resize_image", {"input_path": "*.png", "output_file": "resized", "scale_percent": 75}
        )
        data = result.structured_content
        self.assertEqual(data["status"], "partial")
        self.assertEqual([item["input_path"] for item in data["results"]], ["a.png", "b.png", "z.png"])
        self.assertEqual(data["results"][1]["code"], "unsupported_capability")
        self.assertEqual(sorted(p.name for p in (self.outputs / "resized").iterdir()), ["a.png", "z.png"])
        for item in (data["results"][0], data["results"][2]):
            self.assertEqual((item["width"], item["height"]), (30, 23))

    async def test_mcp_22_windows_glob(self):
        (self.inputs / "inbox/0").mkdir(parents=True)
        self.image("inbox/0/has spaces.png")
        for out in ("new", "another/"):
            result = await mcp.call_tool("thumbnail", {
                "input_path": "inbox/0/*", "width": 10, "output_file": out,
            })
            self.assertEqual(result.structured_content["status"], "ok", result)
            self.assertTrue((self.outputs / out / "has spaces.png").is_file())
        for name in ("CON.txt", "com1.png", "folder/*/foo", "x/../y", "NUL", "x.png[page=2]"):
            result = await mcp.call_tool("get_info", {"input_path": name})
            self.assertTrue(result.is_error, name)
        with patch("mcp_tools.boundary.os.link", side_effect=PermissionError(13, "denied")):
            result = await mcp.call_tool("thumbnail", {
                "input_path": "inbox/0/has spaces.png", "width": 9, "output_file": "denied.png",
            })
        self.assertIn("permissions", result.structured_content["message"])
        self.assertFalse((self.outputs / "denied.png").exists())

    async def test_batch_count_and_collision_preflight(self):
        (self.inputs / "same.jpg").touch()
        (self.inputs / "same.png").touch()
        with patch("mcp_tools.boundary.invoke_worker") as worker:
            args = {"input_path": "*", "output_file": "converted", "output_format": "png"}
            collision = await mcp.call_tool("convert_image", args)
            self.assertEqual(collision.structured_content["code"], "conflict")
            for index in range(31):
                (self.inputs / f"{index}.png").touch()
            count = await mcp.call_tool("convert_image", args)
            self.assertEqual(count.structured_content["code"], "invalid_input")
            worker.assert_not_called()

    async def test_recipe_directory_paths_and_file_limit_before_native_dispatch(self):
        (self.outputs / "escape").symlink_to(self.inputs, target_is_directory=True)
        request = {
            "input_directory": ".", "output_directory": "escape", "dry_run": True,
            "recipe": {"output_format": "png"},
        }
        with patch("mcp_tools.boundary.invoke_worker") as worker:
            escape = await mcp.call_tool("prepare_image_batch", request)
            self.assertEqual(escape.structured_content["code"], "invalid_input")
            request["output_directory"] = "preview"
            for index in range(33):
                (self.inputs / f"{index}.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            count = await mcp.call_tool("prepare_image_batch", request)
            self.assertEqual(count.structured_content["code"], "invalid_input")
            worker.assert_not_called()
        self.assertFalse((self.outputs / "preview").exists())

    async def test_worker_limits_timeout_and_output_cleanup(self):
        self.image("source.png")
        args = {**INPUT, "scale_percent": 50}
        with patch("mcp_tools.boundary.MAX_SOURCE_BYTES", 30):
            with patch("mcp_tools.boundary.invoke_worker") as worker:
                result = await mcp.call_tool("resize_image", args)
                self.assertEqual(result.structured_content["code"], "invalid_input")
                worker.assert_not_called()
        with patch("mcp_tools.boundary.MAX_BATCH_PIXELS", 1000):
            result = await mcp.call_tool("resize_image", args)
            self.assertEqual(result.structured_content["code"], "invalid_input")
        with patch("mcp_tools.boundary.MAX_OUTPUT_BYTES", 32):
            result = await mcp.call_tool("resize_image", args)
            self.assertEqual(result.structured_content["code"], "invalid_input")
        timeout = subprocess.TimeoutExpired("worker", 30)
        with patch("mcp_tools.boundary.subprocess.run", side_effect=timeout):
            result = await mcp.call_tool("resize_image", args)
            self.assertEqual(result.structured_content["code"], "native_failure")
        self.assertEqual(list(self.outputs.iterdir()), [])

    async def test_existing_output_created_after_preflight_is_preserved(self):
        from mcp_tools.boundary import invoke_worker

        self.image("source.png")

        def race(*args):
            result = invoke_worker(*args)
            (self.outputs / "out.png").write_bytes(b"Keep this file.")
            return result

        with patch("mcp_tools.boundary.invoke_worker", side_effect=race):
            response = await mcp.call_tool("resize_image", {**INPUT, "scale_percent": 75})
        self.assertEqual(response.structured_content["code"], "conflict")
        self.assertEqual((self.outputs / "out.png").read_bytes(), b"Keep this file.")
        self.assertEqual(sorted(p.name for p in self.outputs.iterdir()), ["out.png"])
