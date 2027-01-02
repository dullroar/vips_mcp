"""Public input schemas and error codes for the image tools."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_PIXELS = 40_000_000
MAX_BATCH_PIXELS = 160_000_000
MAX_BATCH_FILES = 32
MAX_REVIEW_BYTES = 256 * 1024**2
PathValue = Annotated[str, Field(min_length=1, max_length=512)]
Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$", max_length=64)]
Axis = Annotated[int, Field(ge=1, le=8192)]
PageIndex = Annotated[int, Field(ge=0, le=31)]
Channel = Annotated[int, Field(ge=0, le=255)]
ChannelName = Literal["luma", "red", "green", "blue", "alpha"]
Background = Literal["black", "white"] | Annotated[list[Channel], Field(min_length=3, max_length=3)]
Profile = Literal["preserve", "use_srgb"]
ScalePercent = Annotated[int, Field(ge=1, le=400)]
Offset = Annotated[int, Field(ge=0, le=16_383)]


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

    def response(self) -> dict:
        return {"status": "error", "code": self.code, "message": str(self)}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ImageInput(StrictModel):
    input_path: PathValue
    page_index: PageIndex = 0


class ImageOutput(ImageInput):
    output_file: PathValue


class Fit(StrictModel):
    width: Axis
    height: Axis
    allow_upscale: bool = False


class ResizeOptions(StrictModel):
    scale_percent: ScalePercent | None = None
    fit: Fit | None = None

    @model_validator(mode="after")
    def check_size(self):
        if self.scale_percent is not None and self.fit is not None:
            raise ValueError("Choose scale_percent or fit.")
        return self


class Resize(ImageOutput, ResizeOptions):
    """Resize each dimension to a percentage of the original or fit inside a box."""

    @model_validator(mode="after")
    def require_size(self):
        if self.scale_percent is None and self.fit is None:
            raise ValueError("Supply scale_percent or fit.")
        return self


class Thumbnail(ImageOutput):
    """Make a fit or cropped thumbnail."""

    width: Axis
    height: Axis | None = None
    mode: Literal["fit", "fill"] = "fit"
    crop: Literal["centre", "attention"] | None = None
    allow_upscale: bool = False

    @model_validator(mode="after")
    def check_crop(self):
        if self.crop is not None and self.mode != "fill":
            raise ValueError("Choose a crop only for fill.")
        if self.mode == "fill" and self.width * (self.height or self.width) > MAX_PIXELS:
            raise ValueError("The fill box exceeds the pixel limit.")
        return self


class ConvertOptions(StrictModel):
    output_format: Literal["jpeg", "png", "webp", "tiff", "heic"]
    webp_mode: Literal["lossy", "lossless"] | None = None
    profile: Profile = "preserve"
    background: Background | None = None

    @model_validator(mode="after")
    def check_options(self):
        if self.webp_mode is not None and self.output_format != "webp":
            raise ValueError("Choose webp_mode only for WebP.")
        if self.background is not None and self.output_format not in {"jpeg", "heic"}:
            raise ValueError("Choose a background only for JPEG or HEIC.")
        return self


class Convert(ImageOutput, ConvertOptions):
    """Write JPEG, PNG, WebP, TIFF or HEIC. For a glob, name an output directory. See list_image_formats."""

    webp_mode: Literal["lossy", "lossless", "lossless_checked", "photo"] | None = None

    @model_validator(mode="after")
    def check_still(self):
        if self.webp_mode in {"lossless_checked", "photo"} and (self.profile != "preserve" or self.page_index):
            raise ValueError("Checked WebP requires an unchanged single image.")
        return self


class Rotate(ImageOutput):
    """Apply EXIF orientation, then an optional clockwise quarter turn."""

    rotation: Literal["auto", 90, 180, 270] = "auto"

    @field_validator("rotation", mode="before")
    @classmethod
    def check_rotation(cls, value):
        if type(value) not in {int, str}:
            raise ValueError("Use an integer angle or auto.")
        return value


class Flip(ImageOutput):
    """Mirror an oriented image horizontally or vertically."""

    direction: Literal["horizontal", "vertical"]


class Crop(ImageOutput):
    """Extract an oriented rectangle to PNG (.png only). Use preflight_publish first."""

    left: Offset
    top: Offset
    width: Axis
    height: Axis

    @model_validator(mode="after")
    def check_area(self):
        if self.width * self.height > MAX_PIXELS:
            raise ValueError("The crop exceeds the pixel limit.")
        return self


class Pad(ImageOutput, Fit):
    """Fit and center an image on a canvas."""

    background: Background | Literal["transparent"] = "white"

    @model_validator(mode="after")
    def check_area(self):
        if self.width * self.height > MAX_PIXELS:
            raise ValueError("The canvas exceeds the pixel limit.")
        return self


class BatchRecipe(ResizeOptions, ConvertOptions):
    pass


class PrepareBatch(StrictModel):
    """Preview or apply one resize and conversion recipe to a directory."""

    input_directory: PathValue
    output_directory: PathValue
    dry_run: bool = False
    recipe: BatchRecipe


class Photo(StrictModel):
    source_id: Annotated[str, Field(min_length=1, max_length=128)]
    path: PathValue


class PhotoPair(StrictModel):
    left: Photo
    right: Photo


class CompareRenderings(StrictModel):
    """Compare two renderings per pair without writing output. Join metadata by pair ID and SHA-256."""

    pairs: Annotated[list[PhotoPair], Field(min_length=1, max_length=512)]
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=2)] = 2

    @model_validator(mode="after")
    def check_pairs(self):
        ids = [(p.left.source_id, p.right.source_id) for p in self.pairs]
        if self.offset >= len(ids) or len(set(ids)) != len(ids) or any(a == b for a, b in ids):
            raise ValueError("Use distinct IDs and a valid offset.")
        return self


class ReviewImages(StrictModel):
    """Inspect 1–32 exact paths in order. Preview PNG thumbnails or set dry_run=false. Resume at next_index. Check heic_decoder and per-file reasons before using prior previews."""

    input_paths: Annotated[list[PathValue], Field(min_length=1, max_length=MAX_BATCH_FILES)]
    output_directory: PathValue
    width: Annotated[int, Field(ge=1, le=1024)] = 256
    dry_run: bool = True
    start_index: Annotated[int, Field(ge=0, lt=MAX_BATCH_FILES)] = 0
    max_input_pixels: Annotated[int, Field(ge=1, le=MAX_BATCH_PIXELS)] = MAX_BATCH_PIXELS
    max_input_bytes: Annotated[int, Field(ge=1, le=MAX_REVIEW_BYTES)] = MAX_REVIEW_BYTES

    @model_validator(mode="after")
    def check_start(self):
        if self.start_index >= len(self.input_paths):
            raise ValueError("Start at an occurrence in the manifest.")
        return self


class StripProfile(ImageOutput):
    """Remove the ICC profile and export a PNG."""


class ColorProfile(ImageOutput):
    """Preserve the embedded profile or convert the image to sRGB."""

    profile: Profile = "use_srgb"


class Info(ImageInput):
    """Inspect one page without exporting. Page 0 reports the full GIF frame count even above 32."""


class PreflightPublish(StrictModel):
    """Test PNG (.png) publication with private probes in an existing directory. Leaves the target untouched."""

    output_file: PathValue
    operation: Literal["crop_image", "create_contact_sheet"]


class ContactSheet(StrictModel):
    """Write PNG (.png only). Sort 1–32 paths or use order=given with optional IDs and null redactions."""

    input_paths: Annotated[list[PathValue | None], Field(min_length=1, max_length=32)]
    order: Literal["path", "given"] = "path"
    tile_ids: Annotated[list[Annotated[int, Field(ge=1, le=99999)] | None],
                        Field(min_length=1, max_length=32)] | None = None
    output_file: PathValue
    columns: Annotated[int, Field(ge=1, le=8)] = 4
    tile_width: Annotated[int, Field(ge=16, le=1024)] = 256
    tile_height: Annotated[int, Field(ge=16, le=1024)] = 256
    spacing: Annotated[int, Field(ge=0, le=32)] = 4
    background: Background = "white"

    def dimensions(self):
        rows = (len(self.input_paths) + self.columns - 1) // self.columns
        return (
            self.columns * self.tile_width + (self.columns - 1) * self.spacing,
            rows * self.tile_height + (rows - 1) * self.spacing,
        )

    @model_validator(mode="after")
    def check_grid(self):
        if self.order != "given" and (self.tile_ids is not None or None in self.input_paths):
            raise ValueError("Labels and redactions require explicit order.")
        if self.tile_ids is not None:
            if len(self.tile_ids) != len(self.input_paths) or self.tile_width < 48:
                raise ValueError("Use one ID per slot and at least 48 pixels of tile width.")
            if any((name is None) != (label is None)
                   for name, label in zip(self.input_paths, self.tile_ids)):
                raise ValueError("Use a null ID only for a redacted slot.")
            ids = [n for n in self.tile_ids if n is not None]
            if len(ids) != len(set(ids)):
                raise ValueError("Tile IDs must be unique.")
        width, height = self.dimensions()
        if max(width, height) > 8192 or width * height > MAX_PIXELS:
            raise ValueError("The sheet exceeds the output dimensions.")
        return self


class Overlay(ImageOutput):
    """Place a transparent PNG over the selected image at a fixed anchor."""

    overlay_path: PathValue
    anchor: Literal["nw", "ne", "centre", "sw", "se"] = "se"
    inset: Annotated[int, Field(ge=0, le=256)] = 0
    opacity_percent: Annotated[int, Field(ge=0, le=100)] = 100

    @model_validator(mode="after")
    def check_inset(self):
        if self.anchor == "centre" and self.inset:
            raise ValueError("The centre anchor requires zero inset.")
        return self


class Flatten(ImageOutput):
    """Remove alpha by compositing on an opaque background."""

    background: Background


class Trim(ImageOutput):
    """Remove a uniform border and report the crop rectangle."""

    background: Background = "white"
    threshold: Annotated[int, Field(ge=0, le=64)] = 10
    min_width: Axis = 1
    min_height: Axis = 1


class Tone(ImageOutput):
    """Lighten a scan with a fixed gamma and linear correction."""

    preset: Literal["scan_lighten"] = "scan_lighten"


class Sharpen(ImageOutput):
    """Apply mild sharpening while keeping alpha samples."""

    preset: Literal["mild"] = "mild"


class Denoise(ImageOutput):
    """Reduce speckles with a 3 by 3 median or mild Gaussian blur."""

    preset: Literal["median3", "blur_mild"] = "median3"


class Histogram(ImageInput):
    """Count samples and endpoint clipping for one channel."""

    channel: ChannelName = "luma"
    bins: Literal[16, 32, 64, 256] = 16

    @field_validator("bins", mode="before")
    @classmethod
    def integer_bins(cls, value):
        if type(value) is not int:
            raise ValueError("Use an integer bin count.")
        return value


class ExtractPage(ImageOutput):
    """Export a selected TIFF page, GIF frame, or WebP frame as PNG."""

    page_index: PageIndex = Field(...)


class DirectoryOutput(ImageInput):
    output_directory: PathValue


class Pyramid(DirectoryOutput):
    """Create a Deep Zoom descriptor and JPEG tiles."""

    background: Background | None = None


class SplitChannels(DirectoryOutput):
    """Export a set of named channels as single-band PNG images."""

    channels: Annotated[list[ChannelName], Field(min_length=1, max_length=4)]

    @field_validator("channels")
    @classmethod
    def unique_channels(cls, channels):
        if len(channels) != len(set(channels)):
            raise ValueError("Use each channel at most once.")
        return channels


class Mask(ImageOutput):
    """Make a binary mask from sRGB luminance and an inclusive threshold."""

    threshold: Channel


class TiledTiff(ImageOutput):
    """Write a Deflate tiled TIFF with optional SubIFD levels."""

    tile_size: Literal[128, 256] = 128
    compression: Literal["deflate"] = "deflate"
    pyramid: bool = False

    @field_validator("tile_size", mode="before")
    @classmethod
    def integer_tile_size(cls, value):
        if type(value) is not int:
            raise ValueError("Use an integer tile size.")
        return value


class ListRoots(StrictModel):
    """List currently authorized local input and output roots."""


class ImageFormats(StrictModel):
    """List tested conversion inputs, outputs, color profiles, batch options and limits. Use convert_image or prepare_image_batch."""


class Capabilities(StrictModel):
    """Probe image support with no arguments. Set contract_version to 1 to list tool contracts."""

    contract_version: Literal[1] = Field(default=None)
    tool: str = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str = Field(default=None, min_length=1, max_length=4096)

    @model_validator(mode="before")
    @classmethod
    def check_query(cls, value):
        from .suite_advertise import valid_request

        if value != {} and not valid_request(value):
            raise ValueError("Invalid discovery request.")
        return value


class Recovery(ImageOutput):
    """Request a display-only tolerant JPEG preview. Never use for preservation."""

    acknowledge_partial: Literal[True]
    width: Annotated[int, Field(ge=1, le=1024)]


class Verify(ImageInput):
    """Force full decode of the selected page. Treat warnings as preservation failures."""


class VerifyWebpPixels(StrictModel):
    """Compare a JPEG or PNG with a lossless WebP. Omit preview_sha256 for a staged check only."""

    source: PathValue
    final: PathValue
    source_sha256: Sha256
    final_sha256: Sha256
    preview_sha256: Sha256 = Field(default=None)


TOOLS = {
    "recover_preview": Recovery,
    "capabilities": Capabilities,
    "list_image_formats": ImageFormats,
    "list_roots": ListRoots,
    "preflight_publish": PreflightPublish,
    "verify_decode": Verify,
    "verify_webp_pixels": VerifyWebpPixels,
    "get_info": Info,
    "review_images": ReviewImages,
    "compare_renderings": CompareRenderings,
    "convert_image": Convert,
    "resize_image": Resize,
    "thumbnail": Thumbnail,
    "rotate_image": Rotate,
    "flip_image": Flip,
    "crop_image": Crop,
    "pad_image": Pad,
    "prepare_image_batch": PrepareBatch,
    "convert_color_profile": ColorProfile,
    "strip_icc": StripProfile,
    "create_contact_sheet": ContactSheet,
    "compose_overlay": Overlay,
    "flatten_alpha": Flatten,
    "trim_border": Trim,
    "adjust_tone": Tone,
    "sharpen_image": Sharpen,
    "denoise_image": Denoise,
    "image_histogram": Histogram,
    "extract_page": ExtractPage,
    "make_image_pyramid": Pyramid,
    "split_channels": SplitChannels,
    "make_mask": Mask,
    "make_tiled_tiff": TiledTiff,
}

MIME_TYPES = {
    "bmp": "image/bmp", "ppm": "image/x-portable-anymap",
    "heic": "image/heic",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "tiff": "image/tiff",
    "gif": "image/gif",
}

EXTENSIONS = {
    "jpeg": (".jpg", ".jpeg"), "png": (".png",), "webp": (".webp",),
    "tiff": (".tif", ".tiff"), "heic": (".heic",),
}
