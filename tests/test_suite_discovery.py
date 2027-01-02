"""Check v1 discovery over stdio and the synthetic WebP handoff."""

import asyncio
import hashlib
import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from jsonschema import Draft202012Validator
from PIL import Image

import mcp_fs_policy as fs
from mcp_tools import boundary, suite_advertise
from server import mcp
from test_stdio import with_server


def fixture(name):
    return json.loads((Path(__file__).resolve().parent / "fixtures" / name).read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


EXAMPLE = fixture("discovery.json")
V1 = {"contract_version": 1}


class Discovery(unittest.IsolatedAsyncioTestCase):
    async def query(self, client, arguments, error=None):
        reply = await client.call_tool("capabilities", arguments)
        data = reply.structured_content
        self.assertEqual(reply.is_error, error is not None, data)
        self.assertEqual(len(reply.content), 1)
        self.assertEqual(json.loads(reply.content[0].text), data)
        if error:
            self.assertEqual(data, dict(EXAMPLE["stale_response"], warnings=[error]))
        return data

    async def test_stdio_catalog(self):
        async def check(client):
            tools = (await client.list_tools()).tools
            catalog = {tool.name: tool for tool in tools}
            self.assertEqual(len(tools), len(catalog))
            self.assertEqual(catalog["capabilities"].input_schema, EXAMPLE["input_schema"])
            self.assertEqual(catalog["capabilities"].output_schema, EXAMPLE["output_schema"])
            self.assertEqual(client.protocol_version, EXAMPLE["protocol"])
            self.assertEqual(await self.query(client, EXAMPLE["request"]), EXAMPLE["response"])
            self.assertEqual(await self.query(client, EXAMPLE["stale_request"], "stale_cursor"),
                             EXAMPLE["stale_response"])

            # Pin the complete reviewed roster independently of the server's copy.
            path = Path(__file__).resolve().parents[1] / "mcp_tools" / "descriptors.json"
            reviewed = json.loads(path.read_text(encoding="utf-8"))
            pixels = reviewed.pop("verify_webp_pixels")
            self.assertEqual(digest(reviewed), "4c3741931a8b4d7fb9d3c127e95a6321316b3e827c044a815bfb1699ac8b07d8")
            self.assertEqual(digest(pixels), "2711a6909a94cd03e7f06355a45df00287856a4b669e19e3896fb028d471f808")
            self.assertEqual(pixels["schema_digest"], "f272200f880ed83546379b898bd8a44a2abfeca2f6dc6fc0cc28318526dbc610")
            reviewed["verify_webp_pixels"] = pixels
            self.assertEqual(await self.query(client, dict(V1, tool="verify_webp_pixels")),
                             dict(EXAMPLE["response"], operations=[pixels]))
            self.assertEqual(set(catalog), set(reviewed))
            names = sorted(reviewed)
            for name, tool in catalog.items():
                self.assertEqual(reviewed[name]["tool"], name)
                self.assertEqual(reviewed[name]["schema_digest"],
                                 digest([tool.input_schema, tool.output_schema, client.protocol_version]), name)
                self.assertEqual(reviewed[name]["availability"], "unknown")
                self.assertEqual(reviewed[name]["reason"], "not_probed")

            query = dict(V1, limit=7)
            for start in range(0, len(names), 7):
                page = await self.query(client, query)
                cursor = page["next_cursor"]
                self.assertEqual(page, dict(EXAMPLE["response"], next_cursor=cursor,
                                            operations=[reviewed[n] for n in names[start:start + 7]]))
                if start + 7 >= len(names):
                    self.assertIsNone(cursor)
                else:
                    self.assertIsInstance(cursor, str)
                    self.assertRegex(cursor, r"^[A-Za-z0-9_-]+={0,2}$")
                    self.assertLessEqual(len(cursor), 4096)
                    query["cursor"] = cursor
                    if start == 0:
                        await self.query(client, dict(query, limit=8), "stale_cursor")
                        await self.query(client, dict(query, tool="get_info"), "stale_cursor")
            unknown = await self.query(client, dict(V1, tool="private_alias"))
            self.assertEqual(unknown, dict(EXAMPLE["response"], operations=[]))

        with tempfile.TemporaryDirectory() as work:
            await asyncio.wait_for(with_server(work, check), timeout=30)

    async def test_stdio_invalid_queries_are_private(self):
        async def check(client):
            for args in (
                {"limit": 20}, {"tool": "get_info"}, {"cursor": "private"},
                {**V1, "private_alias": "private_value"}, {**V1, "input_root": work},
                {**V1, "tool": "private/path"}, {**V1, "tool": "a" * 65},
                {**V1, "cursor": ""}, {**V1, "cursor": "x" * 4097},
                *({**V1, field: None} for field in EXAMPLE["input_schema"]["properties"]),
                *({"contract_version": value} for value in (True, 1.0, "1", 0, 2)),
                *({**V1, "limit": value} for value in (True, 1.0, "1", 0, 101)),
            ):
                await self.query(client, args, "invalid_request")
            await self.query(client, dict(V1, cursor="private/credential"), "stale_cursor")

        with tempfile.TemporaryDirectory() as work:
            await asyncio.wait_for(with_server(work, check), timeout=30)

    async def test_protocol_and_contract_changes(self):
        context = SimpleNamespace(protocol_version="2025-06-18")
        query = EXAMPLE["request"]
        with patch("server.run_job") as native:
            data = await self.query(mcp, dict(V1, tool="convert_image"))
            self.assertEqual(data["operations"][0]["availability"], "unknown")
            self.assertEqual(data["operations"][0]["probe"], "list_image_formats")
            reply = await mcp.call_tool("capabilities", query, context)
            expected = deepcopy(EXAMPLE["response"])
            expected["operations"][0]["schema_digest"] = digest(
                [EXAMPLE["input_schema"], EXAMPLE["output_schema"], context.protocol_version])
            self.assertEqual(reply.structured_content, expected)
            native.assert_not_called()

        tools = await mcp.list_tools()
        for change in ("input", "output", "swap", "duplicate", "missing"):
            changed = deepcopy(tools)
            if change == "input":
                changed[0].input_schema["additionalProperties"] = True
            elif change == "output":
                changed[0].output_schema = {"type": "object"}
            elif change == "swap":
                changed[0].name, changed[1].name = changed[1].name, changed[0].name
            elif change == "duplicate":
                changed.append(changed[0])
            else:
                changed.pop()
            with patch.object(mcp, "list_tools", return_value=changed):
                error = "listing_changed" if change in {"missing", "duplicate"} else "contract_changed"
                await self.query(mcp, V1, error)

    async def test_cursor_expiry_and_protocol_binding(self):
        with patch.object(suite_advertise, "time") as clock:
            clock.monotonic.return_value = 100
            cursor = (await self.query(mcp, V1))["next_cursor"]
            query = dict(V1, cursor=cursor)
            unnegotiated = await mcp.call_tool("capabilities", query, SimpleNamespace(protocol_version=None))
            self.assertEqual(unnegotiated.structured_content, dict(EXAMPLE["stale_response"], warnings=["invalid_request"]))
            reply = await mcp.call_tool("capabilities", query, SimpleNamespace(protocol_version="2025-06-18"))
            self.assertEqual(reply.structured_content, EXAMPLE["stale_response"])
            clock.monotonic.return_value = 399
            self.assertEqual((await self.query(mcp, query))["status"], "ok")
            clock.monotonic.return_value = 400
            await self.query(mcp, query, "stale_cursor")

    async def test_stdio_native_calls(self):
        async def check(client):
            caps = await self.query(client, {})
            self.assertEqual(caps["backend"], "libvips")
            self.assertIn(work, caps["input_roots"])
            formats = (await client.call_tool("list_image_formats", {})).structured_content
            self.assertEqual(formats, dict(caps["conversions"], limits=formats["limits"]))
            self.assertIn("lossless_checked", formats["profiles"]["preserve"]["webp_modes"])
            args = dict(input_path="a.png", output_file="staged.webp", output_format="webp",
                        profile="preserve", webp_mode="lossless_checked")
            result = (await client.call_tool("convert_image", args)).structured_content
            self.assertEqual(result["status"], "ok")
            self.assertTrue(result["pixels_verified"] and result["full_decode"])
            self.assertEqual(result["metadata_policy"], "sidecar_required")
            batch = await client.call_tool("verify_decode", {"input_path": "*.png"})
            self.assertEqual(batch.structured_content["status"], "partial")
            rows = batch.structured_content["results"]
            self.assertEqual([(row["input_path"], row["status"]) for row in rows],
                             [("a.png", "ok"), ("b.png", "error"), ("c.png", "ok")])
            self.assertEqual(rows[1]["code"], "native_failure")
            self.assertEqual(rows[1]["warnings"], ["unreadable_header"])
            failed = await client.call_tool("convert_image", dict(args, input_path=rows[1]))
            self.assertTrue(failed.is_error)
            self.assertEqual(failed.structured_content["code"], "invalid_input")

        with tempfile.TemporaryDirectory() as work:
            for name in ("a.png", "c.png"):
                Image.new("RGB", (3, 2), "red").save(Path(work) / name)
            (Path(work) / "b.png").write_bytes(b"\x89PNG\r\n\x1a\nbroken")
            await asyncio.wait_for(with_server(work, check), timeout=60)


class WebPHandoff(unittest.TestCase):
    """Use synthetic receipts only. The parent owns approval and the decision."""

    examples = fixture("webp.json")
    validator = Draft202012Validator(fixture("webp-proof.schema.json"))

    def test_private_readbacks(self):
        evidence = self.examples["tagged_still"]
        self.validator.validate(evidence)
        host = self.examples["host"]
        preview = evidence["preview"]
        approved = host["approved_preview_sha256"]
        self.assertEqual(digest(preview), approved)
        self.assertEqual(preview["policy"], "webp-preserve-v1")
        self.assertIs(preview["private"], True)
        self.assertEqual(preview["source"], host["current_source"])
        self.assertEqual(evidence["source_record"], {
            "status": "verified", "source_sha256": host["current_source"]["sha256"],
            "record_sha256": preview["record_sha256"],
        })
        tools = preview["tools"]
        self.assertEqual(evidence["transfer"], {
            "status": "verified", "preview_sha256": approved, "redacted": False,
            "encoder": tools["encoder"], "writer": tools["writer"], "final": host["published"],
        })
        self.assertNotEqual(preview["staged"], host["published"])
        for key, reader in (("pixels", "pixel_reader"), ("embedded", "metadata_reader")):
            receipt = evidence[key]
            self.assertEqual(receipt["reader"], tools[reader])
            self.assertNotIn(receipt["reader"]["id"], (tools["writer"]["id"], tools["encoder"]["id"]))
            self.assertEqual(receipt["status"], "verified")
            self.assertEqual(receipt["preview_sha256"], approved)
            self.assertEqual(receipt["source_sha256"], host["current_source"]["sha256"])
            self.assertEqual(receipt["final_sha256"], host["published"]["sha256"])
            missing = deepcopy(evidence)
            del missing[key]["reader"]
            self.assertFalse(self.validator.is_valid(missing))
            del missing[key]
            self.assertFalse(self.validator.is_valid(missing))

        pixels = evidence["pixels"]
        self.assertIs(pixels["lossless"], True)
        self.assertEqual(pixels["coverage"], "full_rgba8_including_transparent_rgb")
        source = pixels["source"]
        self.assertEqual(source["samples"], source["width"] * source["height"] * 4)
        self.assertEqual(pixels["final"], dict(source, layout="webp"))

    def test_embedded_evidence_requires_final_inventory(self):
        evidence = self.examples["tagged_still"]
        expected = evidence["preview"]["inventory"]

        def matches(receipt):
            return (receipt["status"] == "verified" and receipt["origin"] == "final_webp"
                    and receipt["inventory"] == expected)

        self.assertTrue(matches(evidence["embedded"]))
        for origin in ("sidecar", "staged"):
            self.assertFalse(matches(dict(evidence["embedded"], origin=origin)))
        title_only = deepcopy(evidence["embedded"])
        fields = title_only["inventory"]["fields"]
        for name in fields.keys() - {"title"}:
            fields[name] = "absent"
        self.assertFalse(matches(title_only))

    def test_public_proofs(self):
        scopes = ("source_record", "embedded", "pixels", "color", "privacy", "provenance", "policy")
        problems = {
            "tagged_still": {},
            "missing_readback": dict.fromkeys(scopes, ("unknown", "invalid_evidence")),
            "pixel_only": dict.fromkeys(("source_record", "embedded", "color"), ("unavailable", "unavailable")),
            "sidecar_only": dict.fromkeys(("embedded", "color"), ("failed", "final_embedded_required")),
            "title_only": {"embedded": ("failed", "changed")},
        }
        public = self.examples["public"]
        self.assertEqual(set(public), set(problems))
        for case, issues in problems.items():
            proofs = []
            for scope in scopes:
                if scope in issues:
                    status, reason = issues[scope]
                    proofs.append(dict(scope=scope, status=status, evidence=[], limits=[reason]))
                else:
                    proofs.append(dict(scope=scope, status="verified", evidence=[scope], limits=[]))
            decision = "eligible_for_review" if case == "tagged_still" else "hold"
            self.assertEqual(public[case], {"decision": decision, "proofs": proofs}, case)

    def test_pair_requires_one_input_root(self):
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, VIPS_MCP_INPUT_ROOT=work):
            source_root, other_root = Path(work) / "source", Path(work) / "other"
            for directory in (source_root, other_root):
                directory.mkdir()
            (source_root / "original.png").touch()
            (other_root / "final.webp").touch()
            with fs.scope(input_root=str(source_root)):
                self.assertEqual(boundary.locate("original.png"), (source_root, Path("original.png")))
                with self.assertRaises(fs.Denied):
                    boundary.locate(str(other_root / "final.webp"))
