---
gist: "Read me when: choosing a live vips_mcp tool, checking its arguments and output, or migrating an older request."
---

# Tool reference

For setup and a batch recipe, see the [README](../README.md). Each example below gives one MCP tool name and its JSON arguments. Use synthetic files beneath your configured roots.

## Shared inputs and limits

- Call `list_roots` with no arguments to see available local directories. Relative paths start at your home directory unless the host sets `VIPS_MCP_INPUT_ROOT` or `VIPS_MCP_OUTPUT_ROOT`. Set `input_root` or `output_root` to select a narrower base for one call. Absolute paths must also stay within the selected roots. These limits apply to all tiles, overlays and generated outputs.
- `include_hidden`, `allow_hydration` and `allow_appdata_write` default to `false`. See the [README](../README.md) for the local storage policy.
- Supply `input_path` and, for image exports, `output_file`. The batch recipe, contact sheet, pyramid, and channel export have their own path fields. Each path can use up to 512 UTF-8 bytes. The server rejects parent traversal, URI schemes, native filename options, and links that escape a root.
- Use `page_index` from 0 to 31, with default 0, for tools that take `input_path`. `extract_page` requires an explicit index. The server selects one page from TIFF, GIF, or WebP. The contact sheet and recipe use the first page. Geometry uses the displayed orientation.
- General inputs include JPEG, PNG, WebP, classic TIFF, GIF, unprofiled BMP and binary PGM and PPM. Check `vips.capabilities` for decoder results. For HEIC, check [decoder support](#decoder-evidence) before using `get_info`, `verify_decode`, `thumbnail` or `review_images`. Transforms use 8-bit grayscale or RGB, with optional alpha. Inspection can report other layouts in supported formats. Each input is limited to 64 MiB, 16,384 pixels per axis and 40 million pixels per selected page. The 32-page source limit has one exception for [GIF inspection](#get_info).
- Use integer pixel dimensions from 1 to 8192 for general size fields. Single-image outputs are limited to 8192 pixels per axis and 40 million pixels. Each job is limited to 512 MiB of scratch space and 256 MiB of published outputs, with at most 128 MiB per output image. The server allows two active jobs, with up to 30 seconds per file and 120 seconds per job.
- A background is `"black"`, `"white"`, or an RGB array of three integers from 0 to 255. `pad_image` also accepts `"transparent"`. The server validates types and rejects unknown fields.
- Transform outputs use `.png` unless the tool specifies another format. Output metadata can change. See the [backend notes](backend-notes.md#shared-adapter-contract) for codec settings, color behavior, and resource budgets.

## Results, errors, and batch paths

A successful file export returns `status: "ok"`, `output_file`, `mime_type`, `width`, `height`, `bands`, `has_alpha`, and `icc_present`. Resolve relative file names against their configured roots. The server stages each output before publication and checks for existing destinations. Directory exports publish all their files as one unit. They require filesystem support for atomic directory publication.

When a tool takes `input_path`, you can use `*` and `?` in its last path component. The server scans one directory and handles matches in lexicographic path order. For a glob, `output_file` or `output_directory` is the parent directory for results. The server uses each source stem for the new filename or child directory. Image exports use the format's first extension, such as `.jpg` or `.tif`. The server creates missing output directories during publication. A glob with no matches returns an error. Batches allow 32 files, 160 million total selected input pixels, and up to 4096 entries in the directory scan.

A batch returns `results` with one entry per matched input, including its `input_path`. The top-level status is `ok` if all entries succeed and `partial` if any entry fails. Check each result before using the outputs. A request that fails before processing returns `status: "error"` with a `code` and `message`. Per-file failures use the same fields.

| Code | Meaning |
| --- | --- |
| `hydration_required` | The exact input is available online only. Set `allow_hydration` to read it within the download limit. |
| `hydration_limit` | The requested online files exceed the download limit. |
| `invalid_input` | An argument, path, size, or page selection failed validation. A resource limit can also cause this error. |
| `unsupported_capability` | The method, media format, pixel layout, or required backend feature is unavailable. |
| `permission_denied` | Publication preflight found a permission or read-only filesystem error. |
| `conflict` | An output already exists or multiple inputs would produce the same destination. |
| `native_failure` | Image processing or file access failed, the job reached its deadline, or the server is at its active job limit. |

## Decoder evidence

- MCP-21. Call `capabilities` with no arguments. Check each synthetic pixel decode.
  A loader alone does not prove HEVC support. The requirements now include
  `pillow-heif==1.9.0`. The server now defaults to
  `VIPS_MCP_HEIF_FALLBACK=pillow-heif` when the package is installed.
  Set `VIPS_MCP_HEIF_FALLBACK=off` and restart to use only the native libvips
  decoder for inputs. HEIC export and output verification still need the
  package. Check `heic_fallback.decoded` separately from `formats.heic`.
  `get_info`, `verify_decode`, `thumbnail`, conversion and review use the
  oriented primary image only. Check `source_depth` and `lossy_intermediate`.
  Auxiliary images are excluded.
- MCP-22. Use a final-component pattern such as `inbox/0/*` with
  `thumbnail`. Both `out` and `out/` name a batch destination. Contact sheets
  require explicit paths. Separate path syntax from literal device filenames.
- MCP-24. Call `verify_decode` with `input_path` and optional `page_index`.
  Check `preservation_ok` and all warnings. Status alone does not establish
  full decode. A selected frame does not verify the other frames. ICC checks
  cover profile headers. They do not certify color accuracy. A missing final
  JPEG marker triggers review even if a decoder succeeds.
  For display only, `recover_preview` accepts JPEG, `width` up to 1024,
  a new PNG `output_file`, and explicit `acknowledge_partial=true`.
  Always retain the PARTIAL_PREVIEW_ONLY warning with the source ID.

## Inspect and transform

### `get_info`

Use this when you need dimensions, orientation, or page count before editing. Returns `mime_type`, displayed `width` and `height`, `stored_width`, `stored_height`, `bands`, `has_alpha`, `icc_present`, `orientation` (1–8), `page_index`, `page_count`, `pixel_format`, `interpretation`, and `capability_notices`. An image may inspect successfully with an `unsupported_pixel_layout` notice and still fail a transform.

For a GIF with more than 32 frames, leave `page_index` at zero. The result
includes the frame count in `page_count` and the notice `gif_inspection_only`.
The count comes from libvips with one frame selected. It does not establish that
every frame decodes. Other page selections, verification and exports still
reject these GIFs.

```json
{"name":"get_info","arguments":{"input_path":"photos/z.png"}}
```

For both an exact path and a glob, each authorized result includes the native
`input_root` and the relative `input_path` with forward slashes. Join them once.
Use the same pair to match results from `review_images`.

### `review_images`

When a GIF exceeds 32 frames and passes the other inspection checks, its
row reports `invalid_input` and retains `source.page_count` and the
`gif_inspection_only` notice in `source.capability_notices`. No thumbnail
is written for that row. Review can continue with the other inputs.

The first accepted HEIC file triggers one synthetic decoder check per call.
Denied inputs never trigger a check. If the worker fails, each eligible HEIC
row reports `native_failure` and `heic_decoder` stays null. Other formats
can still succeed. A new call can try again.

The server reuses a completed check for the rest of the call.
`heic_decoder` reports `native`,
`fallback_configured`, `fallback_decoded` and `selected`. The server prefers
the configured `pillow-heif` decoder, then native `libvips`. If neither
passes, `selected` is null.
Use `source_sha256` to identify the HEIC bytes read for each processed row.
Deferred rows and errors before decoding can lack a digest.
Check `reason` for `decoder_unavailable`,
`unsupported_profile`, `corrupt_source` or `decode_failed` (cause uncertain).
A prior preview requires a separate host check of the occurrence and both
digests. Never use one to bypass a denial or limit.

Supply 1–32 exact paths in review order. They can come from different folders.
Use a separate output directory for each manifest. Do not use globs.
The default `dry_run=true` checks paths, source sizes, output conflicts and
thumbnail geometry without publishing. It can read source data. Set
`dry_run=false` to write PNGs. The server checks each destination again and
never replaces a file. A preview cannot guarantee that an encode or write will succeed.

```json
{"name":"review_images","arguments":{"input_paths":["trip/z.jpg","other/z.jpg","trip/z.jpg"],"output_directory":"review","width":320}}
```

- The server fits the oriented first page inside a square without enlargement.
  `width` defaults to 256 and accepts 1–1024 pixels. For each success,
  `source` gives the original image properties. The outer dimensions describe
  the PNG. Resolve `output_file` against the response's `output_root`.
- Use the zero-based `index` to identify each occurrence. Repeats count again.
  The first two names are `review-0001.png` and `review-0002.png`.
  Check each row for errors. A policy refusal omits the denied path.
- Each call accepts up to `max_input_pixels` (default 160 million) and
  `max_input_bytes` (default 268435456). You can reduce either limit.
  A single source larger than either limit returns an error in place.
  `reserved_input_bytes` includes snapshots for header checks, even when
  the image cannot fit in the remaining pixel budget. `input_pixels`
  counts admitted pages. The shared job and output limits still apply.
- A partial response can include deferred rows. When `next_index` is an
  integer, repeat the same request with `start_index` set to that value.
  Replace the results from that index onward. Stop when `next_index` is null.
  Start the write pass at index zero after a preview.
- For a contact sheet, pass the successful PNGs in order with `order="given"`.
  Use a null slot for each failed occurrence. Keep the sheet's 40 million
  input pixel limit.

### `resize_image`

Use this when you need a percentage resize or a fit inside a box. Supply exactly one of `scale_percent` (1–400) or `fit` with `width` and `height`. Fit preserves aspect ratio and defaults `allow_upscale` to `false` inside the `fit` object. Dimensions round to the nearest pixel, with halves rounded up and a minimum of one pixel. Returns PNG. An output beyond the shared size limit fails.

```json
{"name":"resize_image","arguments":{"input_path":"photos/z.png","output_file":"web/z-75.png","scale_percent":75}}
```

### `thumbnail`

Use this when you need a small preview or an exact crop-to-fill box. Supply `width`. `height` defaults to the same value. `mode` defaults to `fit`, which fits inside the box. Choose `fill` for exact dimensions, with `crop` set to `centre` (default for fill) or `attention`. `allow_upscale` defaults to `false`. Fill fails if the image needs enlargement and you have not enabled it. The server can use shrink-on-load for eligible JPEG and PNG inputs. Returns PNG.

```json
{"name":"thumbnail","arguments":{"input_path":"photos/z.png","output_file":"thumbs/z.png","width":120,"mode":"fill","crop":"attention"}}
```

### `list_image_formats`

Call with `{}` to see tested `inputs`, `outputs`, `profiles` and `limits`.
Check `profiles.preserve.outputs` or `profiles.use_srgb.outputs` before
conversion. Each profile also lists its tested `webp_modes`.
The `formats` entries give output extensions, MIME types, alpha rules
and availability. A failed encode or read-back removes the format from
the affected profile. A codec that fails both profiles reports
`round_trip_unavailable`. `capabilities.conversions` gives the same
conversion choices. A synthetic check cannot validate each source file.

### `convert_image`

Use `webp_mode="lossless_checked"` with `output_format="webp"` and
`profile="preserve"` for upright, single-image, unprofiled 8-bit JPEG, PNG,
GIF or simple strip TIFF input. This mode is specific to `convert_image`.
The worker strips metadata, decodes the staged result and compares every
RGB and alpha sample, including RGB at zero alpha. Gray expands to equal
RGB channels. Missing alpha counts as opaque. A mismatch prevents publication.
Success returns `pixels_verified=true`, `full_decode=true` and
`metadata_policy="sidecar_required"`. The conversion does not write the sidecar.

Keep the original and a verified source metadata record. Count both the
WebP and the record when comparing sizes. `profile="preserve"` selects a
color policy. It does not copy embedded tags. A pixel match, a verified
record or a successful copy of selected XMP fields cannot establish that
the WebP contains the source metadata. Treat it as a derivative. Before
considering a replacement, a separate workflow must read the required
embedded metadata back from the final WebP, compare it with the source
and recheck the decoded pixels. Missing or unverifiable fields block replacement.

For JPEG alone, `webp_mode="photo"` uses lossy WebP quality 92 at the
original size. The same input restrictions apply. Both new modes send
only decoded samples to the Pillow WebP encoder to avoid synthetic EXIF.
Photo mode checks the decoded layout and returns `lossy=true` and
`pixels_verified=false`. Use `compare_renderings` for sampled differences.
Inspect fine detail and compare total bytes with the original JPEG.
For JPEG input in either mode, first verify the separate JPEG marker record.
Do not use motion photos, multi-picture files or JPEGs with extra data.

Set `output_format` to `jpeg`, `png`, `webp`, `tiff` or `heic` and use the matching extension. TIFF produces a lossless tiled Deflate copy with a `.tif` or `.tiff` extension. Use `make_tiled_tiff` for pyramid settings. JPEG uses quality 85. PNG uses 8-bit lossless output. WebP defaults to lossy quality 82 and accepts `webp_mode: "lossless"` or `"lossy"`. `profile` defaults to `preserve` and also accepts `use_srgb`. Supply an opaque `background` when exporting an alpha image to JPEG or HEIC. The server rejects `background` with PNG, WebP or TIFF and `webp_mode` with other formats. WebP can change RGB values under fully transparent pixels.

```json
{"name":"convert_image","arguments":{"input_path":"assets/logo.png","output_file":"web/logo.jpg","output_format":"jpeg","background":"white"}}
```

HEIC uses `.heic`, HEVC quality 80 and one opaque 8-bit RGB image.
The worker checks the HEIC brand, fully decodes the staged image and
compares its dimensions, channel layout, bit depth and ICC profile before
publication. Check `compression`, `full_decode` and `lossy` on the result.
The encoder receives no source EXIF, XMP or auxiliary images. Keep the
original for those fields and all additional frames. Use `use_srgb` for
profiled grayscale. HEIC input supports only the 8-bit primary image at
`page_index=0`. Check `primary_only`, `decoder` and `source_sha256`.

```json
{"name":"convert_image","arguments":{"input_path":"photos/*.heic","output_file":"copies/","output_format":"jpeg","profile":"use_srgb","background":"white"}}
```

### `rotate_image`

Use this when you need to orient a sideways photo. `rotation` defaults to `auto`, which applies stored orientation. Integers `90`, `180`, and `270` apply a clockwise turn after orientation. Returns PNG. Other angles fail.

```json
{"name":"rotate_image","arguments":{"input_path":"scans/page.png","output_file":"edited/upright.png","rotation":90}}
```

### `flip_image`

Use this when you need to mirror a scan. Supply `direction` as `horizontal` or `vertical`. Returns PNG. A missing direction or another value fails.

```json
{"name":"flip_image","arguments":{"input_path":"scans/page.png","output_file":"edited/mirror.png","direction":"horizontal"}}
```

### `preflight_publish`

Call `capabilities` for `output_extensions`. MCP-29 crops and contact sheets
require PNG (`.png`). Test one destination before reading a large source.

```json
{"name":"preflight_publish","arguments":{"operation":"crop_image","output_file":"edited/crop.png"}}
```

Use `crop_image` or `create_contact_sheet` for `operation`. The parent directory
must exist. The server checks for a conflict and tests publication with temporary
names in that directory. It removes its probes and leaves the requested path
untouched. A successful result includes `publishable: true` and `extension: ".png"`.
It cannot reserve the name, predict a lock, or guarantee enough free space.

### `crop_image`

Use this when you know the rectangle to extract. Supply zero-based `left` and `top` (0–16,383), plus `width` and `height`. Coordinates refer to the oriented image. Returns PNG. The rectangle must fit within the source and the output limits.

```json
{"name":"crop_image","arguments":{"input_path":"photos/z.png","output_file":"edited/crop.png","left":16,"top":8,"width":128,"height":96}}
```

### `pad_image`

Use this when you need a fixed canvas with the image centered. Supply `width` and `height`. `allow_upscale` defaults to `false` and `background` defaults to `white`. Returns PNG at the canvas dimensions, with any odd extra pixel on the right or bottom. `transparent` adds alpha when needed. An opaque background fills the padding and preserves foreground alpha. A colored background with an embedded grayscale profile can fail with `unsupported_capability`.

```json
{"name":"pad_image","arguments":{"input_path":"photos/z.png","output_file":"edited/canvas.png","width":320,"height":320,"background":"transparent"}}
```

### `prepare_image_batch`

Use this when you need to apply one recipe to a directory. Supply `input_directory`, `output_directory`, and `recipe`. Use `.` for either configured root. The server scans that directory without recursing, tries supported images in path order, and uses each source stem plus the output extension. The recipe requires `output_format` and accepts the conversion options above and at most one of `scale_percent` or `fit`. If you omit sizing, it keeps the oriented dimensions. `dry_run` defaults to `false`. Set it to `true` to validate and preview paths and dimensions without writing or encoding outputs. The response includes `dry_run` and the planned path for each file. Duplicate destination names fail the request before processing. Individual file errors give a `partial` result. A known image extension with an invalid signature also gets an error row.

```json
{"name":"prepare_image_batch","arguments":{"input_directory":"photos","output_directory":"web","dry_run":true,"recipe":{"scale_percent":75,"output_format":"jpeg"}}}
```

### `convert_color_profile`

Use this when you need a PNG with predictable sRGB color. `profile` defaults to `use_srgb`, which transforms compatible embedded RGB profiles, assumes sRGB for untagged RGB, and converts untagged grayscale to RGB. `preserve` keeps a compatible embedded profile and leaves untagged input untagged. Alpha is retained. Incompatible profiles fail. Embedded grayscale profiles are unsupported in `use_srgb` mode.

```json
{"name":"convert_color_profile","arguments":{"input_path":"photos/z.png","output_file":"edited/srgb.png"}}
```

### `strip_icc`

Use this when the next system requires an untagged image. Returns PNG without the ICC profile. The tool removes the profile without a color conversion. If the receiving system assumes sRGB, convert to sRGB first when needed. The shared pixel-layout limits apply.

```json
{"name":"strip_icc","arguments":{"input_path":"photos/z.png","output_file":"edited/untagged.png"}}
```

## Compose and filter

### `create_contact_sheet`

For an ordered selection, keep one slot per occurrence. Use `null` for a retired
slot. The server fills that tile with black without opening a source. Optional
`tile_ids` draw unique numbers from 1 to 99999 at the top left. Supply a null
ID only for a null input. IDs require tiles at least 48 pixels wide. Labels and
redactions both require `order: "given"`. Choose PNG thumbnails for HEIC after
checking decoder support. Direct HEIC input is unsupported for contact sheets.

```json
{"name":"create_contact_sheet","arguments":{"input_paths":["z.png",null,"a.png"],"order":"given","tile_ids":[12,null,3],"columns":2,"output_file":"selection.png"}}
```


Use this when you need to review images in one grid. Supply 1–32 explicit `input_paths` and a PNG `output_file`. First pages go in lexicographic path order by default. Set `order` to `given` to keep occurrence order. Tiles fit without enlargement on an opaque sRGB sheet. `columns` defaults to 4 (1–8), `tile_width` and `tile_height` to 256 (16–1024), `spacing` to 4 (0–32), and `background` to `white`. The combined input limit is 40 million pixels. A grid beyond the shared output limits fails.

```json
{"name":"create_contact_sheet","arguments":{"input_paths":["photos/a.jpg","photos/z.png"],"output_file":"review/sheet.png","columns":2}}
```

### `compose_overlay`

Use this when you need to place a logo on an image. Supply `overlay_path` for a PNG with alpha. `anchor` defaults to `se` and also accepts `nw`, `ne`, `sw`, or `centre`. `inset` defaults to 0 (0–256 pixels) and must be 0 at the center. `opacity_percent` defaults to 100 (0–100). Returns an sRGB PNG. The logo may use up to 2048 pixels per axis and must fit at the anchor. The combined decoded pixel limit is 40 million.

```json
{"name":"compose_overlay","arguments":{"input_path":"photos/z.png","overlay_path":"assets/logo.png","output_file":"edited/branded.png","anchor":"se","inset":8,"opacity_percent":70}}
```

### `flatten_alpha`

Use this when you need an opaque preview of a transparent image. Supply a `background`. Returns opaque PNG. An input that is already opaque stays opaque. A colored background with an embedded grayscale profile can fail with `unsupported_capability` when flattening alpha.

```json
{"name":"flatten_alpha","arguments":{"input_path":"assets/logo.png","output_file":"edited/logo-flat.png","background":"white"}}
```

### `trim_border`

Use this when you need to remove a uniform scanner margin. `background` defaults to `white`, `threshold` to 10 (0–64), and `min_width` and `min_height` to 1. Returns PNG and a `rectangle` with `left`, `top`, `width`, and `height` in oriented coordinates. The tool rejects inputs with alpha and trims that leave an empty image or one smaller than the requested minimum.

```json
{"name":"trim_border","arguments":{"input_path":"scans/page.png","output_file":"edited/trim.png","min_width":32,"min_height":32}}
```

### `adjust_tone`

Use this when you need to lighten an underexposed scan. The only `preset` is the default `scan_lighten`. It applies gamma 1.25, then a gain of 1.05 and an offset of 4. Returns PNG and retains alpha samples. Other presets fail.

```json
{"name":"adjust_tone","arguments":{"input_path":"scans/page.png","output_file":"edited/light.png"}}
```

### `sharpen_image`

Use this when you need mild sharpening for a soft image. The only `preset` is the default `mild`, with sigma 0.8. Returns PNG and retains alpha samples. Other presets fail.

```json
{"name":"sharpen_image","arguments":{"input_path":"photos/z.png","output_file":"edited/sharp.png"}}
```

### `denoise_image`

Use this when you need to reduce speckles. `preset` defaults to `median3`, a 3 × 3 median filter. `blur_mild` uses Gaussian sigma 0.8. Returns PNG and retains alpha samples. Other presets fail.

```json
{"name":"denoise_image","arguments":{"input_path":"scans/page.png","output_file":"edited/quiet.png","preset":"median3"}}
```

## Measure and export

### `image_histogram`

Use this when you need to check for clipping or compare exposure. `channel` defaults to `luma` and can be `red`, `green`, `blue`, or `alpha`. `bins` defaults to 16 and can be 16, 32, 64, or 256. Returns those two settings, `sample_count`, `counts` in ascending sample order, and exact endpoint counts `clipped_low` (0) and `clipped_high` (255). Missing channels fail. For RGB, luma uses sRGB conversion before measuring.

```json
{"name":"image_histogram","arguments":{"input_path":"photos/z.png","channel":"luma","bins":32}}
```

### `extract_page`

Use this when you need a specific TIFF page, GIF frame, or WebP frame. Supply a zero-based `page_index`. Returns PNG with `page_index` and `page_count`. Out-of-range indices fail. Other input formats are unsupported.

```json
{"name":"extract_page","arguments":{"input_path":"scans/pages.tif","output_file":"edited/page-2.png","page_index":1}}
```

### `make_image_pyramid`

Use this when you need a Deep Zoom export. Supply a new `output_directory`. The server writes `image.dzi` and `image_files/<level>/<column>_<row>.jpg` with fixed 256-pixel tiles, one-pixel overlap, and sRGB colors. The result includes `output_directory`, `descriptor`, `width`, `height`, `tile_size`, `overlap`, `tile_count`, and `levels` with per-level counts. `background` defaults to omitted and is required for an alpha source. Jobs over 1024 tiles fail.

```json
{"name":"make_image_pyramid","arguments":{"input_path":"photos/z.png","output_directory":"zoom/z"}}
```

### `split_channels`

Use this when you need individual grayscale channel files. Supply a new `output_directory` and 1–4 distinct `channels` from `luma`, `red`, `green`, `blue`, and `alpha`. Returns `output_directory` and a `channels` list in request order with each channel name and its PNG metadata and path. The server writes `<channel>.png` without ICC. A missing or repeated channel fails the request for that image.

```json
{"name":"split_channels","arguments":{"input_path":"photos/z.png","output_directory":"review/channels","channels":["red","luma"]}}
```

### `make_mask`

Use this when you need a binary mask from a scan. Supply `threshold` (0–255). Returns a single-band PNG without ICC. The server converts to sRGB luminance. Samples at or above the threshold become 255, and lower samples become 0. An unsupported color profile can prevent conversion.

```json
{"name":"make_mask","arguments":{"input_path":"scans/page.png","output_file":"edited/mask.png","threshold":160}}
```

### `make_tiled_tiff`

Use this when you need a tiled TIFF. Use `.tif` or `.tiff`. `tile_size` defaults to 128 and also accepts 256. `compression` accepts only its default, `deflate`. Set `pyramid` to `true` for SubIFD levels. Its default is `false`. Returns TIFF metadata plus `tile_width`, `tile_height`, `compression`, and `levels` including the base. Check that your TIFF reader supports SubIFDs before requesting a pyramid.

```json
{"name":"make_tiled_tiff","arguments":{"input_path":"scans/page.png","output_file":"edited/tiled.tif","pyramid":true}}
```

## Migrate older requests

| Older request | Typed alternative |
| --- | --- |
| `vips_passthrough` or `extra_args` | The passthrough method is retired and returns `unsupported_capability`. The `extra_args` field returns `invalid_input`. Use a named method with typed fields. If you need another workflow, see [how to report it](../README.md#report-a-missing-use-case). |
| Resize with top-level `width`, `height`, or `fit_mode` | Use `scale_percent` or a `fit` box for resize. For crop-to-fill, use `thumbnail` with `mode: "fill"`. For a fixed canvas, use `pad_image`. |
| Thumbnail with `fit_mode` or width-only aspect sizing | Use `mode: "fit"` or `"fill"`. A width alone selects a square box. For an aspect-preserving resize to a known width, compute a fit box from the dimensions returned by `get_info`. |
| Rotate with `degrees` or flip with `direction: "both"` | Use the `rotation` enum. A 180-degree turn has the same geometry as flipping on both axes. |
| Omit `output_file` or request arbitrary output formats | Supply a destination for exports. Use `convert_image` for JPEG, PNG, WebP, TIFF or HEIC. Use `make_tiled_tiff` for pyramids. Use `get_info` to inspect without exporting. |
| Convert or resize a folder with repeated calls | Use `prepare_image_batch` to preview or apply one recipe. Use a bounded input glob for other tools with `input_path`. |

## Archive variants

Use `capabilities` for actual BMP, binary PGM/PPM and HEIC decoder results.
BMP uses the Pillow BMP reader inside the worker. It accepts unprofiled
images. The worker passes bounded pixels to libvips. For a grayscale JPEG
with a compatible embedded profile, thumbnails and sheets convert to sRGB.
A sheet that exceeds its combined pixel budget reports `split_before_index`
in the selected order. Use `review_images` to keep positions on bad inputs.

Use `output_format="tiff"` for a lossless tiled Deflate derivative from
`convert_image` or `prepare_image_batch`. Use `make_tiled_tiff` for pyramid
settings. Check dimensions with `get_info` and compare metadata with
`file_metadata.read_metadata` on the result.

## Compare photo renderings

Call `compare_renderings` with the same ordered source IDs and local paths
as `file_metadata.compare_photo_metadata`. Check that both calls are
available in the current client. A server upgrade can require a restart
and a refresh of the client's tool list.

```json
{"pairs":[{"left":{"source_id":"a","path":"a.heic"},"right":{"source_id":"b","path":"b.jpg"}}]}
```

Keep the list fixed. Supply 1 to 512 pairs. Follow `next_offset` with
`offset` until null. A page has up to two pairs. Check each status and
all reasons. Join on `pair_id` and verify both SHA-256 values and sizes.
The metadata call supplies capture time, fractions and tag differences.
No output file is published. An assessment cannot authorize removal.

- The worker reads JPEG, HEIC primary images, opaque PNG and opaque
  single-image WebP by signature.
  It reports extension conflicts. HEIC capability checks run once per
  page after snapshot authorization. Check the actual decoder, source
  depth, display dimensions, orientation and profile digest on each side.
- Each input can have up to 64 MiB. Each decoded image must fit 40 million
  pixels and 16,384 pixels per axis. For larger JPEGs, the decoder can
  reduce by 2, 4 or 8 before assessment. Other oversized inputs fail.
  Check the decoder scale, decoded pixel count and sample dimensions.
- The worker compares the full display extent in 8-bit sRGB. It uses
  embedded profiles when present and assumes sRGB otherwise. Samples
  cover up to 1024 pixels per axis. The worker tests four rotations and
  scales both images to the smaller common grid. The rotation applies to
  the right image. Scale factors divide right dimensions by left dimensions.
  An aspect change or a better match on a tested center crop is a warning.
  Other crops and small edits can escape detection.
- Read mean absolute errors in RGB and luma levels, signed tone shift,
  peak channel error and mean local structural similarity (SSIM).
  The worst region is a zero-based cell on the reported grid of boxes
  up to eight samples per axis. A scaled score cannot verify fine detail.
  JPEG luma table fingerprints, mean quantization steps and chroma
  subsampling describe encoding. They cannot establish generation order.
  Original direction remains unknown even when one file is larger.
