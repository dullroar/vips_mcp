"""Execute one fixed libvips operation on a private input snapshot."""

import hashlib
import json
import re
import sys
import zipfile
import zlib
from fractions import Fraction
from pathlib import Path

from . import decode  # Load the HEVC codec before libvips.
import pyvips

from .contracts import EXTENSIONS, MAX_PIXELS, MIME_TYPES, ToolError

MAX_AXIS = 16_384
MAX_OUTPUT_AXIS = 8192
MAX_SOURCE_PAGES = 32
LOADERS = {
    "heic": "heifload",
    "jpeg": "jpegload",
    "png": "pngload",
    "webp": "webpload",
    "tiff": "tiffload",
    "gif": "gifload", "ppm": "ppmload",
}
PAGE_CODECS = {"webp", "tiff", "gif"}
PYRAMID_TILE = 256
PYRAMID_OVERLAP = 1
MAX_PYRAMID_TILES = 1024


def metadata(image, field, default):
    return image.get(field) if image.get_typeof(field) else default


def layout_supported(image):
    return image.format == "uchar" and (
        (image.interpretation == "b-w" and image.bands in {1, 2})
        or (image.interpretation == "srgb" and image.bands in {3, 4})
    )


def load(source, codec, page=0, *, fail_on="truncated"):
    if codec == "bmp":
        # Some libvips builds route BMP to a general-purpose delegate.
        # Restrict Pillow to BMP and hand only bounded RGB pixels to libvips.
        from PIL import Image
        try:
            with Image.open(source, formats=("BMP",)) as bitmap:
                check_dimensions(bitmap.width, bitmap.height, MAX_AXIS)
                if bitmap.info.get("icc_profile"):
                    raise ToolError("unsupported_capability", "Profiled BMP requires a color-managed reader.")
                mode = "RGBA" if "A" in bitmap.mode else "RGB"
                pixels = bitmap.convert(mode).tobytes()
                return pyvips.Image.new_from_memory(pixels, *bitmap.size, len(mode), "uchar").copy(
                    interpretation="srgb")
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ToolError("native_failure", "Cannot decode this BMP.") from exc
    options = {"fail_on": fail_on}
    if codec in PAGE_CODECS:
        options.update(page=page, n=1)
    return pyvips.Operation.call(LOADERS[codec], str(source), **options)


def check_dimensions(width, height, max_axis):
    if min(width, height) < 1 or max(width, height) > max_axis or width * height > MAX_PIXELS:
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
    notices = [] if layout_supported(image) else ["unsupported_pixel_layout"]
    if codec == "gif" and pages > MAX_SOURCE_PAGES:
        notices.append("gif_inspection_only")
    return {
        **info,
        "stored_width": width,
        "stored_height": height,
        "orientation": orientation,
        "page_index": page,
        "page_count": pages,
        "pixel_format": image.format,
        "interpretation": image.interpretation,
        "capability_notices": notices,
    }


def rounded(value):
    return max(1, int(value + Fraction(1, 2)))


def scaled_dimensions(image, scale):
    return rounded(image.width * scale), rounded(image.height * scale)


def resample(image, scale):
    width, height = scaled_dimensions(image, scale)
    check_dimensions(width, height, MAX_OUTPUT_AXIS)
    if (width, height) == (image.width, image.height):
        return image
    alpha = image.hasalpha()
    samples = image.premultiply() if alpha else image
    result = samples.resize(width / image.width, vscale=height / image.height, kernel="lanczos3")
    return result.unpremultiply().cast("uchar") if alpha else result


def fit_scale(image, width, height, allow_upscale):
    scale = min(Fraction(width, image.width), Fraction(height, image.height))
    return scale if allow_upscale else min(scale, 1)


def resize(image, request):
    if request["scale_percent"] is not None:
        return resample(image, Fraction(request["scale_percent"], 100))
    return resample(image, fit_scale(image, **request["fit"]))


def thumbnail(image, source, codec, request):
    width = request["width"]
    height = request["height"] or width
    fill = request["mode"] == "fill"
    allow_upscale = request["allow_upscale"]
    crop = "none"
    if fill:
        scale = max(Fraction(width, image.width), Fraction(height, image.height))
        if scale > 1 and not allow_upscale:
            raise ToolError("invalid_input", "Filling this box requires enlargement.")
        check_dimensions(*scaled_dimensions(image, scale), MAX_AXIS)
        crop = request["crop"] or "centre"
        expected_size = width, height
    else:
        scale = fit_scale(image, width, height, allow_upscale)
        expected_size = scaled_dimensions(image, scale)
    check_dimensions(*expected_size, MAX_OUTPUT_AXIS)
    options = {
        "height": height,
        "size": "both" if allow_upscale else "down",
        "crop": crop,
        "fail_on": "truncated",
    }
    result = None
    if image.interpretation == "b-w" and image.get_typeof("icc-profile-data"):
        image = color_profile(image, "use_srgb")
    elif codec in {"jpeg", "png"} and scale < 1:
        # The operation chooses a loader. Confirm it is the same named loader
        # used above before allowing thumbnail to use shrink-on-load.
        detected = pyvips.vips_lib.vips_foreign_find_load(str(source).encode("utf-8"))
        expected = pyvips.type_name(pyvips.type_find("VipsOperation", LOADERS[codec]))
        if detected != pyvips.ffi.NULL and pyvips.ffi.string(detected).decode() == expected:
            result = pyvips.Image.thumbnail(str(source), width, **options)
    if result is None:
        result = image.thumbnail_image(width, no_rotate=True, **options)
    if (result.width, result.height) != expected_size:
        if fill:
            raise ToolError("native_failure", "libvips did not fill the requested thumbnail box.")
        return resample(image, scale)
    return result


