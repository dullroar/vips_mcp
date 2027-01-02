---
gist: "Read me when: choosing bounded vips_mcp tool inputs, defaults, limits, or backend validation fixtures."
---

# Backend notes for the bounded image tools

This document defines the first public profile for the [tool catalog](../plans/archive/sharpen-mcp/catalog.md). The tables separate adapter choices from observations of the installed native tools. Recheck the observations when the image changes. Use the same approach for another backend. Map the published operation families, inventory the installed build, test small decoded outputs and record the features that the adapter will expose.

## Build and sources

The tested Docker image ID was `sha256:82e31126ee2d20461dd2aed986228af78ebbe08ae8a22100a66037b8e9573ec5`. The Dockerfile starts from the `python:3.12-slim-bookworm` tag and resolves Debian packages at build time. Compare the versions below when repeating the probes with a new build.

```sh
docker build --tag vips-mcp-backend-evidence:01 .
docker run --rm -it --network none --read-only \
  --tmpfs /tmp:rw,nosuid,nodev,mode=1777 vips-mcp-backend-evidence:01 bash
cd "$(mktemp -d)"
vips --version
vips -l
python --version
dpkg-query -W libvips-tools libvips42 libjpeg62-turbo libpng16-16 libwebp7 libtiff6 liblcms2-2 libheif1 libpoppler-glib8 libmagickcore-6.q16-6 librsvg2-2
```

The amd64 image reported `vips-8.14.1`, Python `3.12.16`, and Debian packages `libvips-tools` and `libvips42` at `8.14.1-3+deb12u3`. The delegate packages reported JPEG Turbo `1:2.1.5-2`, libpng `1.6.39-2+deb12u6`, libwebp `1.2.4-0.2+deb12u1`, libtiff `4.5.0-6+deb12u4`, Little CMS `2.14-2+deb12u1`, libheif `1.15.1-1+deb12u1`, Poppler GLib `22.12.0-2+deb12u3`, ImageMagick core `8:6.9.11.60+dfsg-1.6+deb12u15`, and librsvg `2.54.7+dfsg-1~deb12u1`.

