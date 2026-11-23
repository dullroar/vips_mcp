"""Public input schemas and error codes for the image tools."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_PIXELS = 40_000_000
PathValue = Annotated[str, Field(min_length=1, max_length=512)]
Axis = Annotated[int, Field(ge=1, le=8192)]
PageIndex = Annotated[int, Field(ge=0, le=31)]
Channel = Annotated[int, Field(ge=0, le=255)]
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
    output_format: Literal["jpeg", "png", "webp"]
    webp_mode: Literal["lossy", "lossless"] | None = None
    profile: Profile = "preserve"
    background: Background | None = None

    @model_validator(mode="after")
    def check_options(self):
        if self.webp_mode is not None and self.output_format != "webp":
            raise ValueError("Choose webp_mode only for WebP.")
        if self.background is not None and self.output_format != "jpeg":
            raise ValueError("Choose a background only for JPEG.")
        return self


class Convert(ImageOutput, ConvertOptions):
    """Export a JPEG, PNG, or WebP image."""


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
    """Extract a rectangle in oriented source coordinates."""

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


class StripProfile(ImageOutput):
    """Remove the ICC profile and export a PNG."""


class ColorProfile(ImageOutput):
    """Preserve the embedded profile or convert the image to sRGB."""

    profile: Profile = "use_srgb"


class Info(ImageInput):
    """Inspect the selected image page without exporting an image."""


TOOLS = {
    "get_info": Info,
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
}

MIME_TYPES = {
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "tiff": "image/tiff",
    "gif": "image/gif",
}

EXTENSIONS = {"jpeg": (".jpg", ".jpeg"), "png": (".png",), "webp": (".webp",)}