def color_profile(image, profile):
    if profile == "preserve":
        return image
    if image.interpretation == "b-w":
        if image.get_typeof("icc-profile-data"):
            return image.icc_transform("srgb", embedded=True, intent="relative", depth=8)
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


def crop_image(image, request):
    left, top = request["left"], request["top"]
    width, height = request["width"], request["height"]
    if left + width > image.width or top + height > image.height:
        raise ToolError("invalid_input", "The crop is outside the oriented source.")
    return image.extract_area(left, top, width, height)


def opaque_background(image, background):
    if isinstance(background, str):
        value = 255 if background == "white" else 0
        channels = image.bands - int(image.hasalpha())
        return image, [value] * channels
    if image.interpretation == "b-w":
        if background[0] == background[1] == background[2]:
            return image, [background[0]]
        if image.get_typeof("icc-profile-data"):
            raise ToolError("unsupported_capability", "A colored background requires compatible RGB pixels.")
        image = image.colourspace("srgb")
    return image, background


def pad_image(image, request):
    width, height = request["width"], request["height"]
    image = resample(image, fit_scale(image, width, height, request["allow_upscale"]))
    background = request["background"]
    if background == "transparent":
        if not image.hasalpha():
            image = image.bandjoin(255)
        samples = [0] * image.bands
    else:
        image, samples = opaque_background(image, background)
        if image.hasalpha():
            samples = [*samples, 255]
    left, top = (width - image.width) // 2, (height - image.height) // 2
    return image.embed(left, top, width, height, extend="background", background=samples)


def flatten(image, background):
    if not image.hasalpha():
        return image
    image, samples = opaque_background(image, background)
    return image.flatten(background=samples)


def check_layout(image, *, preserve_invalid_profile=False):
    if not layout_supported(image):
        raise ToolError("unsupported_capability", "This image layout is not supported for transforms.")
    if not preserve_invalid_profile:
        check_profile(image)


def numbered(tile, number):
    """Draw bounded decimal IDs without loading fonts or accepting markup."""
    # Each digit has five rows of three bits, with a one-pixel gutter.
    digits = ("75557", "26227", "71747", "71717", "55711",
              "74717", "74757", "71111", "75757", "75717")
    glyphs = [digits[int(n)] for n in str(number)]
    width = len(glyphs) * 4 + 1
    pixels = bytearray(width * 7)
    for i, glyph in enumerate(glyphs):
        for row, bits in enumerate(glyph):
            for col in range(3):
                if int(bits) & (4 >> col):
                    pixels[(row + 1) * width + 1 + 4 * i + col] = 255
    mask = pyvips.Image.new_from_memory(bytes(pixels), width, 7, 1, "uchar").zoom(2, 2)
    return tile.insert(mask.bandjoin([mask, mask]), 0, 0)


def contact_sheet(scratch, assets, request):
    images = []
    pixels = 0
    for stem, codec in assets.items():
        if codec is None:
            images.append(None)
            continue
        image, _, _ = select_page(scratch / f"{stem}.{codec}", codec, 0)
        check_layout(image)
        pixels += image.width * image.height
        if pixels > MAX_PIXELS:
            error = ToolError("invalid_input", "Combined pixel limit exceeded. Split the sheet or use review_images thumbnails.")
            error.split_before = len(images)
            raise error
        images.append(image)
    width, height = request["tile_width"], request["tile_height"]
    background = request["background"]
    tiles = []
    for index, image in enumerate(images):
        if image is None:
            tiles.append(pyvips.Image.black(width, height, bands=3).copy(interpretation="srgb"))
            continue
        tile = color_profile(image.autorot(), "use_srgb")
        tile = pad_image(tile, {
            "width": width, "height": height, "background": background, "allow_upscale": False,
        })
        tile = flatten(tile, background)
        if request.get("tile_ids"):
            tile = numbered(tile, request["tile_ids"][index])
        tiles.append(tile)
    _, samples = opaque_background(tiles[0], background)
    return pyvips.Image.arrayjoin(
        tiles, across=request["columns"], shim=request["spacing"], background=samples,
    ), pixels


def check_overlay(base, overlay):
    check_layout(overlay)
    if not overlay.hasalpha():
        raise ToolError("invalid_input", "The overlay PNG must have an alpha channel.")
    check_dimensions(overlay.width, overlay.height, 2048)
    if base.width * base.height + overlay.width * overlay.height > MAX_PIXELS:
        raise ToolError("invalid_input", "The composition exceeds its combined decoded pixel limit.")


def compose_overlay(base, overlay, request):
    overlay = overlay.autorot()
    dx, dy = base.width - overlay.width, base.height - overlay.height
    inset = request["inset"]
    anchor = request["anchor"]
    if anchor == "centre":
        x, y = dx // 2, dy // 2
    else:
        x = inset if anchor.endswith("w") else dx - inset
        y = inset if anchor.startswith("n") else dy - inset
    if not (0 <= x <= dx and 0 <= y <= dy):
        raise ToolError("invalid_input", "The overlay does not fit at the requested anchor.")
    mark = color_profile(overlay, "use_srgb")
    alpha = mark[3].linear(request["opacity_percent"] / 100, 0, uchar=True)
    mark = mark.extract_band(0, n=3).bandjoin(alpha)
    return color_profile(base, "use_srgb").composite2(mark, "over", x=x, y=y, compositing_space="srgb")


