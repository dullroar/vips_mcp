"""Read-only comparison of primary renderings inside the libvips worker."""
from hashlib import sha256
from math import ceil

import pyvips
from PIL import Image

from . import decode
from .contracts import MAX_PIXELS, ToolError
from .worker import MAX_AXIS, check_dimensions, check_layout, color_profile, metadata, source_info

SAMPLE_AXIS = 1024


def _quantization(source):
    # Read JPEG tables only. Do not decode a second raster.
    try:
        with Image.open(source, formats=("JPEG",)) as image:
            table = image.quantization[0]
            return dict(luma_mean=sum(table) / len(table), luma_table=sha256(str(table).encode()).hexdigest())
    except (Image.DecompressionBombError, OSError, KeyError, ValueError):
        return None


def _read(source, codec, fallback):
    evidence = {"decoder": "libvips", "source_depth": 8}
    factor = 1
    if codec == "heic" and fallback:
        image, evidence = decode.heif_primary(source)
    else:
        loader = {"jpeg": "jpegload", "heic": "heifload", "png": "pngload", "webp": "webpload"}[codec]
        image = pyvips.Operation.call(loader, str(source), fail_on="warning")
        if codec == "webp" and metadata(image, "n-pages", 1) != 1:
            raise ToolError("unsupported_capability", "Use a single still WebP.")
        evidence.update(loader=loader, source_depth=metadata(image, "heif-bitdepth", 8))
    orientation = metadata(image, "orientation", 1)
    if orientation not in range(1, 9):
        raise ToolError("invalid_input", "Unknown orientation.")
    facts = source_info(image, codec, orientation, 0, metadata(image, "n-pages", 1))
    if codec == "jpeg":
        for factor in (1, 2, 4, 8):
            w, h = ceil(image.width / factor), ceil(image.height / factor)
            if max(w, h) <= MAX_AXIS and w * h <= MAX_PIXELS:
                break
        else:
            raise ToolError("pixel_limit", "No safe decoder scale.")
        if factor > 1:
            image = pyvips.Image.jpegload(str(source), shrink=factor, fail_on="warning")
        evidence["quantization"] = _quantization(source)
        evidence["subsampling"] = metadata(image, "jpeg-chroma-subsample", None)
    check_dimensions(image.width, image.height, MAX_AXIS)
    check_layout(image)
    if image.hasalpha():
        raise ToolError("unsupported_capability", "Only opaque images are supported.")
    profile = metadata(image, "icc-profile-data", None)
    facts.update(evidence, profile_sha256=sha256(profile).hexdigest() if profile else None,
                 decoded_pixels=image.width * image.height, decoder_shrink=factor)
    image = image.autorot()
    if profile:
        image = color_profile(image, "use_srgb")
    elif image.bands == 1:
        image = image.colourspace("srgb")
    sample = image.thumbnail_image(SAMPLE_AXIS, height=SAMPLE_AXIS, size="down", no_rotate=True).copy_memory()
    facts.update(sample_width=sample.width, sample_height=sample.height)
    return sample, facts


def _size(image, w, h):
    if (image.width, image.height) == (w, h):
        return image
    return image.resize(w / image.width, vscale=h / image.height)


def _align(a, b):
    # Compare all display rotations on the same small grid. Keep ties explicit.
    thumb = _size(a, 48, 48)
    other = _size(b, 48, 48)
    scores = sorted(((thumb - other.rot(angle)).abs().avg(), angle) for angle in range(4))
    angle = scores[0][1]
    return b.rot(angle), 90 * angle, scores[1][0] - scores[0][0] < 0.25


def _center_crop(a, b):
    # Test symmetric crops on a bounded grid. Never replace the full-extent metrics.
    a, b = _size(a, 80, 80), _size(b, 80, 80)
    baseline = (a - b).abs().avg()
    if baseline < 2:
        return None
    best, match = baseline * 0.5, None
    for side, source, target in (("left", a, b), ("right", b, a)):
        for margin in (2, 4, 8, 10, 12, 16, 20):
            size = 80 - margin * 2
            candidate = _size(source.crop(margin, margin, size, size), 80, 80)
            error = (candidate - target).abs().avg()
            if error < best:
                best = error
                match = dict(side=side, retained_fraction_per_axis=size / 80,
                             before_mae=baseline, after_mae=error)
    return match


