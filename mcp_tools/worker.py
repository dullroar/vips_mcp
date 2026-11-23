"""Execute one fixed libvips operation on a private input snapshot."""

import json
import sys
from fractions import Fraction
from pathlib import Path

import pyvips

from .contracts import MIME_TYPES, ToolError

MAX_AXIS = 16_384
MAX_OUTPUT_AXIS = 8192
MAX_PIXELS = 40_000_000
LOADERS = {
    "jpeg": "jpegload",
    "png": "pngload",
    "webp": "webpload",
    "tiff": "tiffload",
    "gif": "gifload",
}
PAGE_CODECS = {"webp", "tiff", "gif"}


def metadata(image, field, default):
    return image.get(field) if image.get_typeof(field) else default


def layout_supported(image):
    return image.format == "uchar" and (
        (image.interpretation == "b-w" and image.bands in {1, 2})
        or (image.interpretation == "srgb" and image.bands in {3, 4})
    )


def load(source, codec, page=0):
    options = {"fail_on": "truncated"}
    if codec in PAGE_CODECS:
        options.update(page=page, n=1)
    return pyvips.Operation.call(LOADERS[codec], str(source), **options)


def check_dimensions(width, height, max_axis):
    if max(width, height) > max_axis or width * height > MAX_PIXELS:
        raise ToolError("invalid_input", "The image dimensions exceed the pixel limits.")


def image_info(image, codec):
    return {
        "mime_type": MIME_TYPES[codec],
        "width": image.width,
        "height": image.height,
        "bands": image.bands,
        "has_alpha": bool(image.hasalpha()),
        "icc_present": bool(image.get_typeof("icc-profile-data")),
    }


def source_info(image, codec, orientation, page, pages):
    info = image_info(image, codec)
    width, height = info["width"], info["height"]
    if orientation in {5, 6, 7, 8}:
        info.update(width=height, height=width)
    return {
        **info,
        "stored_width": width,
        "stored_height": height,
        "orientation": orientation,
        "page_index": page,
        "page_count": pages,
        "pixel_format": image.format,
        "interpretation": image.interpretation,
        "capability_notices": [] if layout_supported(image) else ["unsupported_pixel_layout"],
    }


def rounded(value):
    return max(1, int(value + Fraction(1, 2)))


def resample(image, scale):
    width, height = rounded(image.width * scale), rounded(image.height * scale)
    check_dimensions(width, height, MAX_OUTPUT_AXIS)
    if (width, height) == (image.width, image.height):
        return image
    alpha = image.hasalpha()
    samples = image.premultiply() if alpha else image
    result = samples.resize(width / image.width, vscale=height / image.height, kernel="lanczos3")
    return result.unpremultiply().cast("uchar") if alpha else result


def resize(image, request):
    if request["scale_percent"] is not None:
        return resample(image, Fraction(request["scale_percent"], 100))
    fit = request["fit"]
    scale = min(Fraction(fit["width"], image.width), Fraction(fit["height"], image.height))
    if not fit["allow_upscale"]:
        scale = min(scale, 1)
    return resample(image, scale)


def thumbnail(image, source, codec, request):
    width = request["width"]
    height = request["height"] or width
    fill = request["mode"] == "fill"
    scale = max(Fraction(width, image.width), Fraction(height, image.height))
    crop = "none"
    if fill:
        if scale > 1 and not request["allow_upscale"]:
            raise ToolError("invalid_input", "Filling this box requires enlargement.")
        check_dimensions(rounded(image.width * scale), rounded(image.height * scale), MAX_AXIS)
        crop = request["crop"] or "centre"
    options = {
        "height": height,
        "size": "both" if request["allow_upscale"] else "down",
        "crop": crop,
        "fail_on": "truncated",
    }
    if codec in {"jpeg", "png"}:
        # The operation chooses a loader. Confirm it is the same named loader
        # used above before allowing thumbnail to use shrink-on-load.
        detected = pyvips.vips_lib.vips_foreign_find_load(str(source).encode("utf-8"))
        expected = pyvips.type_name(pyvips.type_find("VipsOperation", LOADERS[codec]))
        if detected != pyvips.ffi.NULL and pyvips.ffi.string(detected).decode() == expected:
            return pyvips.Image.thumbnail(str(source), width, **options)
    return image.thumbnail_image(width, no_rotate=True, **options)