def trim_border(image, request):
    if image.hasalpha():
        raise ToolError("invalid_input", "Border trimming requires an opaque input.")
    image, samples = opaque_background(image, request["background"])
    if min(image.width, image.height) < 3:
        # find_trim applies a 3-by-3 median. Extend thin images by copying
        # edge samples so native trim can still operate on the same pixels.
        padded = image.embed(0, 0, max(3, image.width), max(3, image.height), extend="copy")
    else:
        padded = image
    left, top, width, height = padded.find_trim(threshold=request["threshold"], background=samples)
    width, height = min(width, image.width - left), min(height, image.height - top)
    if width < request["min_width"] or height < request["min_height"]:
        raise ToolError("invalid_input", "The trimmed image is empty or smaller than the requested minimum.")
    rectangle = {"left": left, "top": top, "width": width, "height": height}
    return image.extract_area(left, top, width, height), {"rectangle": rectangle}


def filter_samples(operation, image, request):
    alpha = image.hasalpha()
    samples = image.extract_band(0, n=image.bands - 1) if alpha else image
    if operation == "adjust_tone":
        result = samples.gamma(exponent=1.25).linear(1.05, 4, uchar=True)
    elif operation == "sharpen_image":
        result = samples.sharpen(sigma=0.8)
    elif request["preset"] == "median3":
        result = samples.rank(3, 3, 4)
    else:
        result = samples.gaussblur(0.8)
    if alpha:
        result = result.bandjoin(image[image.bands - 1])
    return result


def channel_image(image, channel):
    if channel == "alpha" and image.hasalpha():
        selected = image[image.bands - 1]
    elif channel == "luma":
        if image.interpretation == "srgb":
            image = color_profile(image, "use_srgb").colourspace("b-w")
        selected = image[0]
    elif channel in {"red", "green", "blue"} and image.interpretation == "srgb":
        selected = image[("red", "green", "blue").index(channel)]
    else:
        raise ToolError("invalid_input", "The requested channel is missing.")
    selected = selected.copy(interpretation="b-w")
    selected.remove("icc-profile-data")
    return selected


def histogram(image, request):
    channel, bins = request["channel"], request["bins"]
    native = channel_image(image, channel).hist_find()
    counts = [int(value) for value in native.tolist()[0]]
    counts.extend([0] * (256 - len(counts)))
    step = 256 // bins
    return {
        "channel": channel, "bins": bins, "sample_count": image.width * image.height,
        "counts": [sum(counts[start:start + step]) for start in range(0, 256, step)],
        "clipped_low": counts[0], "clipped_high": counts[255],
    }


def transform(operation, image, source, codec, request):
    if operation == "resize_image":
        return resize(image, request)
    if operation == "thumbnail":
        return thumbnail(image, source, codec, request)
    if operation == "rotate_image" and request["rotation"] != "auto":
        return image.rot(f"d{request['rotation']}")
    if operation == "flip_image":
        return image.flip(request["direction"])
    if operation == "crop_image":
        return crop_image(image, request)
    if operation == "pad_image":
        return pad_image(image, request)
    if operation == "strip_icc":
        image = image.copy()
        image.remove("icc-profile-data")
    if operation == "prepare_image_batch" and (request["scale_percent"] is not None or request["fit"] is not None):
        image = resize(image, request)
    if operation in {"convert_image", "convert_color_profile", "prepare_image_batch"}:
        image = color_profile(image, request["profile"])
    return image


def prepare_output(image, codec, request):
    if codec in {"jpeg", "heic"} and image.hasalpha():
        background = request["background"]
        if background is None:
            raise ToolError("invalid_input", f"{codec.upper()} output with alpha requires a background.")
        image = flatten(image, background)
    if codec == "heic" and not heic_encoder_available():
        raise ToolError("unsupported_capability", "The HEVC encoder is unavailable.")
    if codec == "heic" and image.interpretation == "b-w":
        if image.get_typeof("icc-profile-data"):
            raise ToolError("unsupported_capability", "Use use_srgb to convert profiled gray to HEIC.")
        image = image.colourspace("srgb")
    check_dimensions(image.width, image.height, MAX_OUTPUT_AXIS)
    return image


def write_target(output, limit, encode, *, seekable=False, drain_on_limit=False):
    exceeded = False
    with output.open("x+b") as stream:
        def write(chunk):
            nonlocal exceeded
            if exceeded or stream.tell() + len(chunk) > limit:
                exceeded = True
                # The 8.14 Deep Zoom ZIP writer can retry a failed write
                # indefinitely. Drain that writer without growing the file.
                return len(chunk) if drain_on_limit else -1
            return stream.write(chunk)

        def seek(offset, whence):
            nonlocal exceeded
            position = stream.seek(offset, whence)
            if position > limit:
                exceeded = True
                return -1
            return position

        target = pyvips.TargetCustom()
        target.on_write(write)
        if seekable:
            target.on_seek(seek)
            target.on_read(stream.read)
        try:
            encode(target)
        finally:
            if exceeded:
                raise ToolError("invalid_input", "The output exceeded its byte limit.")


def heic_encoder_available():
    return decode.pillow_heif is not None and bool(decode.pillow_heif.libheif_info().get("HEIF"))


