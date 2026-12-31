"""Run decoder probes and strict verification only inside the isolated worker."""
import base64
from importlib.metadata import version

# Load the wheel before libvips. Otherwise its bundled HEVC encoder can
# resolve to a system libheif that only has AV1 support.
try:
    import pillow_heif
except (ImportError, OSError):
    pillow_heif = None

import pyvips

from .contracts import MAX_PIXELS, ToolError

# Synthetic uniform 24 x 16 RGB HEVC primary generated with pillow-heif.
HEIC = base64.b64decode(
    "AAAAHGZ0eXBoZWljAAAAAG1pZjFoZWljbWlhZgAAAXxtZXRhAAAAAAAAACFoZGxyAAAAAAAAAABw"
    "aWN0AAAAAAAAAAAAAAAAAAAAACJpbG9jAAAAAERAAAEAAQAAAAABoAABAAAAAAAAADUAAAAjaWlu"
    "ZgAAAAAAAQAAABVpbmZlAgAAAAABAABodmMxAAAAAA5waXRtAAAAAAABAAAA/GlwcnAAAADcaXBj"
    "bwAAAHVodmNDAQNwAAAAkAAAAAAAHvAA/P34+AAADwNgAAEAGEABDAH//wNwAAADAJAAAAMAAAMA"
    "HroCQGEAAQApQgEBA3AAAAMAkAAAAwAAAwAeoCCBBZbqrprm4CGgwIAAAAyAAAADAIRiAAEABkQB"
    "wXPBiQAAABNjb2xybmNseAABAA0ABoAAAAAUaXNwZQAAAAAAAABAAAAAQAAAAChjbGFwAAAAGAAA"
    "AAEAAAAQAAAAAf///9gAAAAC////0AAAAAIAAAAQcGl4aQAAAAADCAgIAAAAGGlwbWEAAAAAAAAA"
    "AQABBYECAwWEAAAAPW1kYXQAAAAxKAGvBbIWZzSFbTnP88Dt9B4q7//U61Xvbl2qfV+hZPUDoF3o"
    "aqb9hgnHEDG5Ha7exg=="
)


def probe(scratch, configured):
    formats = {}
    for codec in ("png", "jpeg", "webp", "tiff", "gif", "heic"):
        path = scratch / ("probe." + codec)
        try:
            if codec == "heic":
                path.write_bytes(HEIC)
            else:
                pyvips.Image.black(24, 16, bands=3).write_to_file(str(path))
            image = pyvips.Image.new_from_file(str(path), fail_on="warning")
            image.avg()
            formats[codec] = "decoded" if (image.width, image.height) == (24, 16) else "wrong_dimensions"
        except pyvips.Error:
            formats[codec] = "decode_unavailable" if path.exists() else "fixture_encoder_unavailable"
    from PIL import Image
    from .worker import load
    for codec in ("bmp", "ppm", "pgm"):
        path = scratch / ("probe." + codec)
        try:
            mode = "L" if codec == "pgm" else "RGB"
            Image.new(mode, (24, 16), "white").save(path)
            loader = "ppm" if codec == "pgm" else codec
            formats[codec] = "decoded" if load(path, loader).avg() == 255 else "wrong_pixels"
        except (OSError, ValueError, ToolError, pyvips.Error):
            formats[codec] = "decode_unavailable"
    fallback = {"configured": configured, "decoded": False}
    if configured:
        try:
            image, _ = heif_primary(scratch / "probe.heic")
            fallback.update(decoded=(image.width, image.height) == (24, 16) and image.avg() > 0,
                            plugins=pillow_heif.libheif_info()["decoders"], version=version("pillow-heif"))
        except (ImportError, OSError, ValueError, RuntimeError, ToolError, pyvips.Error):
            fallback["error"] = "decoder_unavailable"
    return {"status": "ok", "backend": "libvips", "pyvips": version("pyvips"),
            "version": ".".join(str(pyvips.version(i)) for i in range(3)),
            "formats": formats, "heic_fallback": fallback, "heic": "primary only",
            "auxiliary": False, "orientation": "autorotate", "transform_depth": 8,
            "color": "inspect ICC before conversion", "max_pixels": MAX_PIXELS}