def color_profile(image, profile):
    if profile == "preserve":
        return image
    if image.interpretation == "b-w":
        if image.get_typeof("icc-profile-data"):
            raise ToolError("unsupported_capability", "Embedded grayscale profiles are not supported for conversion.")
        image = image.colourspace("srgb")
    return image.icc_transform("srgb", input_profile="srgb", embedded=True, intent="relative", depth=8)


def check_profile(image):
    profile = metadata(image, "icc-profile-data", None)
    expected = b"GRAY" if image.interpretation == "b-w" else b"RGB "
    if profile is not None and (
        len(profile) < 132
        or int.from_bytes(profile[:4], "big") != len(profile)
        or profile[16:20] != expected
        or profile[36:40] != b"acsp"
    ):
        raise ToolError("unsupported_capability", "The embedded profile is incompatible.")


def transform(operation, image, source, codec, request):
    image = image.autorot()
    if operation == "resize_image":
        return resize(image, request)
    if operation == "thumbnail":
        return thumbnail(image, source, codec, request)
    if operation == "rotate_image" and request["rotation"] != "auto":
        return image.rot(f"d{request['rotation']}")
    if operation == "flip_image":
        return image.flip(request["direction"])
    if operation == "strip_icc":
        image = image.copy()
        image.remove("icc-profile-data")
    if operation in {"convert_image", "convert_color_profile"}:
        image = color_profile(image, request["profile"])
    return image


def save(image, scratch, request, limit):
    codec = request.get("output_format", "png")
    if codec == "jpeg" and image.hasalpha():
        background = request["background"]
        if background is None:
            raise ToolError("invalid_input", "JPEG output with alpha requires a background.")
        if image.interpretation == "b-w" and isinstance(background, list):
            image = image.colourspace("srgb")
        colors = {"black": [0], "white": [255]}
        image = image.flatten(background=colors[background] if isinstance(background, str) else background)

    check_dimensions(image.width, image.height, MAX_OUTPUT_AXIS)
    output = scratch / "output"
    total = 0
    exceeded = False
    with output.open("xb") as stream:
        def write(chunk):
            nonlocal total, exceeded
            total += len(chunk)
            if total > limit:
                exceeded = True
                return -1
            return stream.write(chunk)

        target = pyvips.TargetCustom()
        target.on_write(write)
        try:
            if codec == "png":
                image.pngsave_target(target, compression=6, bitdepth=8)
            elif codec == "jpeg":
                image.jpegsave_target(target, Q=85, subsample_mode="on")
            else:
                image.webpsave_target(target, Q=82, lossless=request["webp_mode"] == "lossless")
        finally:
            if exceeded:
                raise ToolError("invalid_input", "The output exceeded its byte limit.")
    # Check the encoded header through the same fixed loader.
    return image_info(load(output, codec), codec)


def execute(scratch, payload):
    operation = payload["operation"]
    codec = payload["codec"]
    source = scratch / f"source.{codec}"
    request = payload["request"]
    pixels = 0
    try:
        first = load(source, codec)
        pages = metadata(first, "n-pages", 1)
        page = request["page_index"]
        if not 1 <= pages <= 32 or page >= pages:
            raise ToolError("invalid_input", "The source page count or selected page is out of range.")
        image = load(source, codec, page) if page else first
        check_dimensions(image.width, image.height, MAX_AXIS)
        selected_pixels = image.width * image.height
        if selected_pixels > payload["pixel_limit"]:
            raise ToolError("invalid_input", "The batch exceeds its decoded pixel limit.")
        pixels = selected_pixels
        orientation = metadata(image, "orientation", 1)
        if orientation not in range(1, 9):
            raise ToolError("invalid_input", "The stored orientation is invalid.")
        if operation == "get_info":
            info = source_info(image, codec, orientation, page, pages)
        else:
            if not layout_supported(image):
                raise ToolError("unsupported_capability", "This image layout is not supported for transforms.")
            if operation != "strip_icc":
                check_profile(image)
            result = transform(operation, image, source, codec, request)
            info = save(result, scratch, request, payload["byte_limit"])
        return {"status": "ok", **info, "input_pixels": pixels}
    except ToolError as exc:
        return {**exc.response(), "input_pixels": pixels}
    except (OSError, pyvips.Error):
        return {
            **ToolError("native_failure", "libvips could not process this image.").response(),
            "input_pixels": pixels,
        }


def main():
    pyvips.cache_set_max(0)
    scratch = Path(sys.argv[1])
    result = execute(scratch, json.load(sys.stdin))
    (scratch / "result.json").write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