def save_heic(image, output, limit):
    """Give the codec only bounded, oriented RGB samples and the requested ICC."""
    profile = metadata(image, "icc-profile-data", None)

    class Target:
        def write(self, data):
            if stream.tell() + len(data) > limit:
                raise ToolError("invalid_input", "The output exceeded its byte limit.")
            return stream.write(data)

    try:
        with output.open("xb") as stream:
            decode.pillow_heif.encode("RGB", (image.width, image.height), image.write_to_memory(), Target(),
                                      format="HEIF", quality=80, icc_profile=profile)
        with output.open("rb") as stream:
            if stream.read(12)[4:] != b"ftypheic":
                raise ToolError("native_failure", "Expected an HEVC primary image.")
        # heif_primary forces a full decode into memory before publication.
        encoded, facts = decode.heif_primary(output)
        if (facts["images"] != 1 or facts["source_depth"] != 8
                or image_info(encoded, "heic") != image_info(image, "heic")
                or metadata(encoded, "icc-profile-data", None) != profile):
            raise ToolError("native_failure", "The HEIC output did not match the requested layout.")
        return encoded
    except (ValueError, OSError, RuntimeError, SyntaxError, EOFError) as exc:
        raise ToolError("native_failure", "Cannot encode and verify this HEIC.") from exc


def check_still(source, codec, image, orientation, pages):
    """Do not silently turn the first frame or a color transform into a preservation claim."""
    from PIL import Image
    if (codec not in {"jpeg", "png", "gif", "tiff"} or pages != 1 or orientation != 1
            or metadata(image, "n-subifds", 0) or image.get_typeof("icc-profile-data")):
        raise ToolError("unsupported_capability", "Choose a single upright unprofiled JPEG, PNG, GIF or TIFF.")
    # Some libvips builds report APNG and pyramids as a single page.
    with Image.open(source, formats=(codec.upper(),)) as header:
        if (getattr(header, "is_animated", False) or header.info.get("icc_profile")
                or header.info.get("loop") is not None or "mp" in header.info
                or (codec == "tiff" and (330 in header.tag_v2 or 322 in header.tag_v2))):
            raise ToolError("unsupported_capability", "Keep animated, tiled, profiled or layered sources.")
    if codec == "jpeg":
        with source.open("rb") as stream:
            stream.seek(-2, 2)
            if stream.read() != b"\xff\xd9":
                raise ToolError("unsupported_capability", "Keep JPEGs with appended data or missing end markers.")


def rgba_samples(image):
    if image.interpretation == "b-w":
        gray = image[0]
        rgb = gray.bandjoin([gray, gray])
        return rgb.bandjoin(image[1] if image.bands == 2 else 255)
    return image.bandjoin(255) if image.bands == 3 else image


def verify_samples(image, encoded):
    if (not layout_supported(encoded) or (image.width, image.height) != (encoded.width, encoded.height)
            or (rgba_samples(image) != rgba_samples(encoded)).max() != 0):
        raise ToolError("native_failure", "Decoded WebP pixels differ. Keep the original.")


def save_still_webp(image, output, limit, mode):
    """Give libwebp only decoded samples. Some libvips versions synthesize EXIF even with strip."""
    from PIL import Image
    lossless = mode == "lossless_checked"
    samples = rgba_samples(image) if image.bands < 3 else image
    layout = "RGBA" if samples.bands == 4 else "RGB"

    class Target:
        def write(self, data):
            if stream.tell() + len(data) > limit:
                raise ToolError("invalid_input", "The output exceeded its byte limit.")
            return stream.write(data)

    try:
        with Image.frombytes(layout, (samples.width, samples.height), bytes(samples.write_to_memory())) as picture:
            with output.open("xb") as stream:
                picture.save(Target(), format="WEBP", lossless=lossless, exact=True, quality=92, method=5)
        encoded = load(output, "webp")
        if (image.width, image.height) != (encoded.width, encoded.height) or not layout_supported(encoded):
            raise ToolError("native_failure", "The WebP layout differs.")
        if lossless:
            verify_samples(image, encoded)
        else:
            encoded.avg()  # Require a full decode even for the explicitly lossy photo mode.
        return dict(image_info(encoded, "webp"), full_decode=True, pixels_verified=lossless,
                    lossy=not lossless, metadata_policy="sidecar_required")
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        raise ToolError("native_failure", "Cannot encode and verify this WebP.") from exc


def save(image, output, codec, request, limit):
    if codec == "webp" and request.get("webp_mode") in {"lossless_checked", "photo"}:
        return save_still_webp(image, output, limit, request["webp_mode"])
    if codec == "heic":
        encoded = save_heic(image, output, limit)
        return dict(image_info(encoded, codec), encoder="pillow-heif", compression="hevc",
                    lossy=True, full_decode=True)

    def encode(target):
        if codec == "png":
            image.pngsave_target(target, compression=6, bitdepth=8)
        elif codec == "jpeg":
            image.jpegsave_target(target, Q=85, subsample_mode="on")
        elif codec == "tiff":
            image.tiffsave_target(
                target, tile=True, tile_width=request["tile_size"], tile_height=request["tile_size"],
                compression="deflate", pyramid=request["pyramid"], subifd=request["pyramid"],
            )
        else:
            image.webpsave_target(target, Q=82, lossless=request["webp_mode"] == "lossless")

    write_target(output, limit, encode, seekable=codec == "tiff")
    # Check the encoded header through the same fixed loader.
    encoded = load(output, codec)
    info = image_info(encoded, codec)
    if codec == "tiff":
        info.update(
            tile_width=request["tile_size"], tile_height=request["tile_size"],
            compression="deflate", levels=1 + metadata(encoded, "n-subifds", 0),
        )
    return info


