"""Public input schemas and error codes for the image tools."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PathValue = Annotated[str, Field(min_length=1, max_length=512)]
Axis = Annotated[int, Field(ge=1, le=8192)]
PageIndex = Annotated[int, Field(ge=0, le=31)]
Channel = Annotated[int, Field(ge=0, le=255)]
Background = Literal["black", "white"] | Annotated[list[Channel], Field(min_length=3, max_length=3)]
Profile = Literal["preserve", "use_srgb"]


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


class Resize(ImageOutput):
    """Resize by a percentage or fit inside a box."""

    scale_percent: Annotated[int, Field(ge=1, le=400)] | None = None
    fit: Fit | None = None

    @model_validator(mode="after")
    def check_size(self):
        if (self.scale_percent is None) == (self.fit is None):
            raise ValueError("Choose exactly one of scale_percent and fit.")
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
        if self.mode == "fill" and self.width * (self.height or self.width) > 40_000_000:
            raise ValueError("The fill box exceeds the pixel limit.")
        return self


class Convert(ImageOutput):
    """Export a JPEG, PNG, or WebP image."""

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