- Read `man vips`, `man vipsheader` and `man vipsthumbnail` on a machine with the manuals. The slim image has neither `man` nor the three manual files. The host used for the manual review had 8.15.1. The Bookworm manuals cover operation listing, header field selection and the thumbnail size syntax. Use `vips <operation>`, `vipsheader --help` and `vipsthumbnail --help` in the image to check the installed CLI. [vips(1)](https://manpages.debian.org/bookworm/libvips-tools/vips.1.en.html) · [vipsheader(1)](https://manpages.debian.org/bookworm/libvips-tools/vipsheader.1.en.html) · [vipsthumbnail(1)](https://manpages.debian.org/bookworm/libvips-tools/vipsthumbnail.1.en.html)
- Use the function list and the API operator index by section to account for operation families. Current API examples can use features from newer versions. [Function list](https://github.com/libvips/libvips/blob/master/doc/function-list.md) · [API operator index](https://www.libvips.org/API/current/#additional-documentation)
- Use **Thumbnail size** and **Cropping** for fit and attention crop behavior. Use **Resample** and the 8.14.1 source for the distinction between loading a thumbnail directly and resizing an already loaded image. [Thumbnail guide](https://www.libvips.org/API/current/using-vipsthumbnail.html#thumbnail-size) · [Resample](https://www.libvips.org/API/current/libvips-resample.html) · [8.14.1 thumbnail implementation](https://github.com/libvips/libvips/blob/v8.14.1/libvips/resample/thumbnail.c)
- See **Average a region of interest box on an image** for a Python example of a fixed crop followed by measurement. [Python examples](https://www.libvips.org/API/current/examples.html)
- Use **Reading multipage images** for page selectors and stacked-frame metadata. Use **Writing DeepZoom pyramids** for the descriptor and tile directory. [Multipage and animated images](https://www.libvips.org/API/current/multipage-and-animated-images.html#reading-multipage-images) · [Deep Zoom guide](https://www.libvips.org/API/current/making-image-pyramids.html#writing-deepzoom-pyramids) · [TIFF saver](https://www.libvips.org/API/current/method.Image.tiffsave.html) · [ICC transform](https://www.libvips.org/API/current/method.Image.icc_transform.html)

## Shared adapter contract

### Inputs, output and limits

- Use local paths relative to the configured roots. Check resolved paths, file kind and collisions. Reject URI schemes, native option suffixes and unknown fields before native dispatch. A path is at most 512 UTF-8 bytes. Use fixed CLI argument arrays or a direct libvips call. Use positive signatures and the named loaders below. Enforce the same loader allowlist when using `thumbnail` with its automatic loader selection.
- An image-producing tool takes `input_path` and `output_file` unless its row specifies another output. Image transforms default to PNG. The default page index is 0. Accept optional `page_index` in 0–31 for TIFF, GIF and WebP. Decode one selected page. Use page 0 for single-page loaders and reject a nonzero selection. Apply recorded orientation before measuring geometry. Normalize the output orientation to 1 when the output retains an orientation field. `get_info` also reports the stored dimensions and orientation so callers can relate the display coordinates to the source.
- Return `status` and, for image output, `output_file`, `mime_type`, `width`, `height`, `bands`, `has_alpha`, and `icc_present`. Use paths relative to configured roots and omit native paths and command output. Per-file errors contain `code` and a bounded `message`. Use `invalid_input` for invalid fields, limits and out-of-range selections, `unsupported_capability` for unsupported media or missing features, `conflict` for output collisions and `native_failure` for unexpected native errors and deadline expiry.
- Limit each input to 64 MiB, with at most 40 million decoded pixels per selected page, 16,384 pixels on either input axis and 32 source pages or frames. For longer GIFs only, `get_info` and the source inspection in `review_images` can report `n-pages` from `gifload(page=0, n=1)`. Stop before rendering and keep all other limits. Check the selected page dimensions separately because TIFF pages can vary. Limit targets to 1–8192 pixels per axis and at most 40 million pixels per output. Apply the same pixel limits to intermediate images, except the streamed pyramid's separate tile count limit. Check overlay and contact sheet aggregate decoded pixels against 40 million.
- Limit a batch to 32 files and 160 million selected input pixels. Process matches in lexicographic relative-path order. Limit native processes to one per job, two active jobs per server, and two libvips threads per job. Use a 30 s cumulative deadline per file and 120 s per job, including metadata probes. Bound captured native output to 64 KiB per command. Kill timed-out work and discard staged output.
- Cap scratch use at 512 MiB per job, including native temporary files, intermediates and staged outputs. Cap one output image at 128 MiB and total published outputs at 256 MiB per job. Apply limits while writing as well as before publication. Stage beside or on the same filesystem as the destination, check actual sizes and publish atomically with no overwrite. Batch files publish individually. A pyramid or channel set publishes as one directory. These limits are adapter budgets and need enforcement in the implementation.

### Codecs, color and alpha

| Public format | MIME type | Allowed loader | Output profile |
| --- | --- | --- | --- |
| JPEG | `image/jpeg` | `jpegload` | `jpegsave`, Q 85, explicit chroma subsampling on |
| PNG | `image/png` | `pngload` | `pngsave`, compression 6, non-palette 8-bit |
| WebP | `image/webp` | `webpload` | `webpsave`, Q 82 or explicit lossless. Checked and photo modes use Pillow with decoded samples only, then libvips for independent read-back. |
| TIFF | `image/tiff` | `tiffload` | `tiffsave` with tiled Deflate |
| HEIC | `image/heic` | `pillow-heif` or `heifload` | `pillow-heif`, HEVC Q 80, opaque 8-bit RGB |
| GIF | `image/gif` | `gifload` | Input only |

Some libvips builds can decode HEIC but cannot encode HEVC. Others lack
both features. The worker loads the pinned `pillow-heif` wheel before
libvips. On Linux, loading libvips first can bind the wheel to a system
libheif without an HEVC encoder. Libvips performs geometry, color and
alpha operations. Only the final RGB samples and selected ICC profile go
to the HEVC encoder. The worker checks the byte limit before it writes
the encoded buffer to scratch.

Match the declared output format to its extension. Accept `.jpg` or `.jpeg` for JPEG and `.tif` or `.tiff` for TIFF. Transform 8-bit grayscale, RGB and their alpha variants. Inspection can report a recognized file's other layout with a capability notice. Defer CMYK, 16-bit, HDR and specialized TIFF layouts until tested. Use single-image, nonanimated output.

- Retain a valid embedded profile in `preserve` mode on compatible outputs. Keep compatible untagged input untagged in that mode. Use `use_srgb` to transform embedded RGB profiles through Little CMS, with relative intent and 8-bit output. For untagged RGB, assume sRGB. For grayscale in `use_srgb`, convert to RGB through a tested compatible path before attaching sRGB. Reject unsupported embedded profile and pixel-layout combinations. Keep alpha unchanged through the color conversion. Normalize overlay assets and sheet tiles to sRGB before combining them.
- Preserve straight alpha in PNG, WebP and tiled TIFF. WebP can change RGB under fully transparent pixels, including in lossless mode. Geometry that resamples must filter premultiplied samples and restore straight alpha after filtering. Use the native thumbnail path where possible. Require an explicit opaque `background` for JPEG or HEIC if the input has alpha. Apply it with `flatten` before saving. A background is `white`, `black`, or three integers in 0–255. Allow `transparent` only for alpha-capable padding. For opaque padding on an alpha image use an opaque padding value and preserve the foreground alpha.
- Output policy covers orientation, ICC and alpha. Other source metadata can be dropped. For `strip_icc`, remove `icc-profile-data` without transforming pixel values. Use a lossless PNG output. A caller who needs sRGB appearance should use `convert_color_profile` first. The 8.14 CLI saver flag `--strip` removes all metadata. Use `vips_image_remove` on a copied image if the implementation retains other metadata.

### Geometry

Use oriented dimensions `W × H` and one uniform scale. For percentage resize, use `scale_percent / 100`. For fit, use the smaller axis ratio. For fill, use the larger. Round positive dimensions to the nearest integer, with halves rounded up and a minimum of 1 pixel. Keep fit within the box. Center crop or pad with the integer floor of half the excess on each leading side. Extra pixels go to the right or bottom. The fit and percentage paths preserve aspect up to integer rounding. Use Lanczos3 for general resize. Thumbnail uses the installed native algorithm and checks the same size bounds. Use native `thumbnail` on the original file when shrinking to preserve loader optimizations. Leave `linear` off. Check native dimensions against the contract and correct rounding only when necessary.

Default fit and thumbnail to down-only. Percentage resize can explicitly enlarge. For fill with `allow_upscale=false`, reject a box that would require enlargement before processing. This avoids the native behavior of returning a smaller uncropped result. To resize to 75 percent, use `scale_percent=75`; a 320 × 160 image becomes 240 × 120. To reduce by 75 percent, use `scale_percent=25`; it becomes 80 × 40.

## Tool profiles

Ranges in this section are inclusive. Inputs with discrete counts or coordinates are integers. Background, page, path and result rules come from the shared contract. Examples give the other fields for a valid request.

| Core tool | Fields and defaults | Example and backend/result |
| --- | --- | --- |
| `get_info` | `input_path`, optional `page_index=0` | `input_path="oriented.jpg"`. Read bounded `vipsheader -f` fields. Return stored and oriented dimensions, `mime_type`, `pixel_format`, `interpretation`, `bands`, `has_alpha`, `orientation` (1–8, default 1), `page_index`, `page_count` (default 1), `icc_present` and finite capability notices. |
| `resize_image` | Exactly one of `scale_percent` (integer 1–400) or `fit={width,height,allow_upscale=false}` | `scale_percent=75` for 320 × 160 → 240 × 120. Use `resize` for scale, oriented `thumbnail` or equivalent for fit. |
| `thumbnail` | `width` required, `height=width`, `mode=fit\|fill` default fit, `crop=centre\|attention` for fill, default centre, `allow_upscale=false` | `width=64,mode="fill",crop="attention"` makes a 64 × 64 PNG. Use `thumbnail --crop attention` and explicit bounds. |
| `convert_image` | `output_format=jpeg\|png\|webp\|tiff\|heic` required, `webp_mode=lossy\|lossless\|lossless_checked\|photo` default lossy for WebP only, `profile=preserve\|use_srgb` default preserve, optional opaque `background` for JPEG or HEIC | Checked WebP requires `preserve` and a simple still JPEG, PNG, GIF or TIFF. Photo mode accepts JPEG only and uses lossy Q 92. Save metadata separately. |
| `rotate_image` | `rotation=auto\|90\|180\|270` default auto, with angles in degrees clockwise | `rotation=90` uses `autorot` followed by `rot d90`. Auto only applies stored orientation. |
| `flip_image` | Required `direction=horizontal\|vertical` | `direction="horizontal"` calls `flip` after orientation. |
| `crop_image` | `left,top` in 0–16,383, `width,height` under the output bounds, rectangle entirely inside the oriented source | `left=240,top=30,width=60,height=100` calls `extract_area`. |
| `pad_image` | Required `width,height`, `background="white"`, `allow_upscale=false` | `width=64,height=64,background="white"` fits the source then centers it with `embed`. |
| `prepare_image_batch` | `input_directory`, `output_directory`, `dry_run=false`, one `recipe` with optional resize (same fields as `resize_image`) and required conversion (same codec options as `convert_image`) | `recipe={scale_percent:75,output_format:"jpeg"},dry_run:true` previews one directory level. Select recognized files, use page 0, replace the suffix with the canonical extension and preflight duplicate destinations. Return ordered source and output names and per-file outcomes. Dry-run publishes no files. |
| `convert_color_profile` | `profile=preserve\|use_srgb` default use_srgb | `profile="use_srgb"` writes an sRGB PNG with `icc_transform`; preserve carries forward the compatible source profile. |
| `strip_icc` | Shared image input only | `input_path="icc.png",output_file="stripped.png"` writes PNG without ICC, preserving decoded samples. |

| Expanded tool | Fields and defaults | Example and backend/result |
| --- | --- | --- |
| `create_contact_sheet` | `input_paths` list of 1–32 images, `output_file` PNG, `columns` 1–8 default 4, `tile_width,tile_height` 16–1024 default 256, `spacing` 0–32 default 4, opaque `background="white"` | Three paths with `columns=2,tile_width=64,tile_height=64` give a 132 × 132 grid. Sort paths, use first pages, fit and pad tiles, then `arrayjoin` with a blank cell at the end if needed. |
| `compose_overlay` | `overlay_path` PNG up to 2048 per axis, `anchor=nw\|ne\|centre\|sw\|se` default se, `inset` 0–256 default 0, `opacity_percent` 0–100 default 100 | `anchor="nw",inset=2,opacity_percent=50` scales the overlay alpha, then uses `composite2 over`. Require the entire overlay to fit. For centre, require inset 0. |
| `flatten_alpha` | Required opaque `background` | `background="white"` uses `flatten`; output is opaque PNG. |
| `trim_border` | Opaque input, opaque `background="white"`, `threshold` 0–64 default 10, `min_width,min_height` 1–8192 default 1 | Use `find_trim` and `extract_area`. Return the rectangle in oriented source coordinates. Reject an empty rectangle or one below the requested minimum. |
| `adjust_tone` | `preset=scan_lighten` default scan_lighten | On unsigned 8-bit channels, apply `gamma` with exponent 1.25, then `linear` with gain 1.05 and offset 4, clipping to 0–255. Keep alpha separate. |
| `sharpen_image` | `preset=mild` default mild | `sharpen --sigma 0.8` with 8.14 defaults for other coefficients. Keep alpha separate. |
| `denoise_image` | `preset=median3\|blur_mild` default median3 | `rank 3 3 4` implements a 3 × 3 median. `gaussblur 0.8` gives mild blur. Keep alpha separate. |
| `image_histogram` | `channel=luma\|red\|green\|blue\|alpha` default luma, `bins=16\|32\|64\|256` default 16 | `channel="luma",bins=16` groups contiguous native bins of `hist_find` over unsigned 8-bit samples. Return ordered counts, selected channel, sample count, and counts at 0 and 255 from the ungrouped histogram. |
| `extract_page` | Required `page_index` 0–31 on TIFF, GIF or WebP | `page_index=1` selects the second page or composited frame with one native page read and writes PNG. Return the source page index and count. |
| `make_image_pyramid` | `input_path`, `output_directory`, optional page and opaque `background` with explicit value required on alpha input | Fixed Deep Zoom directory layout, sRGB JPEG Q 85, tile size 256, overlap 1, depth one pixel. Use `dzsave`. Cap at 1024 tiles and return descriptor path, dimensions, tile size, overlap, tile count, and sorted per-level counts. Include the `.dzi` descriptor and tiles in the result directory. |
| `split_channels` | `input_path`, `output_directory`, optional page, `channels` list of 1–4 unique entries from `luma,red,green,blue,alpha` | `channels=["red","alpha"]` calls `extract_band` for each. Write single-band PNG files named for the channels. Return the ordered channel-to-file mapping. Reject a missing channel. |
| `make_mask` | Required `threshold` 0–255 | `threshold=75` uses libvips `colourspace b-w` and `relational_const moreeq`. Use sRGB luminance, ignore alpha, and output an 8-bit grayscale PNG with samples 0 or 255. |
| `make_tiled_tiff` | `tile_size=128\|256` default 128, `compression=deflate`, `pyramid=false` | `tile_size=128,pyramid=true` uses `tiffsave --tile --compression deflate --pyramid --subifd`. Return tile dimensions, compression and number of levels including the base. |

## Operation family disposition

Use the API sections plus the installed `vips -l` operation tree to group the public surface.

| Family | Covered or deferred |
| --- | --- |
| Basic, memory, errors, initialization and generation | Internal resource management and error mapping. Defer caller control of caches, threads, sources, targets and pixel generators. |
| Header and metadata | `get_info` uses fixed fields. `strip_icc` removes one profile. Defer general metadata extraction and editing. |
| Foreign loading and saving | Use the five loader formats above, four output codecs and Deep Zoom. Defer further codecs, buffer/source variants, raw input and automatic delegate fallback. |
| Conversion, image geometry and mosaicing | Cover rotation, flip, crop, padding, alpha and fixed joins. Defer arbitrary affine maps, perspective transforms, seamless stitching and general blend modes. |
| Resample | Cover scale, fit and crop-to-fill using `resize` and `thumbnail`. Defer caller-selected kernels and stretching. |
| Colour | Cover ICC, sRGB, grayscale and alpha used in the catalog. Defer generic color models, rendering intent fields and arbitrary profile files. |
| Arithmetic, relational and complex | Use `linear`, `gamma` and `relational_const` in fixed workflows. Defer arbitrary formulas, two-image arithmetic and complex transforms. |
| Convolution and morphology | Cover named sharpen, Gaussian and median presets. Defer arbitrary kernels, edge detection and generalized morphology. |
| Histogram and lookup | Cover measured histograms. Defer equalization, custom LUTs and joint histograms. |
| Creation and drawing | Use internal constants and canvas backgrounds. Defer text, arbitrary primitives and procedural images. |
| Fourier | Defer frequency transforms and filters. The catalog has no workflow that needs them. |

## Reproduce the native observations

Run these commands in the temporary directory inside the image in [Build and sources](#build-and-sources). The fixtures use synthetic pixels and metadata. The results describe decoded outputs from the tested image. Dimensions, counts and alpha samples are exact unless stated. Pixel tolerances apply to the listed coordinates on these fixtures. Encoded byte equality is outside the contract.

### Create the fixtures

```sh
python - <<'PY'
from pathlib import Path

pixels = bytearray()
for y in range(160):
    for x in range(320):
        if 240 <= x < 300 and 30 <= y < 130:
            pixels.extend((240, 10, 10))
        else:
            pixels.extend((x // 2, 60, 90))
Path("rgb.ppm").write_bytes(b"P6\n320 160\n255\n" + pixels)
Path("edge-rgb.ppm").write_bytes(
    b"P6\n32 32\n255\n" + (bytes((255, 0, 0)) * 16 + bytes((0, 0, 255)) * 16) * 32
)
Path("edge-alpha.pgm").write_bytes(b"P5\n32 32\n255\n" + (bytes(16) + bytes((255,)) * 16) * 32)
Path("vector.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="8">'
    '<rect width="16" height="8" fill="red"/></svg>'
)
body = b"1 0 0 rg 0 0 16 8 re f\n"
objects = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 16 8] /Resources << >> /Contents 4 0 R >>",
    f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"endstream",
]
pdf = bytearray(b"%PDF-1.4\n")
offsets = []
for index, obj in enumerate(objects, 1):
    offsets.append(len(pdf))
    pdf.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
xref = len(pdf)
pdf.extend(b"xref\n0 5\n0000000000 65535 f \n")
for offset in offsets:
    pdf.extend(f"{offset:010d} 00000 n \n".encode())
pdf.extend(f"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
Path("page.pdf").write_bytes(pdf)
PY
vips pngsave rgb.ppm rgb.png
vips bandjoin_const rgb.png rgba.png 128
vips bandjoin 'edge-rgb.ppm edge-alpha.pgm' edge.png
vips jpegsave rgb.png rgb.jpg --Q 92
python - <<'PY'
from pathlib import Path
from struct import pack

jpeg = Path("rgb.jpg").read_bytes()
exif = b"Exif\0\0" + pack("<2sHIHHHIII", b"II", 42, 8, 1, 274, 3, 1, 6, 0)
Path("oriented.jpg").write_bytes(jpeg[:2] + b"\xff\xe1" + pack(">H", len(exif) + 2) + exif + jpeg[2:])
PY

shape() {
  for field in width height bands; do
    vipsheader -f "$field" "$1"
  done
}
```

### Geometry and inspection

Read the header with `shape oriented.jpg` and `vipsheader -f FIELD oriented.jpg`. The stored shape is 320 × 160 × 3. `orientation` is 6, `vips-loader` is `jpegload`, and `format` is `VIPS_FORMAT_UCHAR`. A single-page JPEG can omit `n-pages`. The adapter supplies the defaults for optional fields.

| Command | Observed result |
| --- | --- |
| `vips autorot oriented.jpg upright.png` | 160 × 320 × 3. `vipsheader -f orientation upright.png` returns 1. |
| `vips thumbnail oriented.jpg oriented-fit.png 80 --height 60` | 30 × 60 × 3. The native operation applies orientation during fit. |
| `vips resize rgb.png scale.png 0.75` and `vips resize rgb.png quarter.png 0.25` | 240 × 120 and 80 × 40. |
| `vips extract_area rgb.png odd.png 0 0 7 5` then `vips resize odd.png odd-scale.png 0.5` | 4 × 3. |
| `vips thumbnail rgb.jpg shrink.png 40 --height 40 --vips-cache-trace` | 40 × 20. The JPEG load trace has `shrink=4`. Adding `--linear` reports `shrink=1`. |
| `vipsthumbnail rgb.jpg --size=40x40 -o cli.png` | 40 × 20. |
| `vips thumbnail rgb.png none.png 64 --height 64 --crop none` | 64 × 32. `vips getpoint none.png 32 16` returns `81 60 90`. |
| `vips thumbnail rgb.png centre.png 64 --height 64 --crop centre` | 64 × 64. `vips getpoint centre.png 32 32` returns `80 60 90`. |
| `vips thumbnail rgb.png attention.png 64 --height 64 --crop attention` | 64 × 64. `vips getpoint attention.png 32 32` returns `233 13 15`. The crop contains the red patch at its center. |
| `vips thumbnail odd.png small.png 64 --height 64 --size down` | 7 × 5. |
| `vips thumbnail rgb.jpg no-up-fill.png 512 --height 512 --size down --crop centre` | 320 × 160. Reject this request at the adapter boundary because the fill requires enlargement. |
| `vips rot rgb.png turned.png d90` | 160 × 320. |
| `vips flip rgb.png flipped.png horizontal` | `vips getpoint flipped.png 0 0` returns `159 60 90`. |
| `vips extract_area rgb.png patch.png 240 30 60 100` | 60 × 100. `vips getpoint patch.png 0 0` returns `240 10 10`. |
| `vips embed none.png pad.png 0 16 64 64 --extend background --background '255 255 255'` | 64 × 64 × 3 with `255 255 255` at (0, 0). |
| `vips embed rgba.png alpha-pad.png 1 1 322 162 --extend background --background '0 0 0 0'` | `0 0 0 0` at (0, 0) and `0 60 90 128` at (1, 1). |
| `vips thumbnail edge.png edge-thumb.png 2 --height 2` | `0 0 255 13` at (0, 0) and `0 0 255 241` at (1, 0). The transparent red side contributes no red to the filtered edge. |

### Codecs and color

Use `vips getpoint FILE 0 0` unless a row gives a different position.

| Command | Observed result |
| --- | --- |
| `vips pngsave rgba.png default.png --compression 6 --bitdepth 8` | `0 60 90 128`. |
| `vips webpsave rgba.png lossless.webp --lossless` | `0 60 90 128`. |
| `vips webpsave rgba.png web.webp --Q 82` | `2 59 90 128`. Use RGB tolerance 8 from the source and exact alpha for this point. |
| `vips webpsave edge.png edge.webp --lossless` | `0 0 0 0` at (0, 0) and `0 0 255 255` at (31, 0). RGB under fully transparent pixels can change in native lossless mode. |
| `vips flatten rgba.png flat.png --background '255 255 255'` | `127 157 172`, within 1 per channel of the white matte calculation. |
| `vips jpegsave flat.png flat.jpg --Q 85 --subsample-mode on` | `128 157 173`. Use tolerance 5 per channel from the flat PNG at this point. |
| `vips jpegsave rgba.png implicit.jpg` | `1 30 44`. The native saver flattens to black when it gets alpha without an explicit matte. |
| `vips icc_transform rgba.png icc.png srgb --input-profile srgb --embedded` | `0 60 90 128`. `vipsheader -a icc.png` reports an ICC blob of 6,922 bytes. |
| `vips icc_transform rgba.png p3.png p3 --input-profile srgb` then `vips icc_transform p3.png from-p3.png srgb --embedded` | P3 gives `22 59 88 128`. The return to sRGB gives `0 60 91 128`. Use RGB tolerance 3 for this round trip and exact alpha. |
| `vips pngsave icc.png preserved.png`, `vips jpegsave icc.png profile.jpg --Q 85`, and `vips webpsave icc.png profile.webp --lossless` | Within the run, `vipsheader -f icc-profile-data` returns the same profile data for these outputs and the source. Use the flattened fixture for the public JPEG policy. |
| `vips pngsave icc.png stripped.png --strip` | `vipsheader -f icc-profile-data stripped.png` exits with a missing field. `vips subtract icc.png stripped.png delta.v`, `vips abs delta.v abs.v` and `vips max abs.v` give a maximum sample difference of 0. |
| `vips colourspace rgb.png gray.png b-w`, `vips bandjoin_const gray.png gray-alpha.png 128`, `vips colourspace gray-alpha.png gray-alpha-rgb.png srgb`, then `vips icc_transform gray-alpha-rgb.png gray-icc.png srgb --input-profile srgb --intent relative` | Gray is 90 at (300, 0). The last two outputs give `90 90 90 128` at that point. |

Also verified selective removal through the libvips API. Load `icc.png`, call `vips_copy`, call `vips_image_remove(copy, "icc-profile-data")`, and write the copy with `vips_image_write_to_file`. The remove call succeeds, the saved PNG has no ICC field, and the sample at (0, 0) is `0 60 90 128`.

### Composition, filters and measurements

| Command | Observed result |
| --- | --- |
| `vips arrayjoin 'pad.png pad.png pad.png' sheet.png --across 2 --shim 4 --background 255` | 132 × 132 × 3. The native operation has room for the empty fourth cell. Use a binding or generated simple scratch names for native image arrays. |
| `vips extract_area rgba.png logo.png 240 30 8 8`, `vips extract_band logo.png logo-rgb.v 0 --n 3`, `vips extract_band logo.png logo-alpha.v 3`, `vips linear logo-alpha.v half-alpha.v 0.5 0 --uchar`, `vips bandjoin 'logo-rgb.v half-alpha.v' half-logo.png`, then `vips composite2 rgb.png half-logo.png overlay.png over --x 2 --y 2` | At (2, 2), `60 47 69 255`. Use RGB tolerance 1 from `61 47 69` and exact alpha at this point. |
| `vips embed patch.png border.png 4 4 68 108 --extend background --background '255 255 255'` then `vips find_trim border.png --threshold 10 --background '255 255 255'` | Four output values in order, `4 4 60 100`. |
| `vips black zero.v 8 8`, `vips linear zero.v gray.v 1 64 --uchar`, `vips gamma gray.v gamma.v --exponent 1.25`, then `vips linear gamma.v tone.png 1.05 4 --uchar` | Tone value 92 at (0, 0), from source value 64. |
| `vips sharpen rgb.png sharp.png --sigma 0.8` | `104 46 76` at (239, 80). |
| `vips rank rgb.png median.png 3 3 4` and `vips gaussblur rgb.png blur.png 0.8` | At (240, 30), median gives `120 60 90` and blur gives `190 31 43`. |
| `vips hist_find gray.v hist.v` | 256 × 1 × 1. Bin 64 contains 64 samples. Public 16-bin grouping puts all samples in bin 4. |
| `vips extract_band rgba.png red.png 0` and `vips extract_band rgba.png alpha.png 3` | One band per output. At (240, 30), red is 240 and alpha is 128. |
| `vips colourspace rgb.png luma.v b-w` then `vips relational_const luma.v positive.png moreeq 75` | Luminance is 90 at (300, 0) and the mask is 255. With threshold 100 the mask is 0 there. |

### Pages and pyramids

```sh
vips embed patch.png red-frame.png 0 0 320 160 --extend copy
vips join rgb.png red-frame.png stack.v vertical
vips tiffsave stack.v pages.tif --page-height 160
vips gifsave stack.v pages.gif --page-height 160
vips webpsave stack.v pages.webp --page-height 160 --lossless
for ext in tif gif webp; do
  vipsheader -f n-pages "pages.$ext"
  shape "pages.$ext"
  vips copy "pages.$ext[page=1,n=1]" "page-$ext.png"
  shape "page-$ext.png"
  vips getpoint "page-$ext.png" 0 0
done
```

All three formats report `n-pages=2`. The default read and the selected read both give a 320 × 160 image. The selected TIFF sample is `240 10 10`. GIF and WebP return `240 10 10 255`. Allow RGB tolerance 5 for GIF's palette and require exact alpha on this fixture. Decode one page at a time and release it before processing another file.

```sh
vips tiffsave rgb.png tiled.tif --tile --tile-width 128 --tile-height 128 \
  --compression deflate --pyramid --subifd
vipsheader -f n-subifds tiled.tif
shape 'tiled.tif[subifd=0]'
vips thumbnail tiled.tif tiff-thumb.png 40 --height 40 --vips-info
vips tiffsave rgb.png tiled-ifd.tif --tile --pyramid --compression deflate
vips thumbnail tiled-ifd.tif tiff-ifd-thumb.png 40 --height 40 --vips-info
vips tiffsave icc.png alpha-tiled.tif --tile --tile-width 256 --tile-height 256 --compression deflate
shape alpha-tiled.tif
vips getpoint alpha-tiled.tif 0 0
test "$(vipsheader -f icc-profile-data alpha-tiled.tif)" = "$(vipsheader -f icc-profile-data icc.png)"

python - <<'PY'
from pathlib import Path
from struct import unpack_from

data = Path("tiled.tif").read_bytes()
order = "<" if data[:2] == b"II" else ">"
offset, = unpack_from(order + "I", data, 4)
count, = unpack_from(order + "H", data, offset)
tags = {}
for index in range(count):
    start = offset + 2 + index * 12
    tag, kind, items = unpack_from(order + "HHI", data, start)
    if items == 1 and kind in (3, 4):
        tags[tag], = unpack_from(order + ("H" if kind == 3 else "I"), data, start + 8)
assert (tags[259], tags[322], tags[323]) == (8, 128, 128)
PY
```

The 128-pixel TIFF has compression tag 8 (Deflate) and tile tags 128 × 128. It reports two SubIFDs, for three levels including the base. The first SubIFD is 160 × 80 × 3. Its 40 × 20 thumbnail reports load factor 1 and a pre-shrunk size of 80 × 40. The separate top-level IFD pyramid also reports 80 × 40, with load factor 2. The load factor alone does not describe the reduction from the base image. Support SubIFDs for pyramid output and count only selectable source pages when enforcing the page limit. The single-level 256-pixel TIFF retains 320 × 160 × 4, the sample `0 60 90 128`, and the embedded profile.

```sh
vips dzsave rgb.png zoom --layout dz --tile-size 256 --overlap 1 \
  --depth onepixel --suffix '.jpg[Q=85,strip]'
python - <<'PY'
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

descriptor = ElementTree.parse("zoom.dzi").getroot()
assert descriptor.attrib == {"Format": "jpg", "Overlap": "1", "TileSize": "256"}
assert descriptor[0].attrib == {"Height": "160", "Width": "320"}
counts = Counter(int(path.parent.name) for path in Path("zoom_files").glob("*/*.jpg"))
assert counts == {level: 1 if level < 9 else 2 for level in range(10)}
PY
shape zoom_files/9/1_0.jpg
```

The Deep Zoom fixture produces one descriptor and 11 JPEG tiles. The right tile at level 9 is 65 × 160 × 3. The extra pixel is the overlap. Normalize source colors to sRGB before saving tiles because the fixed tile saver strips profiles.

The adapter writes a private ZIP through `dzsave_target` and checks its member names against the expected tile layout. It publishes the descriptor as `image.dzi` and the tiles under `image_files/`. With libvips 8.14.1, returning a write error when the ZIP exceeds its byte limit can stall the native writer. The adapter discards further writes after the limit. When the writer returns, the adapter reports `invalid_input` and deletes the staged output. The worker deadline also applies to this operation.

### Optional delegates and unsupported operations

`vips -l` lists 374 lines in this image. It includes `pdfload`, `svgload`, `heifload`, `magickload`, `jxlload` and `openslideload`. Use this inventory to select probes. A registered operation does not establish support for every subtype.

| Probe | Observed result and disposition |
| --- | --- |
| `vips pdfload page.pdf pdf.png` | Poppler renders 16 × 8 × 4. Pixel (0, 0) is `255 0 0 255`. Defer document rendering until page and rendering limits have their own tests. |
| `vips svgload vector.svg vector.png` | librsvg renders 16 × 8 × 4. Defer vector rendering and external resource handling. |
| `vips heifsave rgb.png optional.avif --compression av1` then `vips heifload optional.avif avif.png` | A 320 × 160 × 3 image decodes. The loader warns that it ignores the NCLX profile. Defer the HEIF family until color and codec variants are tested. |
| `vips magickload rgb.ppm magick.png` | ImageMagick loads this 320 × 160 × 3 PPM. Defer the generic delegate because it does not give the adapter a finite set of tested codecs. |
| `vips -l` entries for JPEG XL and OpenSlide | Registered. Defer both until decoded fixtures and resource limits are available. |

The following commands each exit with status 1 in the image.

| Command | Diagnostic or result |
| --- | --- |
| `vips resize rgb.png reject.png 0.5 --fit=cover` | Unknown option `--fit=cover`. Use a calculated scale or `thumbnail`. |
| `vips header rgb.png` | Unknown action `header`. Use `vipsheader`. |
| `vips median rgb.png reject.png 3` | Unknown action `median`. Use `rank 3 3 4`. |
| `vips tiffsave rgb.png reject.tif --tile --tile-width 127` | Tile size is not a multiple of 16. Expose only 128 and 256. |
| `vips copy 'pages.tif[page=2,n=1]' reject.png` | TIFF does not contain page 2. |
| `vips pngsave rgb.png reject.png --keep=icc` | Unknown option `--keep=icc`. The tested saver supports `--strip`. |
| `vips copy rgb.png reject.pdf` and `vips copy rgb.png reject.xyzzy` | Saver reports that the target format is unknown. |