def probe_output(sample, path, codec, profile, mode=None):
    options = dict(webp_mode=mode, tile_size=256, pyramid=False)
    try:
        image = prepare_output(color_profile(sample, profile), codec, options)
        info = save(image, path, codec, options, 1024 * 1024)
        if codec != "heic":
            load(path, codec).avg()
        return (info["width"], info["height"], info["icc_present"]) == (32, 24, profile == "use_srgb")
    except (OSError, ValueError, ToolError, pyvips.Error):
        return False


def conversion_formats(scratch, caps):
    """Exercise the same savers and color transforms that conversion calls use."""
    inputs = [name for name, status in caps["formats"].items() if status == "decoded"]
    if caps["heic_fallback"]["decoded"] and "heic" not in inputs:
        inputs.append("heic")
    formats = {}
    profiles = {"preserve": {"outputs": []}, "use_srgb": {"outputs": []}}
    sample = pyvips.Image.black(32, 24, bands=3).copy(interpretation="srgb").new_from_image([24, 120, 200])
    for codec, extensions in EXTENSIONS.items():
        item = dict(extensions=list(extensions), mime_type=MIME_TYPES[codec],
                    requires_background_for_alpha=codec in {"jpeg", "heic"})
        if codec == "heic":
            item.update(compression="hevc", encoder="pillow-heif", lossy=True)
        for name, profile in profiles.items():
            path = scratch / f"test-{name}-{codec}"
            if probe_output(sample, path, codec, name):
                profile["outputs"].append(codec)
            if codec == "webp":
                profile["webp_modes"] = [mode for mode, valid in (
                    ("lossy", codec in profile["outputs"]),
                    ("lossless", probe_output(sample, path.with_suffix(".lossless"), codec, name, "lossless")),
                    ("lossless_checked", name == "preserve" and probe_output(
                        sample, path.with_suffix(".checked"), codec, name, "lossless_checked")),
                    ("photo", name == "preserve" and probe_output(
                        sample, path.with_suffix(".photo"), codec, name, "photo")),
                ) if valid]
        item["available"] = any(codec in profile["outputs"] for profile in profiles.values())
        if not item["available"]:
            item["reason"] = "round_trip_unavailable"
        formats[codec] = item
    for profile in profiles.values():
        profile["available"] = bool(profile["outputs"])
    return dict(status="ok", inputs=inputs, outputs=[k for k, v in formats.items() if v["available"]],
                profiles=profiles, formats=formats, tool="convert_image", batch=True,
                batch_tool="prepare_image_batch", default_profile="preserve")


def split_channels(image, scratch, request, byte_limit, file_byte_limit):
    channels = [(name, channel_image(image, name)) for name in request["channels"]]
    check_dimensions(image.width, image.height, MAX_OUTPUT_AXIS)
    output = scratch / "output"
    output.mkdir()
    files = []
    for name, selected in channels:
        filename = f"{name}.png"
        path = output / filename
        info = save(selected, path, "png", request, min(byte_limit, file_byte_limit))
        byte_limit -= path.stat().st_size
        files.append({"channel": name, "output_file": filename, **info})
    return {"channels": files}