def check_pixel_budget(pixels, remaining, maximum):
    if pixels > maximum:
        raise ToolError("invalid_input", "The batch exceeds its decoded pixel limit.")
    if pixels > remaining:
        raise ToolError("chunk_full", "Continue in a new chunk.")


def heif_primary(source, remaining=MAX_PIXELS, maximum=MAX_PIXELS):
    if pillow_heif is None:
        raise ToolError("unsupported_capability", "Configured HEVC decoder unavailable.")
    try:
        container = pillow_heif.open_heif(source, convert_hdr_to_8bit=True)
        w, h = container.size
        if not 1 <= len(container) <= 32 or min(w, h) < 1 or max(w, h) > 16384 or w*h > MAX_PIXELS:
            raise ToolError("invalid_input", "HEIC exceeds layout limits.")
        check_pixel_budget(w * h, remaining, maximum)
        if container.mode not in ("RGB", "RGBA"):
            raise ToolError("unsupported_capability", "Unsupported HEIC layout.")
        pil = container.to_pillow()
        if pil.size != (w, h):
            raise ToolError("native_failure", "Unexpected decoded dimensions.")
        image = pyvips.Image.new_from_memory(pil.tobytes(), w, h, len(pil.mode), "uchar").copy(interpretation="srgb")
        if pil.info.get("icc_profile"):
            image.set_type(pyvips.GValue.blob_type, "icc-profile-data", pil.info["icc_profile"])
        return image, {"decoder": "pillow-heif", "source_depth": container.info["bit_depth"],
                       "lossy_intermediate": container.info["bit_depth"] > 8,
                       "primary_index": container.primary_index, "images": len(container)}
    except (OSError, EOFError, RuntimeError, ValueError, SyntaxError) as exc:
        raise ToolError("native_failure", "HEIC decode failed.") from exc


def verify(image, codec, path, fields, check_profile, layout_supported):
    facts = {**fields, "header": "ok", "full_decode": False, "truncated": None,
             "profile": "present" if fields["icc_present"] else "absent",
             "recovery": "none", "warnings": [], "preservation_ok": False}
    try:
        check_profile(image)
        if fields["icc_present"]:
            facts["profile"] = "gray_unverified" if image.interpretation == "b-w" else "header_checked"
    except ToolError:
        facts["profile"] = "incompatible"
    if facts["profile"] in ("gray_unverified", "incompatible"):
        facts["warnings"].append("icc_review")
    if not layout_supported(image):
        facts["warnings"].append("unsupported_layout")
    if codec == "jpeg":
        with path.open("rb") as stream:
            stream.seek(-2, 2)
            if stream.read() != b"\xff\xd9":
                facts["warnings"].append("missing_terminal_eoi")
                facts["truncated"] = True
    try:
        image.avg()  # Force evaluation of the full selected page.
        facts["full_decode"] = True
        if facts["truncated"] is None:
            facts["truncated"] = False
    except pyvips.Error as exc:
        text = str(exc).lower()
        if "plugin" in text or "codec" in text:
            facts["warnings"].append("absent_codec")
        elif "truncat" in text or "premature" in text:
            facts["warnings"].append("truncated")
            facts["truncated"] = True
        else:
            facts["warnings"].append("decode_failed")
    if fields.get("lossy_intermediate"):
        facts["warnings"].append("depth_reduced")
    if fields["page_count"] > 1 or fields.get("images", 1) > 1:
        facts["warnings"].append("selected_frame_only")
    facts["preservation_ok"] = facts["full_decode"] and not facts["warnings"]
    return facts