def _metrics(a, b):
    w, h = min(a.width, b.width), min(a.height, b.height)
    a, b = (_size(img, w, h).cast("double") for img in (a, b))
    # Full range sRGB samples. Compute local luminance SSIM with box windows.
    def luma(img):
        return img[0] * 0.2126 + img[1] * 0.7152 + img[2] * 0.0722

    def mean(img):
        return img.shrink(min(8, w), min(8, h))

    x, y = luma(a), luma(b)
    u, v = mean(x), mean(y)
    var = mean(x*x + y*y) - u*u - v*v
    cov = mean(x*y) - u*v
    ssim = ((2*u*v + 6.5025) * (2*cov + 58.5225) /
            ((u*u + v*v + 6.5025) * (var + 58.5225))).avg()
    error = (a - b).abs()
    grid = mean(error.bandmean())
    maximum, col, row = grid.maxpos()
    return dict(width=w, height=h, luminance_mae=(x-y).abs().avg(), tone_shift=(y-x).avg(),
                rgb_mae=error.avg(), peak_error=error.max(), ssim=ssim,
                worst_region=dict(column=col, row=row, grid_width=grid.width, grid_height=grid.height,
                                  rgb_mae=maximum))


def compare(scratch, payload):
    sides, reasons = {}, []
    for side, codec in payload["assets"].items():
        sides[side] = _read(scratch / f"{side}.{codec}", codec, payload["heif_fallback"])
    (a, left), (b, right) = sides["left"], sides["right"]
    b, rotation, tied = _align(a, b)
    w, h = right["width"], right["height"]
    if rotation % 180:
        w, h = h, w
    sx, sy = w / left["width"], h / left["height"]
    metrics = _metrics(a, b)
    crop = abs(sx - sy) > max(sx, sy) * 0.005
    centered = _center_crop(a, b)
    if centered:
        reasons.append("center_crop_candidate")
    if tied:
        reasons.append("ambiguous_rotation")
    if rotation:
        reasons.append("rotation_candidate")
    if crop:
        reasons.append("crop_or_aspect_change")
    if (w, h) != (left["width"], left["height"]):
        reasons.append("scale_difference")
    if left["profile_sha256"] != right["profile_sha256"]:
        reasons.append("profile_difference")
    if left["orientation"] != right["orientation"]:
        reasons.append("orientation_difference")
    if left["source_depth"] != right["source_depth"]:
        reasons.append("depth_difference")
    different_tables = (left.get("quantization") and right.get("quantization")
                        and left["quantization"] != right["quantization"])
    if different_tables:
        reasons.append("different_jpeg_quantization")
    if left.get("quantization") != right.get("quantization"):
        reasons.append("encoding_difference")
    if metrics["peak_error"]:
        reasons.append("pixel_difference")
    if abs(metrics["tone_shift"]) >= 2:
        reasons.append("tone_difference")
    if metrics["worst_region"]["rgb_mae"] > max(4, metrics["rgb_mae"] * 4):
        reasons.append("localized_difference")
    if any(f["width"] > metrics["width"] or f["height"] > metrics["height"]
           for f in (left, dict(width=w, height=h))):
        reasons.append("scaled_assessment")
    metrics.update(right_rotation_clockwise=rotation, scale_x=sx, scale_y=sy,
                   crop="possible" if crop or centered else "unknown", centered_crop=centered,
                   recompression="possible" if different_tables else "unknown",
                   coverage="full_extent", pixel_limit=MAX_PIXELS, sample_axis_limit=SAMPLE_AXIS)
    return dict(status="ok", left=left, right=right, assessment=metrics, reasons=reasons)