def pyramid_layout(width, height):
    sizes = [(width, height)]
    while max(width, height) > 1:
        width, height = (width + 1) // 2, (height + 1) // 2
        sizes.append((width, height))
    layout = [
        ((width + PYRAMID_TILE - 1) // PYRAMID_TILE, (height + PYRAMID_TILE - 1) // PYRAMID_TILE)
        for width, height in reversed(sizes)
    ]
    if sum(columns * rows for columns, rows in layout) > MAX_PYRAMID_TILES:
        raise ToolError("invalid_input", "The pyramid exceeds the 1024-tile limit.")
    return layout


def make_pyramid(image, scratch, request, byte_limit, file_byte_limit):
    layout = pyramid_layout(image.width, image.height)
    background = request["background"]
    if image.hasalpha() and background is None:
        raise ToolError("invalid_input", "Pyramid output with alpha requires a background.")
    image = flatten(color_profile(image, "use_srgb"), background)

    descriptor = "image.dzi"
    names = {"untitled.dzi": descriptor}
    levels = []
    for level, (columns, rows) in enumerate(layout):
        levels.append({"level": level, "tile_count": columns * rows})
        for y in range(rows):
            for x in range(columns):
                tile = f"{level}/{x}_{y}.jpg"
                names[f"untitled_files/{tile}"] = f"image_files/{tile}"

    # Use a bounded native ZIP target before staging the descriptor and tiles.
    # This caps bytes during native writes, including on filesystems without quotas.
    archive = scratch / "pyramid.zip"
    write_target(
        archive, min(byte_limit, file_byte_limit),
        lambda target: image.dzsave_target(
            target, layout="dz", container="zip", compression=0,
            tile_size=PYRAMID_TILE, overlap=PYRAMID_OVERLAP, depth="onepixel",
            suffix=".jpg[Q=85,strip]",
        ),
        drain_on_limit=True,
    )
    output = scratch / "output"
    output.mkdir()
    with zipfile.ZipFile(archive) as tiles:
        # libvips 8.14 adds an outer archive directory.
        prefix = "untitled/" if "untitled/untitled.dzi" in tiles.namelist() else ""
        members = {
            item.filename: item for item in tiles.infolist()
            if item.filename != prefix + "untitled_files/vips-properties.xml"
        }
        if members.keys() != {prefix + name for name in names}:
            raise ToolError("native_failure", "libvips produced an unexpected pyramid layout.")
        for name, relative in names.items():
            member = members[prefix + name]
            if not 0 < member.file_size <= min(file_byte_limit, byte_limit):
                raise ToolError("invalid_input", "The output exceeded its byte limit.")
            byte_limit -= member.file_size
            path = output / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with tiles.open(member) as source, path.open("xb") as target:
                while chunk := source.read(64 * 1024):
                    target.write(chunk)
    archive.unlink()
    return {
        "descriptor": descriptor, "width": image.width, "height": image.height,
        "tile_size": PYRAMID_TILE, "overlap": PYRAMID_OVERLAP, "tile_count": len(names) - 1,
        "levels": levels,
    }


def select_page(source, codec, page, *, facts_only=False, inspect_gif=False, fail_on="truncated"):
    first = load(source, codec, fail_on=fail_on)
    pages = metadata(first, "n-pages", 1)
    # gifload exposes the full count on frame zero with n=1.
    header_only = inspect_gif and codec == "gif" and page == 0
    if pages < 1 or page >= pages or (pages > MAX_SOURCE_PAGES and not header_only):
        raise ToolError("invalid_input", "The source page count or selected page is out of range.")
    image = load(source, codec, page, fail_on=fail_on) if page else first
    if not facts_only:
        check_dimensions(image.width, image.height, MAX_AXIS)
    orientation = metadata(image, "orientation", 1)
    if orientation not in range(1, 9):
        raise ToolError("invalid_input", "The stored orientation is invalid.")
    return image, orientation, pages


def check_exif(data):
    # Some loaders ignore orientation or normalize an invalid value to one.
    from PIL import Image

    tags = Image.Exif()
    tags.load(bytes(data))
    if tags.get(274, 1) != 1 or tags.get_ifd(34665).get(40961, 1) != 1:
        raise ValueError("Unsupported orientation or color space.")


def check_jpeg_structure(data):
    # Skip length-delimited segments, including any embedded EXIF thumbnail.
    # In scan data, skip stuffed bytes and restart markers until the next marker.
    pos = 2
    while pos < len(data):
        if data[pos] != 0xff:
            break
        while pos < len(data) and data[pos] == 0xff:
            pos += 1
        if pos == len(data):
            break
        marker = data[pos]
        pos += 1
        if marker == 0xd9 and pos == len(data):
            return
        if marker in (0, 0xd8, 0xd9):
            break
        size = int.from_bytes(data[pos:pos + 2], "big")
        if size < 2 or pos + size > len(data):
            break
        if marker == 0xe2 and data.startswith((b"ICC_PROFILE", b"MPF\0"), pos + 2):
            break
        if marker == 0xe1 and data.startswith(b"Exif\0\0", pos + 2):
            check_exif(data[pos + 2:pos + size])
        pos += size
        if marker == 0xda:
            match = re.compile(rb"\xff[^\x00\xd0-\xd7]").search(data, pos)
            if not match:
                break
            pos = match.start()
    raise ValueError("Invalid or unsupported JPEG structure.")


def check_png_structure(data, image):
    # libpng can deliver all rows even when the zlib trailer is missing.
    # Allow at most four bytes per pixel and a filter byte per row in each pass.
    remaining = (4 * image.width + 7) * image.height
    stream = zlib.decompressobj()
    pos = 8
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], "big")
        tag = data[pos + 4:pos + 8]
        end = pos + 8 + size
        if end + 4 > len(data) or tag in (b"acTL", b"fcTL", b"fdAT", b"iCCP", b"cICP"):
            break
        if zlib.crc32(memoryview(data)[pos + 4:end]) != int.from_bytes(data[end:end + 4], "big"):
            break
        if tag == b"eXIf":
            check_exif(data[pos + 8:end])
        if tag == b"gAMA" and data[pos + 8:end] != (45455).to_bytes(4, "big"):
            break
        if tag == b"IDAT":
            for start in range(pos + 8, end, 65536):
                block = data[start:min(start + 65536, end)]
                while block:
                    remaining -= len(stream.decompress(block, 65536))
                    if remaining < 0 or stream.unused_data:
                        raise ValueError("Excess PNG data.")
                    block = stream.unconsumed_tail
        pos = end + 4
        if tag == b"IEND":
            if size == 0 and pos == len(data) and stream.eof:
                return
            break
    raise ValueError("Invalid or unsupported PNG structure.")


def check_lossless_webp(data, image, staged):
    # A successful decode alone does not prove lossless coding or a complete RIFF.
    if int.from_bytes(data[4:8], "little") != len(data) - 8:
        raise ValueError("Incorrect RIFF size.")
    pos = 12
    chunks = {}
    while pos < len(data):
        tag = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        end = pos + 8 + size
        if (tag not in (b"VP8X", b"VP8L", b"EXIF", b"XMP ") or tag in chunks
                or not size or end > len(data) or (size % 2 and data[end:end + 1] != b"\0")):
            raise ValueError("Invalid or unsupported WebP chunk.")
        chunks[tag] = memoryview(data)[pos + 8:end]
        pos = end + size % 2
    if b"VP8X" in chunks:
        header = chunks[b"VP8X"]
        if (len(header) != 10 or header[0] & ~0x1c or any(header[1:4])
                or int.from_bytes(header[4:7], "little") + 1 != image.width
                or int.from_bytes(header[7:10], "little") + 1 != image.height
                or bool(header[0] & 8) != (b"EXIF" in chunks)
                or bool(header[0] & 4) != (b"XMP " in chunks)
                or list(chunks)[:2] != [b"VP8X", b"VP8L"]):
            raise ValueError("Invalid WebP extended header.")
    elif list(chunks) != [b"VP8L"]:
        raise ValueError("Expected one lossless WebP frame.")
    if staged and (b"EXIF" in chunks or b"XMP " in chunks):
        raise ValueError("Staged WebP contains metadata.")
    if b"EXIF" in chunks:
        check_exif(chunks[b"EXIF"])
    frame = chunks[b"VP8L"]
    bits = int.from_bytes(frame[1:5], "little")
    if (len(frame) < 5 or frame[0] != 0x2f or bits >> 29
            or (bits & 0x3fff) + 1 != image.width or ((bits >> 14) & 0x3fff) + 1 != image.height):
        raise ValueError("Invalid lossless WebP frame.")


def pixel_image(path, codec, staged):
    image, orientation, pages = select_page(path, codec, 0, fail_on="warning")
    if (orientation != 1 or pages != 1 or not layout_supported(image)
            or image.get_typeof("icc-profile-data")):
        raise ToolError("unsupported_capability", "Use upright, unprofiled 8-bit still images.")
    data = path.read_bytes()
    if re.search(rb"(?:MotionPhoto|MicroVideo)", metadata(image, "xmp-data", b""), re.I):
        raise ValueError("Motion image.")
    if codec == "webp":
        check_lossless_webp(data, image, staged)
    else:
        check_still(path, codec, image, orientation, pages)
        if codec == "jpeg":
            check_jpeg_structure(data)
        else:
            check_png_structure(data, image)
    return image


def decode_record(image, codec):
    raw = rgba_samples(image).write_to_memory()
    if len(raw) != image.width * image.height * 4:
        raise ValueError("Incomplete RGBA read.")
    return dict(layout=codec, structure_valid=True, width=image.width, height=image.height,
                frames=1, orientation=1, color="unprofiled_srgb", samples=len(raw),
                rgba_sha256=hashlib.sha256(raw).hexdigest())


def verify_webp_pixels(scratch, payload):
    import PIL
    from PIL import features

    codec = payload["assets"]["source"]
    source = pixel_image(scratch / f"source.{codec}", codec, False)
    final = pixel_image(scratch / "final.webp", "webp", payload["staged"])
    limit = payload["pixel_limit"]
    decode.check_pixel_budget(source.width * source.height + final.width * final.height, limit, limit)
    verify_samples(source, final)
    original = decode_record(source, codec)
    encoded = decode_record(final, "webp")
    if original["rgba_sha256"] != encoded["rgba_sha256"]:
        raise ValueError("The decoded samples changed.")
    reader = dict(id="libvips", version=".".join(str(pyvips.version(i)) for i in range(3)))
    if payload["staged"]:
        if not features.check("webp"):
            raise ToolError("unsupported_capability", "The WebP encoder is unavailable.")
        return dict(status="ok", reader=reader, encoder=dict(id="pillow", version=PIL.__version__))
    return dict(status="ok", reader=reader, pixels=dict(
        source=original, final=encoded, lossless=True, coverage="full_rgba8_including_transparent_rgb",
    ))


def export(operation, image, source, codec, scratch, payload, pages):
    request = payload["request"]
    extra = {}
    if operation == "flatten_alpha":
        image = flatten(image, request["background"])
    elif operation == "trim_border":
        image, extra = trim_border(image, request)
    elif operation in {"adjust_tone", "sharpen_image", "denoise_image"}:
        image = filter_samples(operation, image, request)
    elif operation == "extract_page":
        extra = {"page_index": request["page_index"], "page_count": pages}
    elif operation == "make_mask":
        luma = color_profile(image, "use_srgb").colourspace("b-w")[0]
        image = luma >= request["threshold"]
        image.remove("icc-profile-data")
    else:
        image = transform(operation, image, source, codec, request)
    output_codec = "tiff" if operation == "make_tiled_tiff" else request.get("output_format", "png")
    if output_codec == "tiff" and operation != "make_tiled_tiff":
        request = dict(request, tile_size=256, pyramid=False)
    image = prepare_output(image, output_codec, request)
    info = image_info(image, output_codec) if payload["dry_run"] else save(
        image, scratch / "output", output_codec, request, payload["byte_limit"],
    )
    return {**info, **extra}


def heic_problem(exc):
    # Do not echo native diagnostics. They can contain local file names.
    detail = str(exc.__cause__ or exc).lower()
    if any(word in detail for word in ("unsupported", "not supported", "profile", "not implemented")):
        return {"reason": "unsupported_profile", "message": "Use a decoder for this HEIC profile or a verified prior preview."}
    if any(word in detail for word in ("corrupt", "truncated", "invalid input", "end of file", "bad seek", "invalid box")):
        return {"reason": "corrupt_source", "message": "Check the HEIC against the original or recover a verified copy."}
    return {"reason": "decode_failed", "message": "Check the HEIC profile and source integrity before retrying."}


def execute(scratch, payload):
    operation = payload["operation"]
    if operation == "verify_webp_pixels":
        try:
            return verify_webp_pixels(scratch, payload)
        except ToolError as exc:
            return exc.response()
        except (OSError, ValueError, SyntaxError, ImportError, zlib.error, pyvips.Error):
            return ToolError("native_failure", "Cannot verify the WebP pair.").response()
    if operation == "capabilities":
        caps = decode.probe(scratch, payload["heif_fallback"])
        if payload.get("conversions"):
            caps["conversions"] = conversion_formats(scratch, caps)
        return caps
    if operation == "compare_renderings":
        from .comparison import compare
        try:
            return compare(scratch, payload)
        except ToolError as exc:
            return exc.response()
        except (OSError, ValueError, pyvips.Error):
            return ToolError("native_failure", "Cannot compare these images.").response()
    codec = payload["codec"]
    source = scratch / f"source.{codec}"
    request = payload["request"]
    pixels = 0
    evidence = {}
    review = operation == "review_images"
    try:
        if operation == "create_contact_sheet":
            image, pixels = contact_sheet(scratch, payload["assets"], request)
            check_dimensions(image.width, image.height, MAX_OUTPUT_AXIS)
            info = save(image, scratch / "output", "png", request, payload["byte_limit"])
            return {"status": "ok", **info, "input_pixels": pixels}
        page = request["page_index"]
        if review:
            operation = "thumbnail"
        maximum = request.get("max_input_pixels", payload["pixel_limit"])
        if codec == "heic" and (page or operation not in {
            "get_info", "thumbnail", "verify_decode", "convert_image", "prepare_image_batch",
        }):
            raise ToolError("unsupported_capability", "Use primary image inspection, conversion or thumbnail.")
        if operation == "recover_preview":
            if codec != "jpeg":
                raise ToolError("unsupported_capability", "Recovery supports only JPEG.")
            image = pyvips.Image.jpegload(str(source), fail_on="none")
            check_dimensions(image.width, image.height, MAX_AXIS)
            orientation, pages = metadata(image, "orientation", 1), 1
        elif codec == "heic" and payload.get("heif_fallback"):
            image, evidence = decode.heif_primary(source, payload["pixel_limit"], maximum)
            orientation, pages = 1, 1
        else:
            image, orientation, pages = select_page(
                source, codec, page, facts_only=operation == "verify_decode",
                inspect_gif=operation == "get_info" or review,
            )
            if operation == "verify_decode" and (
                max(image.width, image.height) > MAX_AXIS or image.width * image.height > MAX_PIXELS
            ):
                return {"status": "ok", "header": "ok", "full_decode": False, "preservation_ok": False,
                        "truncated": None, "profile": "unchecked", "recovery": "none",
                        "warnings": ["oversized"], **source_info(image, codec, orientation, page, pages)}
        if codec == "heic" and operation in {"convert_image", "prepare_image_batch"}:
            if evidence.get("source_depth", metadata(image, "heif-bitdepth", 8)) > 8:
                raise ToolError("unsupported_capability", "HEIC conversion requires an 8-bit primary.")
            evidence.update(primary_only=True, images=evidence.get("images", pages))
        selected_pixels = image.width * image.height
        if operation == "compose_overlay":
            overlay, _, _ = select_page(scratch / "overlay.png", "png", 0)
            check_overlay(image, overlay)
            selected_pixels += overlay.width * overlay.height
        decode.check_pixel_budget(selected_pixels, payload["pixel_limit"], maximum)
        pixels = selected_pixels
        if review:
            evidence["source"] = source_info(image, codec, orientation, page, pages)
            if codec == "gif" and pages > MAX_SOURCE_PAGES:
                raise ToolError("invalid_input", "The GIF exceeds the frame limit for thumbnails.")
        if operation == "recover_preview":
            check_layout(image)
            preview = image.autorot().thumbnail_image(request["width"], height=request["width"],
                                                      size="down", no_rotate=True)
            info = save(preview, scratch / "output", "png", request, payload["byte_limit"])
            info.update(warnings=["PARTIAL_PREVIEW_ONLY"], preservation_ok=False, recovery="tolerant")
        elif operation in {"get_info", "verify_decode"}:
            info = {**source_info(image, codec, orientation, page, pages), **evidence}
            if operation == "verify_decode":
                info = decode.verify(image, codec, source, info, check_profile, layout_supported)
        else:
            check_layout(image, preserve_invalid_profile=operation == "strip_icc")
            if operation == "convert_image" and request.get("webp_mode") in {"lossless_checked", "photo"}:
                if request["webp_mode"] == "photo" and codec != "jpeg":
                    raise ToolError("unsupported_capability", "The photo WebP mode accepts JPEG only.")
                check_still(source, codec, image, orientation, pages)
            image = image.autorot()
            if operation == "compose_overlay":
                image = compose_overlay(image, overlay, request)
            if operation == "image_histogram":
                info = histogram(image, request)
            elif operation == "split_channels":
                info = split_channels(image, scratch, request, payload["byte_limit"], payload["file_byte_limit"])
            elif operation == "make_image_pyramid":
                info = make_pyramid(image, scratch, request, payload["byte_limit"], payload["file_byte_limit"])
            else:
                info = export(operation, image, source, codec, scratch, payload, pages)
        return {"status": "ok", **info, **evidence, "input_pixels": pixels}
    except ToolError as exc:
        if hasattr(exc, "split_before"):
            evidence.update(reason="combined_pixels", split_before_index=exc.split_before)
        if exc.code == "chunk_full":
            return {"status": "deferred"}
        if review and codec == "heic" and exc.code in ("native_failure", "unsupported_capability"):
            evidence.update(heic_problem(exc))
        return {**exc.response(), **evidence, "input_pixels": pixels}
    except (OSError, pyvips.Error, zipfile.BadZipFile) as exc:
        if review and codec == "heic" and isinstance(exc, pyvips.Error):
            evidence.update(heic_problem(exc))
        if operation == "verify_decode":
            return {"status": "error", "code": "native_failure", "header": "failed",
                    "full_decode": False, "preservation_ok": False, "profile": "unchecked",
                    "recovery": "none", "truncated": None, "warnings": ["unreadable_header"]}
        return {
            **ToolError("native_failure", "libvips could not process this image.").response(),
            **evidence, "input_pixels": pixels,
        }


def main():
    pyvips.cache_set_max(0)
    scratch = Path(sys.argv[1])
    result = execute(scratch, json.load(sys.stdin))
    (scratch / "result.json").write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
